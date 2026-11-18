"""Characterization tests for core.dictionary_merger."""

import copy
import unittest

from tests import helpers  # noqa: F401
from core.dictionary_merger import (
    collect_aliases,
    collect_tag_locations,
    find_dictionary_conflicts,
    merge_tag_dictionaries,
    validate_merge_dictionary,
)


def existing_dictionary():
    return {
        "version": 1,
        "category_order": ["hair", "other"],
        "categories": {
            "hair": {"tags": ["long hair"]},
            "other": {"label": "その他", "tags": []},
        },
        "aliases": {"lh": "long hair"},
        "rules": {"a": 1, "nested": {"x": 1}},
    }


def incoming_dictionary():
    return {
        "version": 2,
        "category_order": ["attire", "hair", "other"],
        "categories": {
            "attire": {"label": "衣装", "tags": ["skirt", "long_hair"]},
            "hair": {"label": "HAIR", "tags": ["twintails"]},
            "other": {"tags": []},
        },
        "aliases": {"LH": "twintails", "sk": "skirt"},
        "rules": {"a": 2, "b": 3, "nested": {"y": 2}},
        "meta": {"source": "incoming"},
    }


class ValidateMergeDictionaryTest(unittest.TestCase):
    def test_valid_dictionary_is_returned(self):
        dictionary = existing_dictionary()
        self.assertIs(validate_merge_dictionary(dictionary), dictionary)

    def test_invalid_shapes_raise(self):
        invalid = [
            [],
            {"categories": {}},
            {"category_order": []},
            {"categories": {"a": "x"}, "category_order": []},
            {"categories": {"a": {"tags": "x"}}, "category_order": []},
            {"categories": {"a": {"subcategories": []}}, "category_order": []},
            {"categories": {"a": {"subcategories": {"s": "x"}}}, "category_order": []},
            {"categories": {"a": {"subcategories": {"s": {"tags": "x"}}}}, "category_order": []},
            {"categories": {}, "category_order": [1]},
            {"categories": {}, "category_order": [], "aliases": []},
        ]
        for dictionary in invalid:
            with self.subTest(dictionary=dictionary):
                with self.assertRaises(ValueError):
                    validate_merge_dictionary(dictionary)


class CollectTest(unittest.TestCase):
    def test_subcategory_location_is_preferred(self):
        dictionary = {
            "category_order": ["hair"],
            "categories": {"hair": {
                "tags": ["blonde hair", "Long_Hair"],
                "subcategories": {"color": {"tags": ["blonde hair"]}},
            }},
        }
        self.assertEqual(collect_tag_locations(dictionary), {
            "blonde hair": {"tag": "blonde hair", "category": "hair", "subcategory": "color"},
            "long hair": {"tag": "Long_Hair", "category": "hair", "subcategory": None},
        })

    def test_category_order_decides_first_owner(self):
        dictionary = {
            "category_order": ["b"],
            "categories": {"a": {"tags": ["dup"]}, "b": {"tags": ["dup"]}},
        }
        self.assertEqual(collect_tag_locations(dictionary)["dup"]["category"], "b")

    def test_collect_aliases_normalizes_keys_and_keeps_first(self):
        aliases = collect_aliases({"aliases": {"L_H": "a", "l h": "b", "": "c", "x": 1}})
        self.assertEqual(aliases, {"l h": {"alias": "L_H", "target": "a"}})


class FindConflictsTest(unittest.TestCase):
    def test_reports_tag_and_alias_conflicts_sorted(self):
        conflicts = find_dictionary_conflicts(existing_dictionary(), incoming_dictionary())
        self.assertEqual([(c["kind"], c["key"]) for c in conflicts],
                         [("alias", "lh"), ("tag", "long hair")])
        tag_conflict = conflicts[1]
        self.assertEqual(tag_conflict["current"]["category"], "hair")
        self.assertEqual(tag_conflict["incoming"]["category"], "attire")

    def test_same_location_is_not_a_conflict(self):
        self.assertEqual(find_dictionary_conflicts(existing_dictionary(), existing_dictionary()), [])


