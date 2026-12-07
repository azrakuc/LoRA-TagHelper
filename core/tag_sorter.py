# -*- coding: utf-8 -*-
"""
タグ自動整列（オートソート）エンジン
"""
from typing import Callable, List, Dict, Optional, Sequence, Tuple
from .default_tag_dict import (
    BUILTIN_TAG_DICT,
    DEFAULT_GROUP_ORDER,
    RULE_BASED_PATTERNS
)
from .dataset import DatasetModel, ImageItem
# 正規化はアプリ全体で tag_dictionary.normalize_tag に統一する（従来の import 経路も維持）
from .tag_dictionary import normalize_tag
from core.i18n import tr

# カスタム辞書に該当がないことを表す番兵（辞書の値に None が入っていても区別できる）
_NOT_FOUND = object()

# ルールパターンは読み込み時に一度だけ小文字化しておく
_LOWERED_RULE_PATTERNS: Tuple[Tuple[str, str, str], ...] = tuple(
    (pattern.lower(), match_type, group_id)
    for pattern, match_type, group_id in RULE_BASED_PATTERNS
)


def _build_normalized_custom_dict(custom_dict: Dict[str, str]) -> Dict[str, str]:
    """custom_dict のキーを正規化した辞書を作る。

    同じ正規化キーが複数ある場合は先に出現したものを採用する
    （get_tag_group の線形走査で最初に一致したものが返る挙動と同じ）。
    """
    normalized: Dict[str, str] = {}
    for key, group in custom_dict.items():
        normalized.setdefault(normalize_tag(key), group)
    return normalized


