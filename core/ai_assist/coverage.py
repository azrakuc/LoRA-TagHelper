"""カテゴリ充足状況の判定（カテゴリ辞書がある場合のみ有効）."""
from __future__ import annotations

from .categories import EXCLUDE, CategoryMap


def coverage(tags: list[str], catdict: CategoryMap) -> dict[str, list[str]]:
    """カテゴリ → そのカテゴリを満たすタグ一覧."""
    result: dict[str, list[str]] = {c: [] for c in catdict.all_categories()}
    for tag in tags:
        for c in catdict.categories(tag):
            if c != EXCLUDE:
                result.setdefault(c, []).append(tag)
    return result


def missing_categories(
    tags: list[str], catdict: CategoryMap, focus: list[str] | None = None
) -> list[str]:
    """タグが1つも無いカテゴリ。focus 指定時はその範囲のみ判定."""
    if catdict.is_empty:
        return []
    cov = coverage(tags, catdict)
    scope = focus or catdict.all_categories()
    return [c for c in scope if not cov.get(c)]
