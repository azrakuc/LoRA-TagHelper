"""LoRA-TagHelper のカテゴリ（JSON辞書 / TagSorter）を AIタグ補完から使うための橋渡し.

ai-assist の CategoryDictionary と同じ使い方（categories / is_excluded / display_categories /
all_categories / is_empty）を提供する。カテゴリは ID（例: face_hair, hair）で扱い、
表示するときだけラベルに変換する。
"""
from __future__ import annotations

from typing import Callable, Iterable

from .booru_dictionary import normalize_tag as booru_normalize
from ..i18n import N_, tr

EXCLUDE = "_exclude"
UNCATEGORIZED = N_("未分類")
OTHER = "other"


class CategoryMap:
    def __init__(
        self,
        classify: Callable[[str], str],
        order: Iterable[str],
        labels: dict[str, str] | None = None,
        excluded: Iterable[str] = (),
    ) -> None:
        self._classify = classify
        self._order = [c for c in order if c and c != OTHER]
        self._labels = dict(labels or {})
        self._excluded = {booru_normalize(t) for t in excluded if t and t.strip()}

    @classmethod
    def from_config(cls, config_mgr) -> "CategoryMap":
        """設定中の辞書・カテゴリ順・問答無用の削除タグから作る（辞書が壊れていれば組み込み分類）."""
        return cls(config_mgr.get_tag_group_classifier(), config_mgr.get_tag_dictionary_group_order(),
                   config_mgr.get_category_labels(), config_mgr.effective_always_delete_tags())

    @property
    def is_empty(self) -> bool:
        return not self._order

    def categories(self, tag: str) -> list[str]:
        """カテゴリID一覧。分類できない（other）・対象外のカテゴリは空リスト（未分類）."""
        group = self._classify(tag)  # TagSorter は "_" と空白の違いを吸収する
        return [group] if group in self._order else []

    def is_excluded(self, tag: str) -> bool:
        """問答無用の削除タグは AI の候補にも出さない."""
        return booru_normalize(tag) in self._excluded

    def label(self, category: str) -> str:
        return self._labels.get(category, category)

    def display_categories(self, tag: str) -> list[str]:
        return [self.label(c) for c in self.categories(tag)] or [tr(UNCATEGORIZED)]

    def all_categories(self) -> list[str]:
        return list(self._order)
