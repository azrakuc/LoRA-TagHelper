"""Safe write helpers for tag dictionary JSON files."""

import json
import logging
import re
import shutil
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple, Union

from .backup_manager import BACKUP_DIR_NAME
from .dictionary_merger import merge_tag_dictionaries, validate_merge_dictionary
from .tag_dictionary import (
    build_custom_tag_dict, build_empty_dictionary_template, build_group_order, load_tag_dictionary,
)
from core.i18n import tr

logger = logging.getLogger(__name__)

DICTIONARY_BACKUP_TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S-%f"
# 辞書のバックアップを残す個数（新しいものから数える。レビュー #20 の M1）
DICTIONARY_BACKUP_KEEP = 30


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
    raise FileExistsError(tr("辞書バックアップのファイル名を確保できませんでした: {backup_dir}", backup_dir=backup_dir))


def prune_dictionary_backups(backup_dir: Union[str, Path], source_name: str,
                             keep: int = DICTIONARY_BACKUP_KEEP) -> List[Path]:
    """Delete the oldest ``<source_name>.<timestamp>.bak`` files beyond the newest ``keep``; return the deleted paths.

    Only that exact name pattern is touched (both the older ``YYYYMMDD-HHMMSS`` and the current
    ``YYYYMMDD-HHMMSS-ffffff`` forms). Other dictionaries' backups, the dataset restore points that share the
    folder name, and any other file are never deleted. At least one backup is always kept. A file that
    cannot be deleted is logged and skipped.
    """
    folder = Path(backup_dir)
    if not folder.is_dir():
        return []
    pattern = re.compile(rf"^{re.escape(source_name)}\.(\d{{8}}-\d{{6}})(?:-(\d{{6}}))?\.bak$")
    found = []
    for entry in folder.iterdir():
        match = pattern.match(entry.name)
        if match and entry.is_file():
            found.append(((match.group(1), match.group(2) or "000000"), entry))
    found.sort(key=lambda item: item[0])
    surplus = found[:max(0, len(found) - max(1, keep))]
    deleted = []
    for _key, entry in surplus:
        try:
            entry.unlink()
        except OSError as error:
            logger.warning("古い辞書バックアップを削除できませんでした (%s): %s", entry, error)
        else:
            deleted.append(entry)
    return deleted


def backup_dictionary_file(path: Union[str, Path]) -> Path:
    """Copy a dictionary file into the sibling backup folder and return the copy.

    Afterwards the oldest backups of this dictionary beyond ``DICTIONARY_BACKUP_KEEP`` are removed.
    """
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(tr("辞書ファイルが見つかりません: {source}", source=source))
    backup_dir = source.parent / BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = _reserve_backup_path(backup_dir, source.name)
    try:
        shutil.copy2(source, backup_path)
    except BaseException:
        backup_path.unlink(missing_ok=True)
        raise
    try:
        prune_dictionary_backups(backup_dir, source.name)
    except OSError as error:  # 掃除に失敗しても、バックアップ自体は成功として返す
        logger.warning("辞書バックアップの掃除に失敗しました: %s", error)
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


# ---- 設定画面「使用するJSON辞書」の操作（Issue #4 で settings_view から移動） ----

def summarize_dictionary_file(path: Union[str, Path]) -> Tuple[List[str], int]:
    """辞書を読み込み、形を確かめて (カテゴリ順, タグ数) を返す。

    categories オブジェクトと category_order 配列がなければ ValueError。読めなければ OSError など。
    """
    dictionary = load_tag_dictionary(path)
    if not isinstance(dictionary.get("categories"), dict):
        raise ValueError(tr("categories オブジェクトがありません"))
    if not isinstance(dictionary.get("category_order"), list):
        raise ValueError(tr("category_order 配列がありません"))
    return build_group_order(dictionary), len(build_custom_tag_dict(dictionary))


def create_dictionary_template(path: Union[str, Path]) -> None:
    """空の辞書テンプレートを書き出す（既存のファイルは上書きする）。"""
    save_dictionary_atomic(path, build_empty_dictionary_template())


