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


if __name__ == "__main__":
    unittest.main()
