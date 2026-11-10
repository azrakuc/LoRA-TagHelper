import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional, Callable
from .dataset import DatasetModel, list_image_files

logger = logging.getLogger(__name__)

BACKUP_DIR_NAME = ".lora_taghelper_backups"

# progress_callback に渡すフェーズ名（UI 側の進捗計算でも参照する）
PHASE_BACKUP = "バックアップ"
PHASE_SAVE_TXT = "txt保存"
PHASE_BACKUP_BEFORE_EMPTY_TXT = "既存txtをバックアップ中"


BACKUP_TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S_%f"
_MAX_TIMESTAMP_SHIFTS = 10_000


def _create_unique_backup_dir(folder: Path, now: Optional[datetime] = None) -> Path:
    """<folder>/.lora_taghelper_backups/<timestamp> を新規作成して返す。

    Windows の時刻精度（約1ms）では連続したバックアップが同じ名前になり得るため、
    既存なら 1 マイクロ秒ずつ進めて空いている名前を探す。名前の形式（BACKUP_TIMESTAMP_FORMAT）と
    新しい順の並びは保たれる。既存の復元ポイントを上書きすることはない。
    """
    root = Path(folder) / BACKUP_DIR_NAME
    root.mkdir(parents=True, exist_ok=True)
    timestamp = now or datetime.now()
    for _ in range(_MAX_TIMESTAMP_SHIFTS):
        candidate = root / timestamp.strftime(BACKUP_TIMESTAMP_FORMAT)
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            timestamp += timedelta(microseconds=1)
    raise FileExistsError(f"バックアップフォルダ名を確保できませんでした: {root}")


class SaveResult:
    def __init__(self):
        self.success_count: int = 0
        self.fail_count: int = 0
        self.failed_files: List[Tuple[str, str]] = []  # (filename, error_message)
        self.backup_path: Optional[Path] = None


