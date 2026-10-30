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


def parse_fixed_tag_positions(text: str) -> Dict[str, int]:
    """Parse one-based ``tag = position`` lines into zero-based positions."""
    positions: Dict[str, int] = {}
    used_positions: Dict[int, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"{line_number}行目: 'タグ名 = 位置' の形式で入力してください")
        tag, raw_position = line.rsplit("=", 1)
        normalized = normalize_tag(tag)
        if not normalized:
            raise ValueError(f"{line_number}行目: タグ名が空です")
        try:
            position = int(raw_position.strip())
        except ValueError as error:
            raise ValueError(f"{line_number}行目: 位置は1以上の整数で指定してください") from error
        if position < 1:
            raise ValueError(f"{line_number}行目: 位置は1以上の整数で指定してください")
        if normalized in positions:
            raise ValueError(f"{line_number}行目: タグ '{tag.strip()}' が重複しています")
        if position in used_positions:
            raise ValueError(
                f"{line_number}行目: 位置 {position} は '{used_positions[position]}' と重複しています"
            )
        positions[normalized] = position - 1
        used_positions[position] = tag.strip()
    return positions


class TagSorter:
    @staticmethod
    def get_tag_group(
        tag: str,
        custom_dict: Optional[Dict[str, str]] = None,
        legacy_group_map: Optional[Dict[str, str]] = None,
        strict_mode: bool = False,
    ) -> str:
        """
        タグの所属グループIDを判定して返す。
        優先順位:
        1. ユーザーカスタム辞書 (完全一致)
        2. 組み込みDanbooru辞書 (完全一致) — strict_mode=True かつ custom_dict がある場合はスキップ
        3. ルールベース推定パターン (サフィックス/プレフィックス) — 同上
        4. 該当なし -> 'other'

        strict_mode:
            True かつ custom_dict が渡されている場合、custom_dict に見つからないタグは
            即座に 'other' を返し、組み込み辞書・ルール判定をスキップする。
            JSON辞書設定時に組み込み辞書の意図しない分類が混ざる問題を防ぐ（SPEC §5, §8）。
            False（デフォルト）は従来の動作と完全に同じ。
        """
        norm_tag = normalize_tag(tag)
        if not norm_tag:
            return "other"
        group_map = legacy_group_map or {}

        # 1. ユーザーカスタム辞書 (完全一致)
        if custom_dict:
            # key も正規化して比較
            for k, grp in custom_dict.items():
                if normalize_tag(k) == norm_tag:
                    return group_map.get(grp, grp)
            # 厳密モード: custom_dict に見つからなければ即座に other を返す
            if strict_mode:
                return "other"

        # 2. 組み込みDanbooru辞書 (完全一致)
        if norm_tag in BUILTIN_TAG_DICT:
            group = BUILTIN_TAG_DICT[norm_tag]
            return group_map.get(group, group)

        # 3. ルールベース推定パターン
        for pattern, match_type, group_id in RULE_BASED_PATTERNS:
            p = pattern.lower()
            matched = (
                (match_type == "prefix" and norm_tag.startswith(p))
                or (match_type == "suffix" and (norm_tag == p or norm_tag.endswith(" " + p) or norm_tag.endswith(p)))
                or (match_type == "contains" and p in norm_tag)
                or (match_type == "exact" and norm_tag == p)
            )
            if matched:
                return group_map.get(group_id, group_id)

        # 4. その他
        return "other"

    @classmethod
    def sort_caption_tags(
        cls,
        tags: List[str],
        fixed_count: int = 1,
        group_order: Optional[List[str]] = None,
        custom_dict: Optional[Dict[str, str]] = None,
        legacy_group_map: Optional[Dict[str, str]] = None,
        fixed_positions: Optional[Dict[str, int]] = None,
        tag_dict_index: Optional[Dict[str, int]] = None,
        strict_mode: bool = False,
    ) -> List[str]:
        """
        タグリストを指定されたルールで自動整列。
        - 先頭 fixed_count 個は固定
        - 残りのタグを group_order の優先順でバケット分類

        tag_dict_index:
            辞書の tags 配列内ゼロ始まりインデックス { 正規化済みタグ -> int }。
            渡された場合、各バケット内をこのインデックス昇順でソートする。
            辞書未登録タグは float('inf') 扱いでバケット末尾に送る。
            None（デフォルト）の場合は元の入力順維持（従来互換）。

        strict_mode:
            True の場合、custom_dict にないタグを組み込み辞書へフォールバックせず
            other へ送る。False（デフォルト）は従来動作と同じ。
        """
        if not tags:
            return []

        order = group_order or DEFAULT_GROUP_ORDER
        # 確実に "other" を順序の末尾に含める
        effective_order = [g for g in order if g != "other"] + ["other"]

        # Explicit positions are applied after category sorting and override the fixed prefix.
        requested_positions = {
            normalize_tag(tag): max(0, int(position))
            for tag, position in (fixed_positions or {}).items()
        }
        positioned_tags = []
        movable_tags = []
        for index, tag in enumerate(tags):
            position = requested_positions.get(normalize_tag(tag))
            if position is None:
                movable_tags.append(tag)
            else:
                positioned_tags.append((position, index, tag))

        fixed_count = max(0, min(fixed_count, len(movable_tags)))
        fixed_tags = movable_tags[:fixed_count]
        target_tags = movable_tags[fixed_count:]

        # バケット初期化
        buckets: Dict[str, List[str]] = {g: [] for g in effective_order}

        for tag in target_tags:
            group = cls.get_tag_group(tag, custom_dict, legacy_group_map, strict_mode)
            if group in buckets:
                buckets[group].append(tag)
            else:
                buckets["other"].append(tag)

        # 指定順序で結合（tag_dict_index が渡されている場合はバケット内をインデックス昇順にソート）
        sorted_remaining: List[str] = []
        for g in effective_order:
            bucket = buckets[g]
            if tag_dict_index is not None:
                # 辞書登録タグはインデックス順、未登録タグは inf 扱いでバケット末尾へ。
                # 同じインデックス同士は元の入力順を維持する（enumerate で安定ソート）。
                bucket = sorted(
                    bucket,
                    key=lambda t: tag_dict_index.get(normalize_tag(t), float("inf")),
                )
            sorted_remaining.extend(bucket)

        result = fixed_tags + sorted_remaining
        inserted_by_position: Dict[int, int] = {}
        for position, _, tag in sorted(positioned_tags):
            insertion_index = min(position + inserted_by_position.get(position, 0), len(result))
            result.insert(insertion_index, tag)
            inserted_by_position[position] = inserted_by_position.get(position, 0) + 1
        return result

    @classmethod
    def sort_dataset(
        cls,
        dataset: DatasetModel,
        fixed_count: int = 1,
        group_order: Optional[List[str]] = None,
        custom_dict: Optional[Dict[str, str]] = None,
        legacy_group_map: Optional[Dict[str, str]] = None,
        fixed_positions: Optional[Dict[str, int]] = None,
        source_tags_by_path: Optional[Dict[str, List[str]]] = None,
        tag_dict_index: Optional[Dict[str, int]] = None,
        strict_mode: bool = False,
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
                (source_tags_by_path or {}).get(str(item.image_path), item.current_tags),
                fixed_count=fixed_count,
                group_order=group_order,
                custom_dict=custom_dict,
                legacy_group_map=legacy_group_map,
                fixed_positions=fixed_positions,
                tag_dict_index=tag_dict_index,
                strict_mode=strict_mode,
            )
            if new_tags != item.current_tags:
                item.current_tags = new_tags
                item.has_txt = True
                modified_count += 1

        return modified_count
