import re
from typing import List, Set

WEIGHT_SUFFIX_PATTERN = re.compile(r":\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*$")


def strip_tag_weight(tag: str) -> str:
    """Remove Stable Diffusion emphasis wrappers and numeric tag weights."""
    cleaned = tag.strip()
    changed = False
    while len(cleaned) >= 2 and cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1].strip()
        changed = True

    weighted = WEIGHT_SUFFIX_PATTERN.search(cleaned)
    if weighted:
        cleaned = cleaned[:weighted.start()].strip()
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


def remove_exact_tags(tags: List[str], target_tags: Set[str]) -> List[str]:
    """
    指定されたタグ集合に含まれるタグと完全一致するもののみを削除。
    """
    return [t for t in tags if t not in target_tags]


def replace_exact_tag(tags: List[str], old_tag: str, new_tag: str) -> List[str]:
    """
    指定タグと完全一致するものを新しいタグ名に置き換える。
    new_tag が空文字なら削除と同じ。
    """
    new_tag_cleaned = new_tag.strip()
    result = []
    for t in tags:
        if t == old_tag:
            if new_tag_cleaned:
                result.append(new_tag_cleaned)
        else:
            result.append(t)
    return result