def load_dictionaries_for_merge(
    target_path: Union[str, Path], incoming_path: Union[str, Path],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """マージ先（現在の辞書）とマージ元を読み込み、形を確かめて返す。同じファイルなら ValueError。"""
    if Path(incoming_path).resolve() == Path(target_path).resolve():
        raise ValueError(tr("マージ元に現在の辞書と同じファイルは選択できません"))
    existing = validate_merge_dictionary(load_tag_dictionary(target_path))
    incoming = validate_merge_dictionary(load_dictionary_file(incoming_path))   # ZIP でもよい
    return existing, incoming


def save_merged_dictionary(
    target_path: Union[str, Path], existing: Dict[str, Any], incoming: Dict[str, Any], choices,
) -> Tuple[Dict[str, Any], Path]:
    """マージした辞書を作り、元の辞書をバックアップしてから保存する。(マージ後の辞書, バックアップ) を返す。"""
    merged = merge_tag_dictionaries(existing, incoming, choices)
    backup_path = backup_dictionary_file(target_path)
    save_dictionary_atomic(target_path, merged)
    return merged, backup_path


# ---- ZIP に入った JSON 辞書（v0.14.5）。ZIP の中の JSON は 1 つだけにする ----

def is_zip_path(path: Union[str, Path]) -> bool:
    return Path(path).suffix.lower() == ".zip"


def dictionary_name_in_zip(zip_path: Union[str, Path]) -> str:
    """ZIP の中の JSON 辞書の名前（ZIP の中のパス）。ない・2 つ以上・ZIP でなければ ValueError。

    フォルダ、macOS が足すファイル（``__MACOSX/``、``._`` で始まるもの）は数えない。
    """
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
    except zipfile.BadZipFile:
        raise ValueError(tr("ZIP ファイルとして読めませんでした: {path}", path=Path(zip_path).name)) from None
    candidates = [name for name in names if name.lower().endswith(".json") and not _is_macos_extra(name)]
    if not candidates:
        raise ValueError(tr("ZIP の中に JSON ファイルがありません: {path}", path=Path(zip_path).name))
    if len(candidates) > 1:
        raise ValueError(tr("ZIP の中に JSON ファイルが {count} 個あります。1 つだけ入れてください: {names}",
                            count=len(candidates), names=", ".join(candidates)))
    return candidates[0]


def _is_macos_extra(name: str) -> bool:
    path = PurePosixPath(name)
    return path.parts[0] == "__MACOSX" or path.name.startswith("._")


def _read_dictionary_bytes(zip_path: Union[str, Path]) -> Tuple[str, bytes]:
    name = dictionary_name_in_zip(zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        return name, archive.read(name)


def _parse_dictionary(data: bytes, name: str) -> Dict[str, Any]:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(tr("ZIP の中の {name} を JSON として読めませんでした: {error}", name=name, error=error)) from None


def load_dictionary_file(path: Union[str, Path]) -> Dict[str, Any]:
    """JSON 辞書を読む。ZIP なら、中の JSON（1 つだけ）を読む（ファイルは作らない）。"""
    if is_zip_path(path):
        name, data = _read_dictionary_bytes(path)
        return _parse_dictionary(data, name)
    return load_tag_dictionary(path)


def dictionary_path_from_zip(zip_path: Union[str, Path]) -> Path:
    """extract_dictionary_from_zip が書き出す先（ZIP と同じフォルダの、中の JSON と同じ名前）。"""
    return Path(zip_path).parent / PurePosixPath(dictionary_name_in_zip(zip_path)).name


def extract_dictionary_from_zip(zip_path: Union[str, Path], overwrite: bool = False) -> Path:
    """ZIP の中の JSON 辞書を、ZIP と同じフォルダに取り出して、そのパスを返す（使う辞書として選ぶため）。

    JSON として読めることを確かめてから書く。同じ名前のファイルがあれば、overwrite でなければ
    FileExistsError。上書きするときは、元のファイルを辞書のバックアップ（``.lora_taghelper_backups/``）に残す。
    書くときは一時ファイルを経由する（書きかけのファイルを残さない）。
    """
    name, data = _read_dictionary_bytes(zip_path)
    _parse_dictionary(data, name)
    target = Path(zip_path).parent / PurePosixPath(name).name
    if target.exists():
        if not overwrite:
            raise FileExistsError(tr("同じ名前のファイルがあります: {path}", path=target))
        backup_dictionary_file(target)
    temporary_path = target.with_name(target.name + ".tmp")
    try:
        temporary_path.write_bytes(data)
        temporary_path.replace(target)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    return target


__all__ = [
    "DICTIONARY_BACKUP_TIMESTAMP_FORMAT",
    "backup_dictionary_file",
    "create_dictionary_template",
    "dictionary_name_in_zip",
    "dictionary_path_from_zip",
    "extract_dictionary_from_zip",
    "is_zip_path",
    "load_dictionary_file",
    "load_dictionaries_for_merge",
    "save_dictionary_atomic",
    "save_merged_dictionary",
    "summarize_dictionary_file",
]