class BackupManager:
    def __init__(self):
        # Undo用スタック (データセットのスナップショットを保持)
        self._undo_stack: List[Dict[str, Any]] = []
        self._max_undo_depth: int = 30

    def push_undo_state(self, dataset: DatasetModel) -> None:
        """操作前の状態をUndoスタックに積む"""
        snapshot = dataset.create_snapshot()
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self._max_undo_depth:
            self._undo_stack.pop(0)

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def undo(self, dataset: DatasetModel) -> bool:
        """直前の状態を復元"""
        if not self._undo_stack:
            return False
        snapshot = self._undo_stack.pop()
        dataset.restore_snapshot(snapshot)
        return True

    def clear_undo(self) -> None:
        self._undo_stack.clear()

    # ---------------- 物理バックアップ & 保存 ----------------

    def create_backup(
        self, dataset: DatasetModel,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> Optional[Path]:
        """
        txtを書き換える前に、既存の全txtファイルをタイムスタンプ付きフォルダにバックアップ
        """
        if not dataset.folder_path or not dataset.folder_path.is_dir():
            return None

        backup_dir = _create_unique_backup_dir(dataset.folder_path)

        backup_items = [
            item for item in dataset.items
            if item.has_txt and item.txt_path.exists()
        ]
        copied_count = 0
        total = len(backup_items)
        for index, item in enumerate(backup_items, start=1):
            if item.has_txt and item.txt_path.exists():
                dest = backup_dir / item.txt_path.name
                shutil.copy2(item.txt_path, dest)
                copied_count += 1
            if progress_callback:
                progress_callback(PHASE_BACKUP, index, total)

        if copied_count == 0:
            try:
                backup_dir.rmdir()
            except OSError:
                pass
            return None

        return backup_dir

    def create_backup_before_empty_txt_creation(
        self, folder_path: Path,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> Optional[Path]:
        """Back up existing image sidecars before adding empty sidecars."""
        folder = Path(folder_path)
        if not folder.is_dir():
            return None

        image_paths = list_image_files(folder)
        txt_paths = [image.with_suffix(".txt") for image in image_paths]
        missing_exists = any(not txt_path.is_file() for txt_path in txt_paths)
        existing_txt_paths = [txt_path for txt_path in txt_paths if txt_path.is_file()]
        if not missing_exists or not existing_txt_paths:
            return None

        backup_dir = _create_unique_backup_dir(folder)
        try:
            total = len(existing_txt_paths)
            for index, txt_path in enumerate(existing_txt_paths, start=1):
                shutil.copy2(txt_path, backup_dir / txt_path.name)
                if progress_callback:
                    progress_callback(PHASE_BACKUP_BEFORE_EMPTY_TXT, index, total)
        except Exception:
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise
        return backup_dir
    def save_changes(
        self, dataset: DatasetModel,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> SaveResult:
        """
        要件15: 確定後にtxtを更新
        - 画像ファイルは変更しない
        - txtが存在しない画像にはtxtを勝手に生成しない
        - 保存直前にバックアップ作成
        - 保存失敗時はエラー、処理済み件数と失敗件数を集計
        """
        result = SaveResult()
        if not dataset.folder_path:
            return result

        # バックアップ作成
        result.backup_path = self.create_backup(dataset, progress_callback)

        save_items = [item for item in dataset.items if item.is_modified]
        total = len(save_items)
        for index, item in enumerate(save_items, start=1):
            # txtが存在せず、タグ編集も行われていない画像はスキップ
            if not item.has_txt and not item.is_modified:
                continue

            # 変更がある場合のみ書き込み
            if item.is_modified:
                try:
                    # UTF-8 で保存
                    with open(item.txt_path, "w", encoding="utf-8") as f:
                        f.write(item.current_caption)
                    # 元のキャプションを更新
                    item.original_caption = item.current_caption
                    item.original_tags = list(item.current_tags)
                    item.has_txt = True
                    result.success_count += 1
                except Exception as e:
                    result.fail_count += 1
                    result.failed_files.append((item.filename, str(e)))
            if progress_callback:
                progress_callback(PHASE_SAVE_TXT, index, total)

        return result

    def list_backups(self, folder_path: Path) -> List[Path]:
        """指定データセット内のバックアップ一覧を取得（降順）"""
        backup_root = folder_path / BACKUP_DIR_NAME
        if not backup_root.exists():
            return []
        dirs = [p for p in backup_root.iterdir() if p.is_dir()]
        dirs.sort(key=lambda p: p.name, reverse=True)
        return dirs

    def restore_from_backup(self, backup_dir: Path, dataset: DatasetModel) -> Tuple[int, int]:
        """
        指定したバックアップフォルダからtxtを復元し、datasetを再読込
        戻り値: (復元成功ファイル数, 失敗ファイル数)
        """
        if not backup_dir.is_dir() or not dataset.folder_path:
            return (0, 0)

        backup_root = (dataset.folder_path / BACKUP_DIR_NAME).resolve()
        selected_backup = backup_dir.resolve()
        if selected_backup.parent != backup_root:
            return (0, 1)

        snapshot_files = {
            path.name: path
            for path in selected_backup.glob("*.txt")
            if path.is_file()
        }
        if not snapshot_files:
            return (0, 1)

        # Preserve the current on-disk state so an accidental restore is reversible.
        self.create_backup(dataset)

        success = 0
        fail = 0
        snapshot_names = set(snapshot_files)
        for item in dataset.items:
            if item.txt_path.exists() and item.txt_path.name not in snapshot_names:
                try:
                    # Keep empty sidecars generated after a pre-creation backup.
                    if item.txt_path.stat().st_size == 0:
                        continue
                    item.txt_path.unlink()
                except Exception as e:
                    logger.warning("復元時のtxt削除エラー (%s): %s", item.filename, e)
                    fail += 1

        for filename, txt_file in snapshot_files.items():
            dest = dataset.folder_path / filename
            try:
                shutil.copy2(txt_file, dest)
                success += 1
            except Exception as e:
                logger.warning("復元エラー (%s): %s", filename, e)
                fail += 1

        # データセットを再読み込み
        dataset.load()
        self.clear_undo()
        return (success, fail)
