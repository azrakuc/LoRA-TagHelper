"""Merge two tag dictionaries while keeping explicit category conflicts resolvable."""

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict

from core.tag_dictionary import MANUAL_SUBCATEGORY_ID, normalize_tag, tag_sort_key
from core.i18n import tr


def validate_merge_dictionary(dictionary: Any) -> Dict[str, Any]:
    if not isinstance(dictionary, dict):
        raise ValueError(tr("JSONの最上位はオブジェクトである必要があります"))
    categories = dictionary.get("categories")
    order = dictionary.get("category_order")
    if not isinstance(categories, dict) or not isinstance(order, list):
        raise ValueError(tr("categories オブジェクトと category_order 配列が必要です"))
    for category_id, category in categories.items():
        if not isinstance(category_id, str) or not isinstance(category, dict):
            raise ValueError(tr("categories の各項目はカテゴリIDとオブジェクトである必要があります"))
        if not isinstance(category.get("tags", []), list):
            raise ValueError(tr("カテゴリ {category_id} の tags は配列である必要があります", category_id=category_id))
        subcategories = category.get("subcategories", {})
        if not isinstance(subcategories, dict):
            raise ValueError(tr("カテゴリ {category_id} の subcategories はオブジェクトである必要があります", category_id=category_id))
        for subcategory_id, subcategory in subcategories.items():
            if not isinstance(subcategory_id, str) or not isinstance(subcategory, dict):
                raise ValueError(tr("カテゴリ {category_id} のサブカテゴリ形式が不正です", category_id=category_id))
            if not isinstance(subcategory.get("tags", []), list):
                raise ValueError(tr("サブカテゴリ {subcategory_id} の tags は配列である必要があります", subcategory_id=subcategory_id))
    if not all(isinstance(category_id, str) for category_id in order):
        raise ValueError(tr("category_order はカテゴリIDの配列である必要があります"))
    aliases = dictionary.get("aliases", {})
    if not isinstance(aliases, dict):
        raise ValueError(tr("aliases はオブジェクトである必要があります"))
    return dictionary


