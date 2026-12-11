"""タグセット（トリガー・衣装などのプロンプトの組）の保存と、公開用の一覧の組み立て（v0.15）。

タグセットはデータセットに 1 つの一覧で、<データセット>/.lora_taghelper_work/tag_sets.json に残す。
作業記録（state.json）とは別のファイルなので、「作業記録を消す」では消えない。タグと ``.txt`` には触れない。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

from .file_safety import load_json_or_backup, write_json
from .tag_parser import deduplicate_tags, format_tags, parse_tags
from .work_record import STATE_DIR_NAME

TAG_SETS_FILE_NAME = "tag_sets.json"
TAG_SETS_VERSION = 1
# 表情の見出し（親の名前にどれかがある）。抽出の登録先・自動の名前付け・並べ替えで使う
EXPRESSION_HEADING_WORDS = ("表情", "感情", "expression")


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


def is_expression_heading(name: str) -> bool:
    return any(word in name.lower() for word in EXPRESSION_HEADING_WORDS)


def _block_end(entries: Sequence[TagSetEntry], start: int) -> int:
    """start の親に続く、子の行の終わり（その次の番号）。"""
    end = start + 1
    while end < len(entries) and entries[end].is_child:
        end += 1
    return end


def find_expression_block(entries: Sequence[TagSetEntry], heading: str) -> Optional[Tuple[int, int]]:
    """表情の見出し（親）の行と、続く子の行の範囲 (開始, 終わり)。見出しがなければ None。

    heading（今の言語の見出し）と同じ名前を先に使う。なければ、表情の言葉がある最初の親
    （別の言語の表示で作った見出しにも続けて登録する）。
    """
    parents = [(index, e.name.strip()) for index, e in enumerate(entries) if not e.is_child]
    start = next((index for index, name in parents if name == heading), None)
    if start is None:
        start = next((index for index, name in parents if is_expression_heading(name)), None)
    return None if start is None else (start, _block_end(entries, start))


def expression_child_ranges(entries: Sequence[TagSetEntry], minimum: int = 1) -> List[Tuple[int, int]]:
    """表情の見出しの下の、子の行の範囲 (開始, 終わり)。子が minimum 行以上のものだけ。"""
    ranges = []
    for index, entry in enumerate(entries):
        if not entry.is_child and is_expression_heading(entry.name):
            end = _block_end(entries, index)
            if end - index - 1 >= minimum:
                ranges.append((index + 1, end))
    return ranges


def tag_sets_path(folder: Union[str, Path]) -> Path:
    return Path(folder) / STATE_DIR_NAME / TAG_SETS_FILE_NAME


def _parse_tag_sets(content) -> List[TagSetEntry]:
    return [TagSetEntry(str(s["name"]), str(s["tags"]), bool(s.get("child", False))) for s in content["sets"]]


def load_tag_sets(folder: Union[str, Path]) -> List[TagSetEntry]:
    """保存したタグセットを読む。ファイルがなければ空。

    読めない（権限など）ときは OSError。中身が壊れているときは、ファイルを退避してから ValueError。
    退避できなければ OSError（上書きして失わないように、呼び出し側は保存させない）。
    """
    return load_json_or_backup(tag_sets_path(folder), "タグセット", _parse_tag_sets) or []


def save_tag_sets(folder: Union[str, Path], entries: Sequence[TagSetEntry]) -> None:
    """entries を保存する。空ならファイルを消す。書けなければ OSError（前のファイルは残る）。"""
    path = tag_sets_path(folder)
    if not entries:
        path.unlink(missing_ok=True)
        return
    sets = [{"name": e.name, "tags": e.tags, "child": e.is_child} for e in entries]
    write_json(path, {"version": TAG_SETS_VERSION, "sets": sets})


__all__ = [
    "EXPRESSION_HEADING_WORDS", "TAG_SETS_FILE_NAME", "TagSetEntry", "expression_child_ranges",
    "find_expression_block", "format_publish_text", "is_expression_heading", "load_tag_sets", "normalize_entries",
    "normalize_tags", "save_tag_sets", "tag_sets_path",
]
