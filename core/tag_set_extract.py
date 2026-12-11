"""選んだ画像のキャプションから、タグセットの行を作る（プロンプトセット抽出、v0.15）。

1 画像を 1 行にして、要らないタグはまとめて除外する。除外したタグはデータセットごとに
<データセット>/.lora_taghelper_work/tag_set_extract.json に覚え、次の抽出で最初から除外にする。
キャプションには触れない。
"""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Iterable, List, Sequence, Set, Tuple, Union

from .file_safety import load_json_or_backup, write_json
from .tag_parser import deduplicate_tags, format_tags, parse_tags
from .tag_set import TagSetEntry
from .work_record import STATE_DIR_NAME

EXCLUDED_FILE_NAME = "tag_set_extract.json"
EXCLUDED_VERSION = 1

ImageTags = Tuple[str, Sequence[str]]   # (行の名前, 画像のタグ)


@dataclass(frozen=True)
class ExtractResult:
    entries: List[TagSetEntry]  # 登録する行（すべて子）
    empty: int                  # タグが残らず、登録しない画像の数
    merged: int                 # 同じタグの行があるので、まとめた画像の数


def count_tags(images: Sequence[ImageTags]) -> List[Tuple[str, int]]:
    """(タグ, そのタグがある画像の数)。多い順で、同じ数なら先に出てきた順。"""
    counts: Counter = Counter()
    for _name, tags in images:
        counts.update(deduplicate_tags(list(tags)))
    return counts.most_common()


def build_rows(images: Sequence[ImageTags], excluded: Collection[str],
               existing_tags: Iterable[str] = ()) -> ExtractResult:
    """除外を反映した行を作る。タグの組が同じ行は、最初の 1 行だけにする（並び順の違いは同じとみなす）。

    existing_tags: すでに登録してある行のタグ。同じ組の画像は、もう一度は登録しない。
    """
    seen = {frozenset(parse_tags(text)) for text in existing_tags}
    entries: List[TagSetEntry] = []
    empty = merged = 0
    for name, tags in images:
        kept = [tag for tag in deduplicate_tags(list(tags)) if tag not in excluded]
        key = frozenset(kept)
        if not kept:
            empty += 1
        elif key in seen:
            merged += 1
        else:
            seen.add(key)
            entries.append(TagSetEntry(name, format_tags(kept), True))
    return ExtractResult(entries, empty, merged)


def excluded_tags_path(folder: Union[str, Path]) -> Path:
    return Path(folder) / STATE_DIR_NAME / EXCLUDED_FILE_NAME


def _parse_excluded(content) -> Set[str]:
    tags = content["excluded"]
    if not isinstance(tags, list):
        raise TypeError("excluded is not a list")
    return {str(tag) for tag in tags}


def load_excluded_tags(folder: Union[str, Path]) -> Set[str]:
    """覚えた除外タグ。ファイルがなければ空。壊れたファイルは退避して空にする。

    読めない（退避もできない）ときは OSError（呼び出し側は上書きしない）。
    """
    try:
        return load_json_or_backup(excluded_tags_path(folder), "除外タグ", _parse_excluded) or set()
    except ValueError:      # 壊れていて退避した
        return set()


def save_excluded_tags(folder: Union[str, Path], tags: Collection[str]) -> None:
    """除外タグを覚える。空ならファイルを消す。書けなければ OSError。"""
    path = excluded_tags_path(folder)
    if not tags:
        path.unlink(missing_ok=True)
        return
    write_json(path, {"version": EXCLUDED_VERSION, "excluded": sorted(tags)})


__all__ = [
    "EXCLUDED_FILE_NAME", "ExtractResult", "build_rows", "count_tags", "excluded_tags_path", "load_excluded_tags",
    "save_excluded_tags",
]
