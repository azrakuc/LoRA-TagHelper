"""タグセット（トリガー・衣装などのプロンプトの組）の保存と、公開用の一覧の組み立て（v0.15）。

タグセットはデータセットに 1 つの一覧で、<データセット>/.lora_taghelper_work/tag_sets.json に残す。
作業記録（state.json）とは別のファイルなので、「作業記録を消す」では消えない。タグと ``.txt`` には触れない。
"""

import json
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Union

from .file_safety import backup_corrupt_file
from .tag_parser import deduplicate_tags, format_tags, parse_tags
from .work_record import STATE_DIR_NAME

logger = logging.getLogger(__name__)

TAG_SETS_FILE_NAME = "tag_sets.json"
TAG_SETS_VERSION = 1


@dataclass(frozen=True)
class TagSetEntry:
    name: str = ""          # 何のプロンプトか（例: トリガー (Trigger)）
    tags: str = ""          # カンマ区切りのタグ
    is_child: bool = False  # すぐ上の親の派生（例: 髪結い）


def normalize_tags(text: str) -> str:
    """前後の空白と空のタグを除き、重なったタグを 1 つにする。並び順は入力のまま。改行も区切りにする。"""
    return format_tags(deduplicate_tags(parse_tags(text.replace("\r", "\n").replace("\n", ","))))


def normalize_entries(entries: Sequence[TagSetEntry]) -> List[TagSetEntry]:
    """保存する形にする。名前もタグもない行は除く。"""
    normalized = (TagSetEntry(e.name.strip(), normalize_tags(e.tags), e.is_child) for e in entries)
    return [e for e in normalized if e.name or e.tags]


def format_publish_text(entries: Sequence[TagSetEntry]) -> str:
    """公開用の一覧。親の前に空行を 1 行入れ、子は「- 名前」で親の下に続ける（字下げはしない）。"""
    lines: List[str] = []
    for entry in normalize_entries(entries):
        if lines and not entry.is_child:
            lines.append("")
        if entry.name:
            lines.append(f"- {entry.name}" if entry.is_child else entry.name)
        if entry.tags:
            lines.append(entry.tags + ",")
    return "\n".join(lines)


def tag_sets_path(folder: Union[str, Path]) -> Path:
    return Path(folder) / STATE_DIR_NAME / TAG_SETS_FILE_NAME


def load_tag_sets(folder: Union[str, Path]) -> List[TagSetEntry]:
    """保存したタグセットを読む。ファイルがなければ空。

    読めない（権限など）ときは OSError。中身が壊れているときは、ファイルを退避してから ValueError。
    退避できなければ OSError（上書きして失わないように、呼び出し側は保存させない）。
    """
    path = tag_sets_path(folder)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    try:
        sets = json.loads(data.decode("utf-8"))["sets"]
        return [TagSetEntry(str(s["name"]), str(s["tags"]), bool(s.get("child", False))) for s in sets]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("タグセットのファイルが壊れています (%s): %s", path, error)
        backup = backup_corrupt_file(path, "タグセット")
        if backup is None:
            raise OSError(f"cannot move the broken file: {path}") from error
        raise ValueError(backup.name) from error


def save_tag_sets(folder: Union[str, Path], entries: Sequence[TagSetEntry]) -> None:
    """entries を保存する。空ならファイルを消す。書けなければ OSError（前のファイルは残る）。"""
    path = tag_sets_path(folder)
    if not entries:
        path.unlink(missing_ok=True)
        return
    sets = [{"name": e.name, "tags": e.tags, "child": e.is_child} for e in entries]
    write_json(path, {"version": TAG_SETS_VERSION, "sets": sets})


def write_json(path: Path, content: dict) -> None:
    """一時ファイルに書いてから置き換える。書けなければ OSError（前のファイルは残る）。"""
    data = json.dumps(content, ensure_ascii=False, indent=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(data, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


__all__ = [
    "TAG_SETS_FILE_NAME", "TagSetEntry", "format_publish_text", "load_tag_sets", "normalize_entries",
    "normalize_tags", "save_tag_sets", "tag_sets_path", "write_json",
]
