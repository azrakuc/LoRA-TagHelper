import re
from typing import List, Set

WEIGHT_SUFFIX_PATTERN = re.compile(r":\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*$")


def _wrapped_in_parentheses(text: str) -> bool:
    """先頭の ( と末尾の ) が対になって、全体を囲んでいるか。

    ``(o)_(o)`` のように、先頭の ( が途中で閉じるタグは囲まれていない（外すと ``o)_(o`` に壊れる）。
    エスケープした括弧（``\\(``）は数えない。
    """
    if len(text) < 2 or not text.startswith("(") or not text.endswith(")"):
        return False
    depth = 0
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0 and index < len(text) - 1:
                return False
    return depth == 0


def strip_tag_weight(tag: str) -> str:
    """Remove Stable Diffusion emphasis wrappers and numeric tag weights.

    重みとみなすのは、前にタグ名が残る ``:数値`` だけ。タグ名が空（``:3``）や数字だけ（``0:00``・``7:08``）の
    ときは、顔文字や時刻の Danbooru タグなので変えない。括弧は、全体を囲む対の括弧だけを外す。
    """
    cleaned = tag.strip()
    changed = False
    while _wrapped_in_parentheses(cleaned):
        cleaned = cleaned[1:-1].strip()
        changed = True

    weighted = WEIGHT_SUFFIX_PATTERN.search(cleaned)
    if weighted:
        name = cleaned[:weighted.start()].strip()
        if name and not name.isdigit():
            cleaned = name
            changed = True

    return cleaned if changed else tag


def parse_tags(text: str) -> List[str]:
    """カンマ区切りのテキストからタグリストを解析。順序を維持し、空タグを除外。"""
    if not text:
        return []
    raw_tags = text.split(",")
    tags = []
    for t in raw_tags:
        cleaned = t.strip()
        if cleaned:
            tags.append(cleaned)
    return tags


def format_tags(tags: List[str]) -> str:
    """タグリストを標準的なカンマ区切り文字列にフォーマット"""
    return ", ".join(tags)


def deduplicate_tags(tags: List[str]) -> List[str]:
    """順序を維持したまま完全に同一の重複タグを除去"""
    seen: Set[str] = set()
    result = []
    for tag in tags:
        if tag not in seen:
            seen.add(tag)
            result.append(tag)
    return result


def remove_exact_tag(tags: List[str], target_tag: str) -> List[str]:
    """
    指定タグと完全一致するもののみを削除（部分一致削除は行わない）。
    大文字小文字も含めて厳密に完全一致判定。
    """
    return [t for t in tags if t != target_tag]
