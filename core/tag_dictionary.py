# -*- coding: utf-8 -*-
"""Minimal JSON-based tag dictionary loader for the LoRA-TagHelper sorter.

This module provides a bridge between the new category-oriented dictionary file
and the legacy TagSorter API, which expects a custom dict and group order.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .default_tag_dict import DEFAULT_TAG_GROUPS
from core.i18n import N_, tr

# 辞書エディタでタグを別のカテゴリへ移したときに入れるサブカテゴリ（表示名「手動追加」）。
# カテゴリではなく、移した先のカテゴリの中の、まだ振り分けていないタグの置き場所。
MANUAL_SUBCATEGORY_ID = "manual"

# 新しい辞書のひな形: (カテゴリID, ラベル, [(サブカテゴリID, ラベル), ...])。
# 構造は、すでにある分類済みの辞書（output/tag_dictionary_refined.json）の 8 カテゴリに合わせた。
# 並べ替えに使うのはカテゴリ直下の tags で、サブカテゴリは辞書の編集とマージで使う。
# ラベルは N_() で印を付け、辞書を作るときの表示言語で書き込む（作ったあとは、表示言語を変えても変わらない）。
DEFAULT_CATEGORY_TEMPLATE = [
    ("subject", N_("人数・被写体"), [
        ("subject", N_("人数・被写体")),
    ]),
    ("appearance", N_("外見(髪・目・顔・体)"), [
        ("hair", N_("髪")),
        ("eyes", N_("目")),
        ("face", N_("顔パーツ")),
        ("body_parts", N_("体のパーツ")),
    ]),
    ("attire", N_("衣装"), [
        ("outfit", N_("服(ワンピ・制服)")),
        ("headwear", N_("頭部装飾")),
        ("neckwear", N_("首まわり")),
        ("tops", N_("トップス")),
        ("bottoms", N_("ボトムス")),
        ("legwear", N_("レッグウェア")),
        ("footwear", N_("履物")),
        ("handwear", N_("手の装飾")),
        ("attire", N_("装飾品・その他衣装")),
    ]),
    ("expression", N_("表情"), [
        ("expression", N_("表情")),
    ]),
    ("action", N_("ポーズ・持ち物"), [
        ("pose", N_("ポーズ・視線")),
        ("object", N_("持ち物・小物")),
    ]),
    ("sexual_attire", N_("NSFW"), []),
    ("scene", N_("構図・背景"), [
        ("composition", N_("構図")),
        ("background", N_("背景")),
    ]),
    ("other", N_("その他"), []),
]

# ひな形のカテゴリIDを、並べ替えの順に並べたもの
DEFAULT_CATEGORY_IDS = [category_id for category_id, _label, _subcategories in DEFAULT_CATEGORY_TEMPLATE]


_ESCAPED_PAREN = re.compile(r"\\([()])")

# 正規化の結果を覚える件数。1 万枚・数千種類のタグでも収まる大きさ（1 件は短い文字列 2 つ）
_NORMALIZE_CACHE_SIZE = 65536


def normalize_tag(value: str) -> str:
    """タグを照合用の形（スペース形式）にする。リポジトリ内で唯一の正規化の実装（Issue #7）。

    1. 括弧のエスケープを外す（``\\(`` → ``(``。画像生成で強調の記号と区別するための書き方）
    2. 小文字にする
    3. アンダースコアを空白にする
    4. 空白（半角・全角スペース、タブ、改行など）を1つの半角スペースにまとめ、前後を取り除く

    例: ``Long_Hair`` / ``long　hair``（全角スペース）/ ``long\\thair`` → ``long hair``、
    ``Foo \\(Bar\\)`` → ``foo (bar)``。

    アプリ本体（分類・追加時の重複判定・表記ゆれの検出など）はこの形で比べる。
    AIタグ補完と Danbooru 辞書は、同じ結果を Danbooru 形式にした to_booru_tag を使う。
    辞書生成ツール（tools/）もこの関数を使う。
    """
    if value is None:
        return ""
    return _normalize_text(str(value))


@lru_cache(maxsize=_NORMALIZE_CACHE_SIZE)
def _normalize_text(text: str) -> str:
    """normalize_tag の本体。同じ表記は何度も正規化するので、結果を覚えておく（v0.14.2）。"""
    return " ".join(_ESCAPED_PAREN.sub(r"\1", text).lower().replace("_", " ").split())


def to_booru_tag(value: str) -> str:
    """normalize_tag の結果を Danbooru 形式（空白をアンダースコア）にする。例: ``Long Hair`` → ``long_hair``。"""
    return normalize_tag(value).replace(" ", "_")


def tag_sort_key(tag: str) -> Tuple[str, bool, str]:
    """大文字小文字を区別しない並び順のキー（同順位も含めて常に同じ順になる）。

    "Long Hair" と "long hair" のように casefold で同じになる表記は、
    すべて小文字の表記（Danbooru 形式）を先にし、残りは文字列そのもので並べる。
    set を経由した並べ替えでも実行ごとに順序が変わらない。
    """
    return (tag.casefold(), tag != tag.lower(), tag)


def load_tag_dictionary(path: str | Path) -> Dict[str, Any]:
    dictionary_path = Path(path)
    with dictionary_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_empty_dictionary_template() -> Dict[str, Any]:
    """タグが空で、8 カテゴリ（とそのサブカテゴリ）の枠だけがある辞書を作る。ラベルは今の表示言語で書く。"""
    categories: Dict[str, Dict[str, Any]] = {}
    for category_id, label, subcategories in DEFAULT_CATEGORY_TEMPLATE:
        category: Dict[str, Any] = {"label": tr(label), "tags": []}
        if subcategories:
            category["subcategories"] = {
                subcategory_id: {"label": tr(subcategory_label), "tags": []}
                for subcategory_id, subcategory_label in subcategories
            }
        if category_id == "other":
            category["position"] = "keep"  # その他は、いつも末尾
        categories[category_id] = category

    return {
        "version": 1,
        "updated_at": "2026-10-28T00:00:00Z",
        "category_order": list(DEFAULT_CATEGORY_IDS),
        "categories": categories,
        "aliases": {},
        "rules": {
            "normalize": ["lowercase", "underscore_to_space", "trim", "collapse_spaces"],
            "match_mode": "exact",
            "duplicate_policy": "warn_and_keep_first",
            "other_position": "keep",
        },
    }


def build_category_labels(dictionary: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """カテゴリID→表示名を返す。

    組み込みグループ名（DEFAULT_TAG_GROUPS）を土台に、JSON辞書の categories にある
    カテゴリはそのラベル（label がなければカテゴリID）で上書きする。
    """
    labels = {group_id: tr(label) for group_id, label, _ in DEFAULT_TAG_GROUPS}
    categories = dictionary.get("categories") if isinstance(dictionary, dict) else None
    for category_id, data in (categories.items() if isinstance(categories, dict) else ()):
        if isinstance(data, dict):
            labels[category_id] = str(data.get("label", category_id))
    return labels


def build_group_order(dictionary: Dict[str, Any]) -> List[str]:
    category_order = dictionary.get("category_order", [])
    if not category_order:
        return ["other"]
    return list(category_order)


def build_legacy_group_map(dictionary: Dict[str, Any]) -> Dict[str, str]:
    """Map legacy sorter groups to equivalent IDs present in a JSON dictionary."""
    categories = dictionary.get("categories", {})
    available = set(categories) | set(dictionary.get("category_order", []))
    configured = dictionary.get("rules", {}).get("legacy_group_map", {})
    result: Dict[str, str] = {}

    for legacy_group, target in configured.items():
        if isinstance(legacy_group, str) and isinstance(target, str) and target in available:
            result[legacy_group] = target

    candidates = {
        "face_hair": ("hair", "face", "eyes", "body_parts", "appearance"),
        "clothing": ("attire", "outfit", "clothing"),
        "pose_action": ("pose", "action", "pose_action"),
        "expression": ("expression", "face"),
        "background_scene": ("background", "scene", "background_scene", "other"),
        "other": ("other",),
    }
    for legacy_group, targets in candidates.items():
        if legacy_group in result:
            continue
        target = next((candidate for candidate in targets if candidate in available), None)
        if target:
            result[legacy_group] = target
    return result


def move_tags_to_categories(dictionary: Dict[str, Any], moves) -> None:
    """(タグ, カテゴリID) の組のとおりに、辞書のタグをまとめて移す。結果は 1 件ずつ順に移した場合と同じ。

    1件ごとに辞書全体を作り直すと、処理時間が「総タグ数 × 移動数」に比例し、
    数千タグの辞書で数十秒かかっていた（#14 のマージと同じ問題）。
    削除は1回の走査でまとめ、移動先の並べ直しはカテゴリごとに1回だけ行う。
    """
    if not moves:
        return
    keys = {normalize_tag(tag) for tag, _target in moves}
    categories = dictionary.get("categories", {})
    for category_data in categories.values():
        if not isinstance(category_data, dict):
            continue
        category_data["tags"] = [
            existing for existing in category_data.get("tags", [])
            if normalize_tag(existing) not in keys
        ]
        for subcategory in category_data.get("subcategories", {}).values():
            if isinstance(subcategory, dict):
                subcategory["tags"] = [
                    existing for existing in subcategory.get("tags", [])
                    if normalize_tag(existing) not in keys
                ]

    regrouped = []
    for tag, target_category in moves:
        target = categories[target_category]
        subcategories = target.get("subcategories")
        if isinstance(subcategories, dict):
            manual = subcategories.setdefault(MANUAL_SUBCATEGORY_ID, {"label": "手動追加", "tags": []})
            manual.setdefault("tags", []).append(tag)
            if target_category not in regrouped:
                regrouped.append(target_category)
        else:
            target.setdefault("tags", []).append(tag)

    # サブカテゴリを持つ移動先は、サブカテゴリのタグを順に並べ、
    # どのサブカテゴリにも属さないタグを後ろに残す。
    for target_category in regrouped:
        target = categories[target_category]
        flattened = []
        for subcategory in target["subcategories"].values():
            if isinstance(subcategory, dict):
                flattened.extend(subcategory.get("tags", []))
        flattened_keys = {normalize_tag(t) for t in flattened}
        unattached = [entry for entry in target.get("tags", [])
                      if normalize_tag(entry) not in flattened_keys]
        target["tags"] = flattened + unattached

    aliases = dictionary.get("aliases", {})
    for alias in list(aliases):
        if normalize_tag(alias) in keys:
            del aliases[alias]


def build_custom_tag_dict(dictionary: Dict[str, Any]) -> Dict[str, str]:
    result: Dict[str, str] = {}

    aliases = dictionary.get("aliases", {})
    categories = dictionary.get("categories", {})

    # First register canonical category tags.
    for category_id, category_data in categories.items():
        if not isinstance(category_data, dict):
            continue
        for tag in category_data.get("tags", []):
            if not isinstance(tag, str):
                continue
            normalized = normalize_tag(tag)
            if normalized:
                result[normalized] = category_id

    # Then map alias keys to the target category of the canonical tag.
    for alias_key, alias_value in aliases.items():
        if not isinstance(alias_key, str) or not isinstance(alias_value, str):
            continue
        normalized_key = normalize_tag(alias_key)
        normalized_value = normalize_tag(alias_value)
        if not normalized_key or not normalized_value:
            continue

        target_group = result.get(normalized_value)
        if target_group is None:
            target_group = "other"

        raw_key = alias_key.strip().lower()
        result[normalized_key] = target_group
        if raw_key and raw_key != normalized_key:
            result[raw_key] = target_group

    # ensure 'other' exists in the custom map for explicit handling if needed
    if "other" not in result.values():
        for tag in dictionary.get("categories", {}).get("other", {}).get("tags", []):
            if isinstance(tag, str):
                result[normalize_tag(tag)] = "other"

    return result




def build_tag_dict_index(dictionary):
    # type: (dict) -> dict
    """categories.<id>.tags \u914d\u5217\u5185\u306e\u30bc\u30ed\u59cb\u307e\u308a\u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u3092\u8fd4\u3059\u3002

    \u30a2\u30d7\u30ea\u7528\u8f9e\u66f8\u306e tags \u914d\u5217\u306f\u30b5\u30d6\u30ab\u30c6\u30b4\u30ea\u9806\u306b\u9023\u7d50\u3055\u308c\u305f\u5e73\u5766\u306a\u914d\u5217\u3067\u3042\u308b\u305f\u3081\u3001
    \u3053\u306e\u914d\u5217\u5185\u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u3092\u30d0\u30b1\u30c3\u30c8\u5185\u30bd\u30fc\u30c8\u30ad\u30fc\u3068\u3057\u3066\u4f7f\u3046\u3053\u3068\u3067\u3001
    \u30b5\u30d6\u30ab\u30c6\u30b4\u30ea\u9806\u306e\u6574\u5217\u304c\u81ea\u7136\u306b\u5b9f\u73fe\u3055\u308c\u308b\uff08SPEC_v0_4.md SS4.4.1, SS6.4\uff09\u3002

    \u623b\u308a\u5024: { \u6b63\u898f\u5316\u6e08\u307f\u30bf\u30b0 -> tags \u914d\u5217\u5185\u30a4\u30f3\u30c7\u30c3\u30af\u30b9 (0\u59cb\u307e\u308a) }
    \u8f9e\u66f8\u306b\u767b\u9332\u3055\u308c\u3066\u3044\u306a\u3044\u30bf\u30b0\u306f\u542b\u307e\u306a\u3044\u3002
    aliases \u306e\u5225\u540d\u306f\u6b63\u898f\u30bf\u30b0\u306e\u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u3068\u540c\u3058\u5024\u3067\u30de\u30c3\u30d4\u30f3\u30b0\u3059\u308b\u3002
    subcategories \u30ad\u30fc\u306e\u6709\u7121\u306b\u304b\u304b\u308f\u3089\u305a\u52d5\u4f5c\u3059\u308b\uff08tags \u914d\u5217\u306e\u307f\u53c2\u7167\uff09\u3002
    """
    result = {}
    categories = dictionary.get("categories", {})
    category_order = dictionary.get("category_order", list(categories.keys()))

    # \u5927\u5206\u985e\u3092 category_order \u306e\u9806\u306b\u8d70\u67fb\u3057\u3001\u5404\u30bf\u30b0\u306b\u5927\u5206\u985e\u5185\u306e\u30bc\u30ed\u59cb\u307e\u308a\u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u3092\u4ed8\u4e0e\u3059\u308b\u3002
    # \u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u306f\u30ab\u30c6\u30b4\u30ea\u3092\u307e\u305f\u304c\u305a\u72ec\u7acb\u3057\u3066\u3044\u308b\u305f\u3081\u3001\u30d0\u30b1\u30c3\u30c8\u5185\u3067\u306e\u6bd4\u8f03\u306b\u306e\u307f\u4f7f\u308f\u308c\u308b\u3002
    for category_id in category_order:
        category_data = categories.get(category_id)
        if not isinstance(category_data, dict):
            continue
        for idx, tag in enumerate(category_data.get("tags", [])):
            if not isinstance(tag, str):
                continue
            normalized = normalize_tag(tag)
            if normalized and normalized not in result:
                result[normalized] = idx

    # aliases \u306e\u5225\u540d\u3082\u6b63\u898f\u30bf\u30b0\u306e\u30a4\u30f3\u30c7\u30c3\u30af\u30b9\u3068\u540c\u3058\u5024\u306b\u30de\u30c3\u30d4\u30f3\u30b0\u3059\u308b\u3002
    aliases = dictionary.get("aliases", {})
    for alias_key, alias_value in aliases.items():
        if not isinstance(alias_key, str) or not isinstance(alias_value, str):
            continue
        normalized_key = normalize_tag(alias_key)
        normalized_value = normalize_tag(alias_value)
        if not normalized_key or not normalized_value:
            continue
        if normalized_key in result:
            continue
        target_index = result.get(normalized_value)
        if target_index is not None:
            result[normalized_key] = target_index

    return result

__all__ = [
    "DEFAULT_CATEGORY_IDS",
    "DEFAULT_CATEGORY_TEMPLATE",
    "MANUAL_SUBCATEGORY_ID",
    "normalize_tag",
    "tag_sort_key",
    "load_tag_dictionary",
    "build_empty_dictionary_template",
    "build_category_labels",
    "build_group_order",
    "build_legacy_group_map",
    "build_custom_tag_dict",
    "move_tags_to_categories",
    "build_tag_dict_index",
]
