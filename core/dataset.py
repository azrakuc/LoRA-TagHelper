import logging
import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any, Union, Callable
from .i18n import N_
from .tag_parser import parse_tags, format_tags
from .work_record import WorkRecord

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

# 読み込む階層（Issue #26）。0 はフォルダ直下だけ、1 はその中のサブフォルダまで……と深くなる
MAX_SCAN_DEPTH = 5

# txt を並べて読むスレッドの数。待ち時間（ディスク・ウイルス対策の検査）が大半なので、コア数より多くする
LOAD_THREADS = 16

# load() の progress_callback に渡すフェーズ名
PHASE_LOAD_IMAGES = N_("画像確認・不足txt作成中")


_DIGITS = re.compile(r"(\d+)")


def natural_sort_key(path_or_str: Union[Path, str]) -> List[Union[int, str]]:
    """
    自然順ソート（(1), (2), ..., (9), (10) の順に並ぶ）用のソートキーを生成
    """
    name = path_or_str.name if isinstance(path_or_str, Path) else str(path_or_str)
    return [
        int(text) if text.isdigit() else text.lower()
        for text in _DIGITS.split(name)
    ]


def clamp_scan_depth(depth: Any) -> int:
    """読み込む階層を 0〜MAX_SCAN_DEPTH の整数にそろえる（設定ファイルの不正な値に備える）。"""
    try:
        value = int(depth)
    except (TypeError, ValueError):
        return 0
    return min(max(value, 0), MAX_SCAN_DEPTH)


def is_hidden_folder(path: Path) -> bool:
    """読み込まない隠しフォルダか。名前が「.」で始まるもの（アプリが作る .lora_taghelper_* も含む）と、
    Windows で「隠しファイル」の属性が付いたもの。"""
    if path.name.startswith("."):
        return True
    try:
        attributes = os.stat(path, follow_symlinks=False).st_file_attributes
    except (AttributeError, OSError):
        return False  # Windows 以外には属性がない
    return bool(attributes & stat.FILE_ATTRIBUTE_HIDDEN)


# Windows の Python にしかない定数。Linux・macOS にはジャンクションがないので、なければ比べない（#34）
_MOUNT_POINT_TAG = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)


def _is_folder_link(path: Path) -> bool:
    """シンボリックリンク・ジャンクション。たどるとループや、データセットの外に出るおそれがある。

    Path.is_junction() は Python 3.12 からなので使わない（対象は 3.10 以降）。st_reparse_tag（3.8 から）で
    ジャンクションだけを見分ける。OneDrive のフォルダなど、ほかの種類の再解析ポイントは普通のフォルダとして読む。
    """
    try:
        info = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(info.st_mode):
        return True
    return _MOUNT_POINT_TAG is not None and getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT_TAG


def _entry_sort_key(entry: "os.DirEntry[str]") -> List[Union[int, str]]:
    return natural_sort_key(entry.name)


def _entry_is(entry: "os.DirEntry[str]", check: str) -> bool:
    """DirEntry の is_file / is_dir。Path.is_file / is_dir と同じく、調べられないときは False（リンクはたどる）。"""
    try:
        return getattr(entry, check)()
    except OSError:
        return False


def list_image_files(folder: Union[Path, str], depth: int = 0) -> List[Path]:
    """対応画像ファイルを、指定した階層まで自然順ソート（1, 2, ..., 10）で返す。

    depth=0 はフォルダ直下だけ。1 以上では、直下の画像のあとに、サブフォルダごとに（自然順で）続ける。
    隠しフォルダと、フォルダのリンクはたどらない。指定したフォルダ自体が読めないときは例外を出し、
    サブフォルダが読めないときは、そのサブフォルダだけを飛ばす。
    """
    depth = clamp_scan_depth(depth)
    images: List[Path] = []

    def visit(directory: Path, level: int) -> None:
        try:
            # scandir は、ファイルかどうかを一覧と一緒に返す（1 つずつ OS に問い合わせない）
            with os.scandir(directory) as scanned:
                entries = sorted(scanned, key=_entry_sort_key)
        except OSError as error:
            if level == 0:
                raise
            logger.warning("サブフォルダを読めません (%s): %s", directory, error)
            return
        images.extend(
            directory / entry.name for entry in entries
            if _entry_is(entry, "is_file") and Path(entry.name).suffix.lower() in IMAGE_EXTENSIONS
        )
        if level >= depth:
            return
        for entry in entries:
            if not _entry_is(entry, "is_dir"):
                continue
            subfolder = directory / entry.name
            if not _is_folder_link(subfolder) and not is_hidden_folder(subfolder):
                visit(subfolder, level + 1)

    visit(Path(folder), 0)
    return images


_READ_CHUNK_SIZE = 1 << 16


