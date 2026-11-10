"""Safe write helpers for tag dictionary JSON files."""

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Union

from .backup_manager import BACKUP_DIR_NAME

DICTIONARY_BACKUP_TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S-%f"


_MAX_TIMESTAMP_SHIFTS = 10_000


def _reserve_backup_path(backup_dir: Path, source_name: str, now: Optional[datetime] = None) -> Path:
    """Create an empty, not-yet-used ``<name>.<timestamp>.bak`` and return its path.

    The timestamp is advanced by 1 microsecond while the name is taken, so an
    existing backup is never overwritten (the Windows clock has ~1 ms resolution).
    """
    timestamp = now or datetime.now()
    for _ in range(_MAX_TIMESTAMP_SHIFTS):
        candidate = backup_dir / f"{source_name}.{timestamp.strftime(DICTIONARY_BACKUP_TIMESTAMP_FORMAT)}.bak"
        try:
            with candidate.open("xb"):
                return candidate
        except FileExistsError:
            timestamp += timedelta(microseconds=1)
    raise FileExistsError(f"辞書バックアップのファイル名を確保できませんでした: {backup_dir}")


def backup_dictionary_file(path: Union[str, Path]) -> Path:
    """Copy a dictionary file into the sibling backup folder and return the copy."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"辞書ファイルが見つかりません: {source}")
    backup_dir = source.parent / BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = _reserve_backup_path(backup_dir, source.name)
    try:
        shutil.copy2(source, backup_path)
    except BaseException:
        backup_path.unlink(missing_ok=True)
        raise
    return backup_path


def save_dictionary_atomic(path: Union[str, Path], dictionary: Dict[str, Any]) -> None:
    """Write dictionary JSON through a temporary file, then replace the target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = target.with_name(target.name + ".tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(dictionary, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary_path.replace(target)


__all__ = [
    "DICTIONARY_BACKUP_TIMESTAMP_FORMAT",
    "backup_dictionary_file",
    "save_dictionary_atomic",
]
