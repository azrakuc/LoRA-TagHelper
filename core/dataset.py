import logging
import re
from pathlib import Path
from typing import List, Optional, Dict, Any, Union, Callable
from .i18n import N_
from .tag_parser import parse_tags, format_tags

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

# load() の progress_callback に渡すフェーズ名
PHASE_LOAD_IMAGES = N_("画像確認・不足txt作成中")


def natural_sort_key(path_or_str: Union[Path, str]) -> List[Union[int, str]]:
    """
    自然順ソート（(1), (2), ..., (9), (10) の順に並ぶ）用のソートキーを生成
    """
    name = path_or_str.name if isinstance(path_or_str, Path) else str(path_or_str)
    return [
        int(text) if text.isdigit() else text.lower()
        for text in re.split(r"(\d+)", name)
    ]


def list_image_files(folder: Union[Path, str]) -> List[Path]:
    """フォルダ直下の対応画像ファイルを自然順ソート（1, 2, ..., 10）で返す"""
    entries = sorted(Path(folder).iterdir(), key=natural_sort_key)
    return [
        entry for entry in entries
        if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS
    ]


class ImageItem:
    def __init__(self, image_path: Path):
        self.image_path: Path = image_path
        self.txt_path: Path = image_path.with_suffix(".txt")
        self.has_txt: bool = self.txt_path.is_file()
        
        self.original_caption: str = ""
        self.original_tags: List[str] = []
        self.current_tags: List[str] = []
        self.is_checked: bool = False
        self.deleted_tags: List[str] = []  # 削除されたタグ一覧
        self.removed_always_tags: List[str] = []  # 問答無用で削除されたタグ

        self._load_txt()

    def _load_txt(self) -> None:
        if self.has_txt:
            try:
                # UTF-8で読み込み、失敗時はCP932/Shift-JIS試行
                content = ""
                try:
                    with open(self.txt_path, "r", encoding="utf-8") as f:
                        content = f.read()
                except UnicodeDecodeError:
                    with open(self.txt_path, "r", encoding="cp932") as f:
                        content = f.read()
                
                self.original_caption = content.strip()
                self.original_tags = parse_tags(self.original_caption)
                self.current_tags = list(self.original_tags)
            except Exception as e:
                logger.warning("txt読み込みエラー (%s): %s", self.txt_path, e)
                self.has_txt = False
                self.original_caption = ""
                self.original_tags = []
                self.current_tags = []
        else:
            self.original_caption = ""
            self.original_tags = []
            self.current_tags = []

    @property
    def filename(self) -> str:
        return self.image_path.name

    @property
    def current_caption(self) -> str:
        return format_tags(self.current_tags)

    @property
    def is_modified(self) -> bool:
        return self.current_tags != self.original_tags

    def to_snapshot(self) -> Dict[str, Any]:
        """Undo用のスナップショット情報"""
        return {
            "current_tags": list(self.current_tags),
            "is_checked": self.is_checked,
            "deleted_tags": list(self.deleted_tags),
            "removed_always_tags": list(self.removed_always_tags)
        }

    def restore_snapshot(self, snapshot: Dict[str, Any]) -> None:
        self.current_tags = list(snapshot.get("current_tags", []))
        self.is_checked = snapshot.get("is_checked", False)
        self.deleted_tags = list(snapshot.get("deleted_tags", []))
        self.removed_always_tags = list(snapshot.get("removed_always_tags", []))


class DatasetModel:
    def __init__(self, folder_path: Optional[str] = None):
        self.folder_path: Optional[Path] = Path(folder_path) if folder_path else None
        self.items: List[ImageItem] = []
        self.created_txt_count = 0
        self.failed_txt_creations: List[tuple[Path, str]] = []

        if self.folder_path and self.folder_path.is_dir():
            self.load()

    def load(
        self, folder_path: Optional[str] = None, *, create_missing_txt: bool = False,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> None:
        if folder_path:
            self.folder_path = Path(folder_path)
        
        self.items = []
        self.created_txt_count = 0
        self.failed_txt_creations = []
        if not self.folder_path or not self.folder_path.is_dir():
            return

        image_entries = list_image_files(self.folder_path)
        total = len(image_entries)
        for index, entry in enumerate(image_entries, start=1):
            if create_missing_txt:
                txt_path = entry.with_suffix(".txt")
                try:
                    # Exclusive creation leaves existing captions untouched, even if
                    # another process creates the sidecar after the initial check.
                    with txt_path.open("x", encoding="utf-8"):
                        pass
                    self.created_txt_count += 1
                except FileExistsError:
                    pass
                except OSError as error:
                    self.failed_txt_creations.append((txt_path, str(error)))
            self.items.append(ImageItem(entry))
            if progress_callback:
                progress_callback(PHASE_LOAD_IMAGES, index, total)

    @property
    def total_images(self) -> int:
        return len(self.items)

    @property
    def total_with_txt(self) -> int:
        return sum(1 for item in self.items if item.has_txt)

    @property
    def total_modified(self) -> int:
        """未保存の変更がある画像数"""
        return sum(1 for item in self.items if item.is_modified)

    def create_snapshot(self) -> Dict[str, Any]:
        """データセット全体のスナップショットを作成"""
        return {
            str(item.image_path): item.to_snapshot()
            for item in self.items
        }

    def restore_snapshot(self, snapshot: Dict[str, Any]) -> None:
        """スナップショットから状態を復元"""
        for item in self.items:
            key = str(item.image_path)
            if key in snapshot:
                item.restore_snapshot(snapshot[key])