def collect_tag_locations(dictionary: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Return one canonical placement per normalized tag, preferring subcategory data."""
    result: Dict[str, Dict[str, Any]] = {}
    categories = dictionary.get("categories", {})
    order = list(dictionary.get("category_order", []))
    order.extend(category_id for category_id in categories if category_id not in order)
    for category_id in order:
        category = categories.get(category_id)
        if not isinstance(category, dict):
            continue
        for subcategory_id, subcategory in category.get("subcategories", {}).items():
            if not isinstance(subcategory, dict):
                continue
            for tag in subcategory.get("tags", []):
                key = normalize_tag(tag) if isinstance(tag, str) else ""
                if key:
                    result.setdefault(key, {
                        "tag": tag, "category": category_id, "subcategory": subcategory_id,
                    })
        for tag in category.get("tags", []):
            key = normalize_tag(tag) if isinstance(tag, str) else ""
            if key:
                result.setdefault(key, {"tag": tag, "category": category_id, "subcategory": None})
    return result


def collect_aliases(dictionary: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    aliases = {}
    for alias, target in dictionary.get("aliases", {}).items():
        if isinstance(alias, str) and isinstance(target, str) and normalize_tag(alias):
            aliases.setdefault(normalize_tag(alias), {"alias": alias, "target": target})
    return aliases


def _is_only_manual_difference(current: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """カテゴリが同じで、どちらか一方が「手動追加」のサブカテゴリにあるだけの違いか。

    「手動追加」は、辞書エディタで移したタグを、まだ振り分けていない置き場所なので、
    これだけの違いは競合にしない（マージでは今の辞書の置き場所を残す）。
    """
    return (
        current["category"] == new["category"]
        and MANUAL_SUBCATEGORY_ID in (current["subcategory"], new["subcategory"])
    )


def find_dictionary_conflicts(existing: Dict[str, Any], incoming: Dict[str, Any]):
    current_tags = collect_tag_locations(existing)
    incoming_tags = collect_tag_locations(incoming)
    conflicts = []
    for key in current_tags.keys() & incoming_tags.keys():
        current = current_tags[key]
        new = incoming_tags[key]
        current_place = (current["category"], current["subcategory"])
        new_place = (new["category"], new["subcategory"])
        if current_place != new_place and not _is_only_manual_difference(current, new):
            conflicts.append({
                "kind": "tag", "key": key,
                "name": current["tag"], "current": current, "incoming": new,
            })

    current_aliases = collect_aliases(existing)
    incoming_aliases = collect_aliases(incoming)
    for key in current_aliases.keys() & incoming_aliases.keys():
        current = current_aliases[key]
        new = incoming_aliases[key]
        if normalize_tag(current["target"]) != normalize_tag(new["target"]):
            conflicts.append({
                "kind": "alias", "key": key,
                "name": current["alias"], "current": current, "incoming": new,
            })
    conflicts.sort(key=lambda item: (item["kind"], tag_sort_key(item["name"]), item["key"]))
    return conflicts


def merge_tag_dictionaries(
    existing: Dict[str, Any], incoming: Dict[str, Any], choices=None,
) -> Dict[str, Any]:
    """Merge incoming data into existing; choices map (kind, normalized_key) to source."""
    validate_merge_dictionary(existing)
    validate_merge_dictionary(incoming)
    choices = choices or {}
    merged = deepcopy(existing)
    current_tags = collect_tag_locations(existing)
    incoming_tags = collect_tag_locations(incoming)

    categories = merged["categories"]
    for category_id, incoming_category in incoming["categories"].items():
        if category_id not in categories:
            categories[category_id] = _empty_category_structure(incoming_category)
            continue
        current_category = categories[category_id]
        for field, value in incoming_category.items():
            if field not in {"tags", "subcategories"} and field not in current_category:
                current_category[field] = deepcopy(value)
        incoming_subcategories = incoming_category.get("subcategories", {})
        if incoming_subcategories:
            current_subcategories = current_category.setdefault("subcategories", {})
            for subcategory_id, incoming_subcategory in incoming_subcategories.items():
                if subcategory_id not in current_subcategories:
                    current_subcategories[subcategory_id] = _empty_subcategory_structure(incoming_subcategory)
                    continue
                current_subcategory = current_subcategories[subcategory_id]
                for field, value in incoming_subcategory.items():
                    if field != "tags" and field not in current_subcategory:
                        current_subcategory[field] = deepcopy(value)

    for category in categories.values():
        category.setdefault("tags", [])
        for subcategory in category.get("subcategories", {}).values():
            subcategory.setdefault("tags", [])

    # 移動するタグは、削除対象を先にすべて集めてから辞書を1回だけ走査して取り除く。
    # タグごとに全走査すると、処理時間が「総タグ数 × 移動タグ数」に比例してしまう。
    removals = set()
    additions = []
    for key, new_location in incoming_tags.items():
        if key in current_tags:
            source = choices.get(("tag", key), "existing")
            if source != "incoming":
                continue
            removals.add(key)
        additions.append(new_location)
    if removals:
        _remove_tags(merged, removals)

    # 追加時の重複チェック用に、リストごとの正規化済みタグ索引を作る。
    category_index: Dict[str, set] = {}
    subcategory_index: Dict[Any, set] = {}
    for category_id, category in categories.items():
        category_index[category_id] = {
            normalize_tag(tag) for tag in category.get("tags", []) if isinstance(tag, str)
        }
        for subcategory_id, subcategory in category.get("subcategories", {}).items():
            subcategory_index[(category_id, subcategory_id)] = {
                normalize_tag(tag) for tag in subcategory.get("tags", []) if isinstance(tag, str)
            }
    for new_location in additions:
        _add_tag_indexed(merged, new_location, category_index, subcategory_index)

    current_aliases = collect_aliases(existing)
    incoming_aliases = collect_aliases(incoming)
    aliases = merged.setdefault("aliases", {})
    # 削除対象の別名を正規化キーで引けるようにする（競合のたびに全別名を走査しない）。
    alias_keys: Dict[str, list] = {}
    for raw_alias in aliases:
        alias_keys.setdefault(normalize_tag(raw_alias), []).append(raw_alias)
    for key, new_alias in incoming_aliases.items():
        current_alias = current_aliases.get(key)
        if current_alias:
            if normalize_tag(current_alias["target"]) == normalize_tag(new_alias["target"]):
                continue
            if choices.get(("alias", key), "incoming") != "incoming":
                continue
            for raw_alias in alias_keys.pop(key, []):
                aliases.pop(raw_alias, None)
        aliases[new_alias["alias"]] = new_alias["target"]
        alias_keys.setdefault(key, []).append(new_alias["alias"])

    merged["category_order"] = _merge_category_order(existing, incoming, categories)
    merged["rules"] = _merge_missing(incoming.get("rules", {}), existing.get("rules", {}))
    # タグの訳（core.tag_translation）は両方を合わせる。同じタグは既存の訳を優先する。
    # 自動翻訳の訳（machine_translations）も同じように合わせ、手で書いた訳があるタグからは外す
    for name in ("translations", "machine_translations"):
        incoming_translations = incoming.get(name)
        if isinstance(incoming_translations, dict):
            existing_translations = merged.get(name)
            table = dict(existing_translations) if isinstance(existing_translations, dict) else {}
            for tag, text in incoming_translations.items():
                table.setdefault(tag, text)
            merged[name] = table
    if isinstance(merged.get("machine_translations"), dict) and isinstance(merged.get("translations"), dict):
        manual = merged["translations"]
        merged["machine_translations"] = {
            tag: text for tag, text in merged["machine_translations"].items() if tag not in manual
        }
    for key, value in incoming.items():
        if key not in {"categories", "category_order", "aliases", "rules", "updated_at", "version", "translations",
                       "machine_translations"}:
            merged.setdefault(key, deepcopy(value))
    versions = [value for value in (existing.get("version"), incoming.get("version")) if isinstance(value, int)]
    if versions:
        merged["version"] = max(versions)
    merged["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return merged


def _empty_category_structure(category):
    copied = deepcopy(category)
    copied["tags"] = []
    if isinstance(copied.get("subcategories"), dict):
        for subcategory in copied["subcategories"].values():
            if isinstance(subcategory, dict):
                subcategory["tags"] = []
    return copied


def _empty_subcategory_structure(subcategory):
    copied = deepcopy(subcategory)
    copied["tags"] = []
    return copied


def _remove_tag(dictionary, key):
    _remove_tags(dictionary, {key})


def _remove_tags(dictionary, keys):
    """Remove every tag whose normalized form is in ``keys``, in a single pass."""
    for category in dictionary["categories"].values():
        category["tags"] = [tag for tag in category.get("tags", [])
                             if not isinstance(tag, str) or normalize_tag(tag) not in keys]
        for subcategory in category.get("subcategories", {}).values():
            subcategory["tags"] = [tag for tag in subcategory.get("tags", [])
                                    if not isinstance(tag, str) or normalize_tag(tag) not in keys]


def _add_tag(dictionary, location):
    category = dictionary["categories"][location["category"]]
    tag = location["tag"]
    key = normalize_tag(tag)
    if not any(isinstance(existing, str) and normalize_tag(existing) == key
               for existing in category.get("tags", [])):
        category.setdefault("tags", []).append(tag)
    subcategory_id = location.get("subcategory")
    if subcategory_id is not None:
        subcategory = category["subcategories"][subcategory_id]
        if not any(isinstance(existing, str) and normalize_tag(existing) == key
                   for existing in subcategory.get("tags", [])):
            subcategory.setdefault("tags", []).append(tag)


def _add_tag_indexed(dictionary, location, category_index, subcategory_index):
    """_add_tag と同じ追加を、リストごとの正規化済み索引で重複判定して行う。"""
    category_id = location["category"]
    category = dictionary["categories"][category_id]
    tag = location["tag"]
    key = normalize_tag(tag)
    known = category_index.setdefault(category_id, set())
    if key not in known:
        category.setdefault("tags", []).append(tag)
        known.add(key)
    subcategory_id = location.get("subcategory")
    if subcategory_id is not None:
        subcategory = category["subcategories"][subcategory_id]
        known_sub = subcategory_index.setdefault((category_id, subcategory_id), set())
        if key not in known_sub:
            subcategory.setdefault("tags", []).append(tag)
            known_sub.add(key)


def _merge_category_order(existing, incoming, categories):
    result = []
    for category_id in list(existing.get("category_order", [])) + list(incoming.get("category_order", [])):
        if category_id in categories and category_id not in result:
            result.append(category_id)
    result.extend(category_id for category_id in categories if category_id not in result)
    if "other" in result and result[-1] != "other":
        result.remove("other")
        result.append("other")
    return result


def _merge_missing(primary, fallback):
    """Deep merge where fallback (the user's current data) takes precedence."""
    if not isinstance(primary, dict) or not isinstance(fallback, dict):
        return deepcopy(fallback if fallback is not None else primary)
    result = deepcopy(primary)
    for key, value in fallback.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_missing(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result