def manual_dictionaries():
    """「手動追加」（manual）のサブカテゴリだけが違う辞書と、カテゴリも違う辞書。"""
    def make(face_smile_place, red_place, gem_place):
        places = {"face": {"expression": [], "manual": []}, "attire": {"clothes": [], "manual": []},
                  "scene": {"background": [], "manual": []}}
        for tag, (category, subcategory) in (("smile", face_smile_place), ("red dress", red_place),
                                            ("green gemstone", gem_place)):
            places[category][subcategory].append(tag)
        return {
            "category_order": ["face", "attire", "scene"],
            "categories": {
                category: {"tags": [], "subcategories": {
                    sub: {"label": "手動追加" if sub == "manual" else sub, "tags": tags}
                    for sub, tags in subs.items()
                }}
                for category, subs in places.items()
            },
        }
    existing = make(("face", "expression"), ("attire", "manual"), ("attire", "clothes"))
    incoming = make(("face", "manual"), ("attire", "clothes"), ("scene", "manual"))
    return existing, incoming


class ManualSubcategoryConflictTest(unittest.TestCase):
    def test_only_manual_difference_in_the_same_category_is_not_a_conflict(self):
        existing, incoming = manual_dictionaries()
        conflicts = find_dictionary_conflicts(existing, incoming)
        # smile（今: 表情、取り込み: 手動追加）と red dress（今: 手動追加、取り込み: 服）は競合にしない。
        # カテゴリが違う green gemstone だけが残る
        self.assertEqual([c["key"] for c in conflicts], ["green gemstone"])

    def test_merge_keeps_the_current_subcategory(self):
        existing, incoming = manual_dictionaries()
        merged = merge_tag_dictionaries(existing, incoming)
        locations = collect_tag_locations(merged)
        self.assertEqual((locations["smile"]["category"], locations["smile"]["subcategory"]),
                         ("face", "expression"))
        self.assertEqual((locations["red dress"]["category"], locations["red dress"]["subcategory"]),
                         ("attire", "manual"))
        # 何も選ばなければ、競合も今の辞書の置き場所のまま
        self.assertEqual(locations["green gemstone"]["category"], "attire")

    def test_other_subcategory_differences_are_still_conflicts(self):
        existing, incoming = manual_dictionaries()
        incoming["categories"]["face"]["subcategories"]["manual"]["tags"].remove("smile")
        incoming["categories"]["face"]["subcategories"]["eyes"] = {"tags": ["smile"]}
        keys = [c["key"] for c in find_dictionary_conflicts(existing, incoming)]
        self.assertIn("smile", keys)


