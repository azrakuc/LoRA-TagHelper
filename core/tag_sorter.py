# -*- coding: utf-8 -*-
"""
タグ自動整列（オートソート）エンジン
"""
from typing import List, Dict, Optional, Tuple
from .default_tag_dict import (
    BUILTIN_TAG_DICT,
    DEFAULT_GROUP_ORDER,
    RULE_BASED_PATTERNS
)
from .dataset import DatasetModel, ImageItem


def normalize_tag(tag: str) -> str:
    """タグのスペース/アンダースコアを小文字スペース区切りに統一"""
    return tag.lower().replace("_", " ").strip()


class TagSorter:
    @staticmethod
    def get_tag_group(tag: str, custom_dict: Optional[Dict[str, str]] = None) -> str:
        """
        タグの所属グループIDを判定して返す。
        優先順位:
        1. ユーザーカスタム辞書 (完全一致)
        2. 組み込みDanbooru辞書 (完全一致)
        3. ルールベース推定パターン (サフィックス/プレフィックス)
        4. 該当なし -> 'other'
        """
        norm_tag = normalize_tag(tag)
        if not norm_tag:
            return "other"

        # 1. ユーザーカスタム辞書 (完全一致)
        if custom_dict:
            # key も正規化して比較
            for k, grp in custom_dict.items():
                if normalize_tag(k) == norm_tag:
                    return grp

        # 2. 組み込みDanbooru辞書 (完全一致)
        if norm_tag in BUILTIN_TAG_DICT:
            return BUILTIN_TAG_DICT[norm_tag]

        # 3. ルールベース推定パターン
        for pattern, match_type, group_id in RULE_BASED_PATTERNS:
            p = pattern.lower()
            if match_type == "prefix" and norm_tag.startswith(p):
                return group_id
            elif match_type == "suffix" and (norm_tag == p or norm_tag.endswith(" " + p) or norm_tag.endswith(p)):
                return group_id
            elif match_type == "contains" and p in norm_tag:
                return group_id
            elif match_type == "exact" and norm_tag == p:
                return group_id

        # 4. その他
        return "other"

    @classmethod
    def sort_caption_tags(
        cls,
        tags: List[str],
        fixed_count: int = 1,
        group_order: Optional[List[str]] = None,
        custom_dict: Optional[Dict[str, str]] = None
    ) -> List[str]:
        """
        タグリストを指定されたルールで自動整列。
        - 先頭 fixed_count 個は固定
        - 残りのタグを group_order の優先順でバケット分類（元の相対順序を維持）
        """
        if not tags:
            return []

        order = group_order or DEFAULT_GROUP_ORDER
        # 確実に "other" を順序の末尾に含める
        effective_order = [g for g in order if g != "other"] + ["other"]

        # 先頭固定タグとソート対象タグを分離
        fixed_count = max(0, min(fixed_count, len(tags)))
        fixed_tags = tags[:fixed_count]
        target_tags = tags[fixed_count:]

        # バケット初期化
        buckets: Dict[str, List[str]] = {g: [] for g in effective_order}

        for tag in target_tags:
            group = cls.get_tag_group(tag, custom_dict)
            if group in buckets:
                buckets[group].append(tag)
            else:
                buckets["other"].append(tag)

        # 指定順序で結合
        sorted_remaining: List[str] = []
        for g in effective_order:
            sorted_remaining.extend(buckets[g])

        return fixed_tags + sorted_remaining

    @classmethod
    def sort_dataset(
        cls,
        dataset: DatasetModel,
        fixed_count: int = 1,
        group_order: Optional[List[str]] = None,
        custom_dict: Optional[Dict[str, str]] = None
    ) -> int:
        """
        データセット内の全画像のタグを一括ソート。
        変更があった画像数を返す。
        """
        modified_count = 0
        for item in dataset.items:
            if not item.current_tags:
                continue
            new_tags = cls.sort_caption_tags(
                item.current_tags,
                fixed_count=fixed_count,
                group_order=group_order,
                custom_dict=custom_dict
            )
            if new_tags != item.current_tags:
                item.current_tags = new_tags
                item.has_txt = True
                modified_count += 1

        return modified_count
