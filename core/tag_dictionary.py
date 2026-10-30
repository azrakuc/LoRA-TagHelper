# -*- coding: utf-8 -*-
"""Minimal JSON-based tag dictionary loader for the LoRA-TagHelper sorter.

This module provides a bridge between the new category-oriented dictionary file
and the legacy TagSorter API, which expects a custom dict and group order.
"""

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

DEFAULT_CATEGORY_TEMPLATE = [
    "body_count",
    "hair",
    "face",
    "eyes",
    "body_parts",
    "headwear",
    "tops",
    "bottoms",
    "onepiece",
    "legwear",
    "footwear",
    "accessories",
    "pose",
    "other",
]


def normalize_tag(value: str) -> str:
    """Normalize a tag so underscore/whitespace variants match reliably."""
    if value is None:
        return ""
    text = str(value).strip().lower().replace("_", " ")
    while "  " in text:
        text = text.replace("  ", " ")
    return text


def load_tag_dictionary(path: str | Path) -> Dict[str, Any]:
    dictionary_path = Path(path)
    with dictionary_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_empty_dictionary_template() -> Dict[str, Any]:
    categories: Dict[str, Dict[str, Any]] = {}
    for category_id in DEFAULT_CATEGORY_TEMPLATE:
        label = category_id.replace("_", " ")
        categories[category_id] = {
            "label": label,
            "tags": [],
        }
    categories["other"] = {
        "label": "その他",
        "tags": [],
        "position": "keep",
    }

    return {
        "version": 1,
        "updated_at": "2026-10-28T00:00:00Z",
        "category_order": list(DEFAULT_CATEGORY_TEMPLATE),
        "categories": categories,
        "aliases": {},
        "rules": {
            "normalize": ["lowercase", "underscore_to_space", "trim", "collapse_spaces"],
            "match_mode": "exact",
            "duplicate_policy": "warn_and_keep_first",
            "other_position": "keep",
        },
    }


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
        "face_hair": ("hair", "face", "eyes", "body_parts"),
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


__all__ = [
    "normalize_tag",
    "load_tag_dictionary",
    "build_empty_dictionary_template",
    "build_group_order",
    "build_legacy_group_map",
    "build_custom_tag_dict",
]