class MergeTagDictionariesTest(unittest.TestCase):
    def test_default_choices(self):
        existing = existing_dictionary()
        incoming = incoming_dictionary()
        existing_before = copy.deepcopy(existing)
        incoming_before = copy.deepcopy(incoming)

        merged = merge_tag_dictionaries(existing, incoming)

        # Inputs are not mutated.
        self.assertEqual(existing, existing_before)
        self.assertEqual(incoming, incoming_before)
        # Tag conflict: existing placement wins by default.
        self.assertEqual(merged["categories"]["hair"]["tags"], ["long hair", "twintails"])
        self.assertEqual(merged["categories"]["attire"], {"label": "衣装", "tags": ["skirt"]})
        # Missing fields of existing categories are filled from incoming.
        self.assertEqual(merged["categories"]["hair"]["label"], "HAIR")
        self.assertEqual(merged["categories"]["other"]["label"], "その他")
        # Alias conflict: incoming wins by default.
        self.assertEqual(merged["aliases"], {"LH": "twintails", "sk": "skirt"})
        # "other" is moved to the end.
        self.assertEqual(merged["category_order"], ["hair", "attire", "other"])
        # Existing rules have priority, missing keys come from incoming.
        self.assertEqual(merged["rules"], {"a": 1, "b": 3, "nested": {"y": 2, "x": 1}})
        self.assertEqual(merged["meta"], {"source": "incoming"})
        self.assertEqual(merged["version"], 2)
        self.assertRegex(merged["updated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_explicit_choices(self):
        merged = merge_tag_dictionaries(
            existing_dictionary(), incoming_dictionary(),
            {("tag", "long hair"): "incoming", ("alias", "lh"): "existing"},
        )
        self.assertEqual(merged["categories"]["hair"]["tags"], ["twintails"])
        self.assertEqual(merged["categories"]["attire"]["tags"], ["skirt", "long_hair"])
        self.assertEqual(merged["aliases"], {"lh": "long hair", "sk": "skirt"})

    def test_subcategory_tags_are_merged(self):
        existing = {
            "category_order": ["hair"],
            "categories": {"hair": {"tags": [], "subcategories": {"color": {"tags": []}}}},
        }
        incoming = {
            "category_order": ["hair"],
            "categories": {"hair": {"tags": [], "subcategories": {
                "color": {"label": "色", "tags": ["red hair"]},
                "style": {"tags": ["bob cut"]},
            }}},
        }
        merged = merge_tag_dictionaries(existing, incoming)
        hair = merged["categories"]["hair"]
        self.assertEqual(hair["tags"], ["red hair", "bob cut"])
        self.assertEqual(hair["subcategories"]["color"], {"tags": ["red hair"], "label": "色"})
        self.assertEqual(hair["subcategories"]["style"], {"tags": ["bob cut"]})

    def test_version_is_kept_when_incoming_has_none(self):
        incoming = incoming_dictionary()
        del incoming["version"]
        self.assertEqual(merge_tag_dictionaries(existing_dictionary(), incoming)["version"], 1)

    def test_invalid_input_raises(self):
        with self.assertRaises(ValueError):
            merge_tag_dictionaries(existing_dictionary(), {"categories": {}})


def _large_dictionary(category_count, tags_per_category, prefix):
    categories = {}
    order = []
    for ci in range(category_count):
        category_id = f"cat{ci}"
        order.append(category_id)
        categories[category_id] = {
            "tags": [f"{prefix}_{ci}_{i}" for i in range(tags_per_category)],
            "subcategories": {"sub": {"tags": [f"{prefix}_{ci}_{i}" for i in range(0, tags_per_category, 2)]}},
        }
    return {"version": 1, "category_order": order, "categories": categories, "aliases": {}, "rules": {}}


class LargeDictionaryMergeTest(unittest.TestCase):
    def test_many_moves_at_once_stay_fast_and_correct(self):
        # 回帰テスト: 移動タグのたびに辞書全体を走査すると、この規模でも数十秒かかる。
        # 削除を一括化した実装では余裕で終わることと、結果が正しいことを確認する。
        import time

        category_count, tags_per_category, move_per_category = 15, 400, 130
        existing = _large_dictionary(category_count, tags_per_category, "tag")
        incoming = _large_dictionary(category_count, tags_per_category, "tag")
        for ci in range(category_count):
            category = incoming["categories"][f"cat{ci}"]
            moved = category["tags"][:move_per_category]
            category["tags"] = category["tags"][move_per_category:]
            incoming["categories"][f"cat{(ci + 1) % category_count}"]["tags"].extend(moved)

        choices = {
            ("tag", conflict["key"]): "incoming"
            for conflict in find_dictionary_conflicts(existing, incoming)
            if conflict["kind"] == "tag"
        }
        started = time.perf_counter()
        merged = merge_tag_dictionaries(existing, incoming, choices)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 10.0, f"マージが遅すぎます: {elapsed:.2f}秒")

        locations = collect_tag_locations(merged)
        # 奇数インデックスのタグはサブカテゴリに現れないため、移動がそのまま反映される
        self.assertEqual(locations["tag 0 1"]["category"], "cat1")
        self.assertEqual(locations["tag 0 131"]["category"], "cat0")
        total = sum(
            len(category.get("tags", []))
            for category in merged["categories"].values()
        )
        self.assertEqual(total, category_count * tags_per_category)


if __name__ == "__main__":
    unittest.main()
