import json
import logging
import os
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Tuple, Optional, Callable
from .dataset import DatasetModel, clamp_scan_depth, list_image_files
from core.i18n import N_, tr

logger = logging.getLogger(__name__)

BACKUP_DIR_NAME = ".lora_taghelper_backups"
# バックアップを取ったときに読み込んでいた階層の記録（Issue #26）。ないもの（以前のバックアップ）は階層 0
BACKUP_INFO_NAME = "backup_info.json"

# progress_callback に渡すフェーズ名（UI 側の進捗計算でも参照する）
PHASE_BACKUP = N_("バックアップ")
PHASE_SAVE_TXT = N_("txt保存")
PHASE_BACKUP_BEFORE_EMPTY_TXT = N_("既存txtをバックアップ中")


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
    raise FileExistsError(tr("バックアップフォルダ名を確保できませんでした: {root}", root=root))


def _write_backup_info(backup_dir: Path, depth: int) -> None:
    (backup_dir / BACKUP_INFO_NAME).write_text(
        json.dumps({"depth": clamp_scan_depth(depth)}), encoding="utf-8"
    )


def read_backup_depth(backup_dir: Path) -> int:
    """バックアップを取ったときの階層。記録がない・読めないときは 0（以前の、直下だけのバックアップ）。"""
    try:
        data = json.loads((Path(backup_dir) / BACKUP_INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return clamp_scan_depth(data.get("depth", 0)) if isinstance(data, dict) else 0


def _copy_into_backup(txt_path: Path, backup_dir: Path, relative_txt_path: Path) -> None:
    """データセットのフォルダの構造を残して、バックアップの中にコピーする（同じ名前の txt が重ならない）。"""
    dest = backup_dir / relative_txt_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(txt_path, dest)


class SaveResult:
    def __init__(self):
        self.success_count: int = 0
        self.fail_count: int = 0
        self.failed_files: List[Tuple[str, str]] = []  # (filename, error_message)
        self.backup_path: Optional[Path] = None


class BackupManager:
    """ディスク上の txt のバックアップ・保存・復元。メモリ上の Undo は core.undo_stack.UndoStack が扱う。"""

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
                _copy_into_backup(item.txt_path, backup_dir, item.relative_txt_path)
                copied_count += 1
            if progress_callback:
                progress_callback(PHASE_BACKUP, index, total)

        if copied_count == 0:
            shutil.rmtree(backup_dir, ignore_errors=True)
            return None

        _write_backup_info(backup_dir, dataset.depth)
        return backup_dir

    def create_backup_before_empty_txt_creation(
        self, folder_path: Path,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        depth: int = 0,
    ) -> Optional[Path]:
        """Back up existing image sidecars before adding empty sidecars.

        depth は、このあと読み込む階層（空の txt を作る範囲と同じにする）。"""
        folder = Path(folder_path)
        if not folder.is_dir():
            return None

        image_paths = list_image_files(folder, depth)
        txt_paths = [image.with_suffix(".txt") for image in image_paths]
        missing_exists = any(not txt_path.is_file() for txt_path in txt_paths)
        existing_txt_paths = [txt_path for txt_path in txt_paths if txt_path.is_file()]
        if not missing_exists or not existing_txt_paths:
            return None

        backup_dir = _create_unique_backup_dir(folder)
        try:
            total = len(existing_txt_paths)
            for index, txt_path in enumerate(existing_txt_paths, start=1):
                _copy_into_backup(txt_path, backup_dir, txt_path.relative_to(folder))
                if progress_callback:
                    progress_callback(PHASE_BACKUP_BEFORE_EMPTY_TXT, index, total)
            _write_backup_info(backup_dir, depth)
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
        - 書き込むのは変更のある画像（is_modified）だけ。変更のない画像の txt には触れない
        - txt がない画像でも、タグを追加するなどして変更があれば txt を新しく作る
          （空の txt をまとめて作るのは読み込み時の create_missing_txt で、ここではない）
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
            try:
                # UTF-8 で保存。一時ファイルに書いてから置き換える
                # （アトミック保存。辞書・AI会話状態と同じ方式）
                tmp_path = item.txt_path.with_name(
                    f".{item.txt_path.name}.{uuid.uuid4().hex[:8]}.tmp"
                )
                try:
                    tmp_path.write_text(item.current_caption, encoding="utf-8")
                    os.replace(tmp_path, item.txt_path)
                except Exception:
                    tmp_path.unlink(missing_ok=True)
                    raise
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
        再読込でメモリ上の状態が置き換わるため、呼び出し側で Undo 履歴を消すこと。

        バックアップの中の txt は、データセットのフォルダからの相対パスで元の場所に戻す（Issue #26）。
        バックアップにない txt を消すのは、バックアップを取ったときの階層の中だけ。それより深い
        サブフォルダの txt は、バックアップの対象外だったので触らない。
        """
        if not backup_dir.is_dir() or not dataset.folder_path:
            return (0, 0)

        backup_root = (dataset.folder_path / BACKUP_DIR_NAME).resolve()
        selected_backup = backup_dir.resolve()
        if selected_backup.parent != backup_root:
            return (0, 1)

        snapshot_files = {
            path.relative_to(selected_backup).as_posix(): path
            for path in selected_backup.rglob("*.txt")
            if path.is_file()
        }
        if not snapshot_files:
            return (0, 1)

        # Preserve the current on-disk state so an accidental restore is reversible.
        self.create_backup(dataset)

        success = 0
        fail = 0
        snapshot_names = set(snapshot_files)
        backup_depth = read_backup_depth(selected_backup)
        for item in dataset.items:
            if len(item.relative_path.parts) - 1 > backup_depth:
                continue  # バックアップを取ったときの階層より深い
            if item.txt_path.exists() and item.relative_txt_path.as_posix() not in snapshot_names:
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
                if not dest.parent.is_dir():
                    # 画像のあったサブフォルダがもうない。勝手にフォルダを作らず、失敗として数える
                    raise FileNotFoundError(dest.parent)
                shutil.copy2(txt_file, dest)
                success += 1
            except Exception as e:
                logger.warning("復元エラー (%s): %s", filename, e)
                fail += 1

        # データセットを再読み込み
        dataset.load()
        return (success, fail)