def _read_file_bytes(path: Path) -> bytes:
    """ファイルの中身をそのまま読む。open() より、1 ファイルあたりの準備が軽い（1 万枚で効く）。"""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        chunks = []
        while True:
            chunk = os.read(fd, _READ_CHUNK_SIZE)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def _decode_caption(data: bytes) -> str:
    """UTF-8 で読めなければ CP932（Shift-JIS）で読む。改行は、テキストモードで読んだときと同じ「\n」にそろえる。"""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def _read_caption_text(txt_path: Path) -> str:
    """txt を読む。UTF-8 で読めなければ CP932（Shift-JIS）で読み直す。"""
    return _decode_caption(_read_file_bytes(txt_path))


@dataclass
class _PreparedTxt:
    """1 枚分の txt の準備の結果（スレッドで先に済ませる）。ImageItem と load の集計に渡す。"""
    exists: bool = False
    text: str = ""
    error: Optional[Exception] = None   # 読めなかったときの例外（ImageItem が警告を記録して、txt なしとして扱う）
    created: bool = False               # 空の txt を作った
    create_error: str = ""              # 空の txt を作れなかったときの理由

    def read(self) -> str:
        if self.error is not None:
            raise self.error
        return self.text


def _prepare_txt(image_path: Path, create_missing_txt: bool) -> _PreparedTxt:
    """空の txt の作成（頼まれたとき）と、txt の読み込みを、1 枚分まとめて行う。スレッドから呼ぶ。"""
    txt_path = image_path.with_suffix(".txt")
    prepared = _PreparedTxt()
    if create_missing_txt:
        try:
            # Exclusive creation leaves existing captions untouched, even if
            # another process creates the sidecar after the initial check.
            with txt_path.open("x", encoding="utf-8"):
                pass
            prepared.created = True
        except FileExistsError:
            pass
        except OSError as error:
            prepared.create_error = str(error)
    # 先に存在を調べず、いきなり読む（1 枚ごとの問い合わせを省く）。なければ FileNotFoundError
    try:
        data = _read_file_bytes(txt_path)
    except FileNotFoundError:
        return prepared
    except OSError as error:
        # フォルダなど、ファイルではないものは「txt なし」。ファイルなのに読めないものは、ImageItem が警告を記録する
        prepared.exists = txt_path.is_file()
        if prepared.exists:
            prepared.error = error
        return prepared
    prepared.exists = True
    try:
        prepared.text = _decode_caption(data)
    except Exception as error:  # どちらの文字コードでも読めない。ImageItem が警告を記録する
        prepared.error = error
    return prepared