def parse_fixed_tag_positions(text: str) -> Dict[str, int]:
    """Parse one-based ``tag = position`` lines into zero-based positions."""
    positions: Dict[str, int] = {}
    used_positions: Dict[int, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(tr("{line_number}行目: 'タグ名 = 位置' の形式で入力してください", line_number=line_number))
        tag, raw_position = line.rsplit("=", 1)
        normalized = normalize_tag(tag)
        if not normalized:
            raise ValueError(tr("{line_number}行目: タグ名が空です", line_number=line_number))
        try:
            position = int(raw_position.strip())
        except ValueError as error:
            raise ValueError(tr("{line_number}行目: 位置は1以上の整数で指定してください", line_number=line_number)) from error
        if position < 1:
            raise ValueError(tr("{line_number}行目: 位置は1以上の整数で指定してください", line_number=line_number))
        if normalized in positions:
            raise ValueError(tr("{line_number}行目: タグ '{tag}' が重複しています", line_number=line_number, tag=tag.strip()))
        if position in used_positions:
            raise ValueError(
                tr("{line_number}行目: 位置 {position} は '{used_positions}' と重複しています", line_number=line_number, position=position, used_positions=used_positions[position])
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

        単発の判定用。custom_dict を先頭から走査し、最初に一致したものを使う。
        多数のタグを判定する sort_caption_tags / sort_dataset は、正規化済み辞書を
        一度だけ作って辞書引きするため、こちらを経由しない。
        """
        norm_tag = normalize_tag(tag)
        if not norm_tag:
            return "other"
        custom_group = _NOT_FOUND
        if custom_dict:
            # key も正規化して比較（最初に一致したものを採用）
            for key, group in custom_dict.items():
                if normalize_tag(key) == norm_tag:
                    custom_group = group
                    break
        return TagSorter._resolve_group(
            norm_tag, custom_group, bool(custom_dict), legacy_group_map, strict_mode
        )

    @staticmethod
    def build_group_classifier(
        custom_dict: Optional[Dict[str, str]] = None,
        legacy_group_map: Optional[Dict[str, str]] = None,
        strict_mode: bool = False,
    ) -> Callable[[str], str]:
        """get_tag_group(tag, custom_dict, legacy_group_map, strict_mode) と同じ結果を返す判定関数を作る。

        custom_dict の正規化を一度だけ行うため、多数のタグを判定する画面ではこちらを使う。
        """
        normalized_custom_dict = _build_normalized_custom_dict(custom_dict) if custom_dict else None

        def classify(tag: str) -> str:
            return TagSorter._lookup_group(tag, normalized_custom_dict, legacy_group_map, strict_mode)

        return classify

    @staticmethod
    def _resolve_group(
        norm_tag: str,
        custom_group,
        has_custom_dict: bool,
        legacy_group_map: Optional[Dict[str, str]],
        strict_mode: bool,
    ) -> str:
        """正規化済みタグとカスタム辞書の検索結果から、グループIDを決める。"""
        group_map = legacy_group_map or {}

        # 1. ユーザーカスタム辞書 (完全一致)
        if custom_group is not _NOT_FOUND:
            return group_map.get(custom_group, custom_group)
        # 厳密モード: custom_dict に見つからなければ即座に other を返す
        if has_custom_dict and strict_mode:
            return "other"

        # 2. 組み込みDanbooru辞書 (完全一致)
        if norm_tag in BUILTIN_TAG_DICT:
            group = BUILTIN_TAG_DICT[norm_tag]
            return group_map.get(group, group)

        # 3. ルールベース推定パターン
        for pattern, match_type, group_id in _LOWERED_RULE_PATTERNS:
            matched = (
                (match_type == "prefix" and norm_tag.startswith(pattern))
                or (match_type == "suffix" and norm_tag.endswith(pattern))
                or (match_type == "contains" and pattern in norm_tag)
                or (match_type == "exact" and norm_tag == pattern)
            )
            if matched:
                return group_map.get(group_id, group_id)

        # 4. その他
        return "other"

    @staticmethod
    def _lookup_group(
        tag: str,
        normalized_custom_dict: Optional[Dict[str, str]],
        legacy_group_map: Optional[Dict[str, str]],
        strict_mode: bool,
    ) -> str:
        """正規化済みカスタム辞書を辞書引きする、get_tag_group と同等の判定。"""
        norm_tag = normalize_tag(tag)
        if not norm_tag:
            return "other"
        custom_group = (
            normalized_custom_dict.get(norm_tag, _NOT_FOUND)
            if normalized_custom_dict else _NOT_FOUND
        )
        return TagSorter._resolve_group(
            norm_tag, custom_group, bool(normalized_custom_dict), legacy_group_map, strict_mode
        )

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
        normalized_custom_dict = _build_normalized_custom_dict(custom_dict) if custom_dict else None
        return cls._sort_tags(
            tags, fixed_count, group_order, normalized_custom_dict, legacy_group_map,
            fixed_positions, tag_dict_index, strict_mode,
        )

    @classmethod
    def _sort_tags(
        cls,
        tags: List[str],
        fixed_count: int,
        group_order: Optional[List[str]],
        normalized_custom_dict: Optional[Dict[str, str]],
        legacy_group_map: Optional[Dict[str, str]],
        fixed_positions: Optional[Dict[str, int]],
        tag_dict_index: Optional[Dict[str, int]],
        strict_mode: bool,
        group_of: Optional[Dict[str, str]] = None,
    ) -> List[str]:
        """sort_caption_tags の本体。カスタム辞書は正規化済みのものを受け取る。

        group_of: タグ → グループを覚えておく dict（多くの画像を並べるとき、同じタグを判定し直さない）。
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
            group = group_of.get(tag) if group_of is not None else None
            if group is None:
                group = cls._lookup_group(tag, normalized_custom_dict, legacy_group_map, strict_mode)
                if group_of is not None:
                    group_of[tag] = group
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
                # 同じインデックス同士は元の入力順を維持する（sorted は安定ソート）。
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
        return cls.sort_items(
            dataset.items, fixed_count, group_order, custom_dict, legacy_group_map, fixed_positions,
            source_tags_by_path, tag_dict_index, strict_mode,
        )

    @classmethod
    def sort_items(
        cls,
        items: Sequence[ImageItem],
        fixed_count: int = 1,
        group_order: Optional[List[str]] = None,
        custom_dict: Optional[Dict[str, str]] = None,
        legacy_group_map: Optional[Dict[str, str]] = None,
        fixed_positions: Optional[Dict[str, int]] = None,
        source_tags_by_path: Optional[Dict[str, List[str]]] = None,
        tag_dict_index: Optional[Dict[str, int]] = None,
        strict_mode: bool = False,
    ) -> int:
        """items のタグを一括ソート（タブ3は全画像、タグエディタは選んだ画像）。変更があった画像数を返す。

        カスタム辞書の正規化は一度だけ行い、タグのグループの判定は同じタグを 1 回だけ行う（判定は組み込み辞書の
        後方一致などで重く、1 枚ずつ判定し直すと 1 万枚で 8 秒ほどかかる）。
        """
        normalized_custom_dict = _build_normalized_custom_dict(custom_dict) if custom_dict else None
        group_of: Dict[str, str] = {}
        modified_count = 0
        for item in items:
            if not item.current_tags:
                continue
            source = (source_tags_by_path.get(str(item.image_path), item.current_tags)
                      if source_tags_by_path else item.current_tags)
            new_tags = cls._sort_tags(
                source,
                fixed_count,
                group_order,
                normalized_custom_dict,
                legacy_group_map,
                fixed_positions,
                tag_dict_index,
                strict_mode,
                group_of,
            )
            if new_tags != item.current_tags:
                item.current_tags = new_tags
                item.has_txt = True
                modified_count += 1

        return modified_count


def group_classifier(config_mgr=None) -> Callable[[str], str]:
    """タグ → カテゴリID を返す判定関数。config_mgr が None なら、辞書を使わない組み込みの分け方。"""
    return config_mgr.get_tag_group_classifier() if config_mgr else TagSorter.build_group_classifier()


def sort_options(config_mgr=None, fixed_count: Optional[int] = None,
                 group_order: Optional[List[str]] = None) -> Dict[str, object]:
    """``TagSorter.sort_caption_tags`` / ``sort_dataset`` に渡す並べ替えの設定を、設定（ConfigManager）から組み立てる。

    タブ3（タグソート・保存）とタグエディタ（v0.15）で共有する。fixed_count・group_order を渡さなければ、
    設定に保存された値（先頭固定の数・カテゴリの順）を使う。config_mgr が None なら、辞書を使わない並べ方。
    辞書の読み込みに失敗すると例外が出る（呼び出し側で知らせる）。
    config_manager が tag_sorter を読み込むので、ここでは ConfigManager を import しない。
    """
    if config_mgr is None:
        return {
            "fixed_count": 1 if fixed_count is None else fixed_count,
            "group_order": group_order,
            "custom_dict": None,
            "legacy_group_map": None,
            "fixed_positions": None,
            "tag_dict_index": None,
            "strict_mode": False,
        }
    return {
        "fixed_count": config_mgr.fixed_tag_count if fixed_count is None else fixed_count,
        "group_order": config_mgr.get_tag_dictionary_group_order() if group_order is None else group_order,
        "custom_dict": config_mgr.get_tag_dictionary_custom_dict(),
        "legacy_group_map": config_mgr.get_tag_dictionary_legacy_group_map(),
        "fixed_positions": config_mgr.get_fixed_tag_positions(),
        "tag_dict_index": config_mgr.get_tag_dictionary_index(),
        "strict_mode": config_mgr.sort_strict_mode,
    }