class ImageItem:
    def __init__(self, image_path: Path, root: Optional[Path] = None, prepared: Optional[_PreparedTxt] = None):
        """prepared は、DatasetModel.load が txt を先に読んだ結果（なければ、ここで読む）。"""
        self.image_path: Path = image_path
        self.txt_path: Path = image_path.with_suffix(".txt")
        # データセットのフォルダからの相対パス。root がなければファイル名だけ
        self.relative_path: Path = (
            image_path.relative_to(root) if root is not None else Path(image_path.name)
        )
        self.has_txt: bool = prepared.exists if prepared is not None else self.txt_path.is_file()
        
        self.original_caption: str = ""
        self.original_tags: List[str] = []
        self.current_tags: List[str] = []
        self.is_checked: bool = False
        # タグ編集の「作業完了」の印。Undo の対象にしない。is_checked（確認済み。タブ2の「確認済みから削除」の
        # 対象）とは別のもの。どちらの印も、データセットの作業記録（core/work_record.py）に残る
        self.is_work_done: bool = False
        self.deleted_tags: List[str] = []  # 削除されたタグ一覧
        self.removed_always_tags: List[str] = []  # 問答無用で削除されたタグ

        self._load_txt(prepared)

    def _load_txt(self, prepared: Optional[_PreparedTxt] = None) -> None:
        if self.has_txt:
            try:
                # UTF-8で読み込み、失敗時はCP932/Shift-JIS試行
                content = prepared.read() if prepared is not None else _read_caption_text(self.txt_path)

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
        """表示・履歴・AI補完の会話の目印。データセットのフォルダからの相対パス（区切りは「/」）。
        フォルダ直下の画像では、ファイル名だけ（今までと同じ値）。"""
        return self.relative_path.as_posix()

    @property
    def relative_txt_path(self) -> Path:
        """データセットのフォルダから見た txt の相対パス（バックアップの中の置き場所に使う）。"""
        return self.relative_path.with_suffix(".txt")

    @property
    def current_caption(self) -> str:
        return format_tags(self.current_tags)

    @property
    def is_modified(self) -> bool:
        return self.current_tags != self.original_tags

    @property
    def snapshot_key(self) -> str:
        """スナップショットの中での、この画像の名前（画像のパスの文字列）。1 万枚では、毎回文字列にするのが重いので覚えておく。"""
        cached = self.__dict__.get("_snapshot_key")
        if cached is None or cached[0] is not self.image_path:
            cached = self.__dict__["_snapshot_key"] = (self.image_path, str(self.image_path))
        return cached[1]

    def matches_snapshot(self, snapshot: Dict[str, Any]) -> bool:
        """to_snapshot() の結果と同じ状態か。"""
        return (
            snapshot["current_tags"] == self.current_tags
            and snapshot["is_checked"] == self.is_checked
            and snapshot["deleted_tags"] == self.deleted_tags
            and snapshot["removed_always_tags"] == self.removed_always_tags
        )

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

    def exchange_snapshot(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """snapshot（to_snapshot() の結果）の状態にして、それまでの状態を同じ形で返す。

        リストを写さずに入れ替える（Undo・Redo で 1 万枚を戻すときの速さのため）。snapshot のリストは
        この画像が引き取るので、呼び出し側は渡した snapshot をもう使わないこと。
        """
        previous = {
            "current_tags": self.current_tags,
            "is_checked": self.is_checked,
            "deleted_tags": self.deleted_tags,
            "removed_always_tags": self.removed_always_tags,
        }
        self.current_tags = snapshot["current_tags"]
        self.is_checked = snapshot["is_checked"]
        self.deleted_tags = snapshot["deleted_tags"]
        self.removed_always_tags = snapshot["removed_always_tags"]
        return previous


class DatasetModel:
    def __init__(self, folder_path: Optional[str] = None, depth: int = 0):
        self.folder_path: Optional[Path] = Path(folder_path) if folder_path else None
        self.depth: int = clamp_scan_depth(depth)  # 読み込む階層（Issue #26）
        self.items: List[ImageItem] = []
        self.created_txt_count = 0
        self.failed_txt_creations: List[tuple[Path, str]] = []
        self.work_record: Optional[WorkRecord] = None   # 開いているフォルダの作業記録

        if self.folder_path and self.folder_path.is_dir():
            self.load()

    def load(
        self, folder_path: Optional[str] = None, *, depth: Optional[int] = None,
        create_missing_txt: bool = False,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> None:
        """フォルダを読み込む。depth を省くと、前回と同じ階層で読む（再読み込み・復元のあと）。"""
        if folder_path:
            self.folder_path = Path(folder_path)
        if depth is not None:
            self.depth = clamp_scan_depth(depth)
        
        self.work_record = None      # 読み込みの途中では保存しない
        self.items = []
        self.created_txt_count = 0
        self.failed_txt_creations = []
        if not self.folder_path or not self.folder_path.is_dir():
            return
        work_record = WorkRecord(self.folder_path)

        image_entries = list_image_files(self.folder_path, self.depth)
        total = len(image_entries)
        if not total:
            return
        # txt の作成と読み込みは、待ち時間が大半なので並べて行う。結果は画像の順に受け取り、
        # 画像の作成・集計・進み具合の表示は、今までと同じ順に行う
        with ThreadPoolExecutor(min(LOAD_THREADS, total)) as pool:
            prepared_txts = pool.map(lambda entry: _prepare_txt(entry, create_missing_txt), image_entries)
            for index, (entry, prepared) in enumerate(zip(image_entries, prepared_txts), start=1):
                if prepared.created:
                    self.created_txt_count += 1
                if prepared.create_error:
                    self.failed_txt_creations.append((entry.with_suffix(".txt"), prepared.create_error))
                item = ImageItem(entry, self.folder_path, prepared)
                work_record.apply(item)
                self.items.append(item)
                if progress_callback:
                    progress_callback(PHASE_LOAD_IMAGES, index, total)
        self.work_record = work_record

    def save_work_record(self) -> bool:
        """画像の印（作業完了・確認済）を作業記録に保存する。変わっていなければ何もしない。書けなければ OSError。"""
        return self.work_record is not None and self.work_record.save(self.items)

    def clear_work_record(self) -> None:
        """開いているデータセットの印をすべて外し、作業記録を消す。消せなければ OSError。"""
        if self.work_record is not None:
            self.work_record.clear()
        for item in self.items:
            item.is_work_done = item.is_checked = False

    @property
    def total_images(self) -> int:
        return len(self.items)

    @property
    def folder_count(self) -> int:
        """画像のあるフォルダの数（直下も 1 つと数える）。"""
        return len({item.relative_path.parent for item in self.items})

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
            item.snapshot_key: item.to_snapshot()
            for item in self.items
        }

    def differs_from_snapshot(self, snapshot: Dict[str, Any]) -> bool:
        """create_snapshot() の結果と、今の状態が違うか（``create_snapshot() != snapshot`` と同じ結果を、
        新しい辞書を作らずに求める。Undo に積むかどうかの判断に使う）。"""
        if len(snapshot) != len(self.items):  # 画像のパスは重ならないので、数が違えば、画像が増減している
            return True
        for item in self.items:
            before = snapshot.get(item.snapshot_key)
            if before is None or not item.matches_snapshot(before):
                return True
        return False

    def restore_snapshot(self, snapshot: Dict[str, Any]) -> None:
        """スナップショットから状態を復元"""
        for item in self.items:
            key = item.snapshot_key
            if key in snapshot:
                item.restore_snapshot(snapshot[key])
