"""Characterization tests for core.tag_dictionary."""

import json
import re
import unittest

from tests.helpers import TempDirTestCase
from core.tag_dictionary import (
    DEFAULT_CATEGORY_IDS,
    DEFAULT_CATEGORY_TEMPLATE,
    build_category_labels,
    build_custom_tag_dict,
    build_empty_dictionary_template,
    build_group_order,
    build_legacy_group_map,
    to_booru_tag,
    build_tag_dict_index,
    load_tag_dictionary,
    normalize_tag,
    tag_sort_key,
)


def sample_dictionary():
    return {
        "version": 1,
        "category_order": ["hair", "attire", "other"],
        "categories": {
            "hair": {"label": "髪", "tags": ["long hair", "Short_Hair", "twintails"]},
            "attire": {"label": "衣装", "tags": ["school uniform", "skirt"]},
            "other": {"label": "その他", "tags": []},
        },
        "aliases": {"Long_Hairs": "long hair", "unknown_alias": "not registered"},
        "rules": {},
    }


class NormalizeTagTest(unittest.TestCase):
    def test_lowercases_trims_and_replaces_underscores(self):
        self.assertEqual(normalize_tag("  Long_Hair "), "long hair")

    def test_collapses_repeated_spaces(self):
        self.assertEqual(normalize_tag("long   hair"), "long hair")
        self.assertEqual(normalize_tag("long__hair"), "long hair")

    def test_leading_and_trailing_underscores_are_trimmed(self):
        # Task010: trimming happens after underscore replacement.
        self.assertEqual(normalize_tag("tag_"), "tag")
        self.assertEqual(normalize_tag(" _tag_ "), "tag")
        self.assertEqual(normalize_tag("_"), "")
        self.assertEqual(normalize_tag("a _ b"), "a b")
        self.assertEqual(normalize_tag("^_^"), "^ ^")

    def test_collapses_every_kind_of_whitespace(self):
        # Issue #7: tabs, full-width spaces, no-break spaces and newlines count as one space.
        for text in ("long\thair", "long\u3000hair", "long\u00a0hair", "long\nhair", "\u3000long \t hair\u3000"):
            self.assertEqual(normalize_tag(text), "long hair", repr(text))

    def test_escaped_parentheses_match_plain_ones(self):
        # Issue #7: "\(" is prompt syntax to keep parentheses literal; it is the same tag.
        self.assertEqual(normalize_tag("Saber \\(Fate\\)"), "saber (fate)")
        self.assertEqual(normalize_tag("saber_(fate)"), "saber (fate)")
        self.assertEqual(normalize_tag("(tag)"), "(tag)")  # unescaped parentheses are kept

    def test_remembered_results_equal_the_plain_computation(self):
        # v0.14.2: 結果を覚えても、同じ表記からは覚える前と同じ結果が出る（2 回目以降も、別の表記を挟んでも）
        def plain(text):
            return " ".join(re.sub(r"\\([()])", r"\1", text).lower().replace("_", " ").split())

        samples = ["Long_Hair", "long hair", "Saber \\(Fate\\)", "^_^", "", "  ", "　A\tB C", "1girl", "ＡＢＣ"]
        for _ in range(3):
            for text in samples:
                self.assertEqual(normalize_tag(text), plain(text), repr(text))

    def test_non_string_values_are_handled_as_before(self):
        self.assertEqual(normalize_tag(None), "")
        self.assertEqual(normalize_tag(123), "123")

    def test_booru_form_is_the_same_rule_with_underscores(self):
        cases = {
            "Long Hair": "long_hair",
            "long\u3000hair": "long_hair",
            "saber \\(fate\\)": "saber_(fate)",
            "^_^": "^_^",
            ";_;": ";_;",
            "1girl": "1girl",
            "long__hair": "long_hair",
        }
        for text, expected in cases.items():
            self.assertEqual(to_booru_tag(text), expected, repr(text))
            self.assertEqual(to_booru_tag(text).replace("_", " "), normalize_tag(text))

    def test_none_and_non_string(self):
        self.assertEqual(normalize_tag(None), "")
        self.assertEqual(normalize_tag(123), "123")


class TagSortKeyTest(unittest.TestCase):
    def test_case_insensitive_with_lowercase_first_on_ties(self):
        tags = ["long_hair", "Long Hair", "LONG HAIR", "long hair", "Bangs", "ahoge"]
        self.assertEqual(sorted(tags, key=tag_sort_key),
                         ["ahoge", "Bangs", "long hair", "LONG HAIR", "Long Hair", "long_hair"])

    def test_order_does_not_depend_on_input_order(self):
        tags = ["Long Hair", "long hair", "LONG hair", "long Hair"]
        expected = sorted(tags, key=tag_sort_key)
        for rotation in range(len(tags)):
            rotated = tags[rotation:] + tags[:rotation]
            self.assertEqual(sorted(set(rotated), key=tag_sort_key), expected)
            self.assertEqual(sorted(reversed(rotated), key=tag_sort_key), expected)


class LoadTagDictionaryTest(TempDirTestCase):
    def test_loads_utf8_json(self):
        path = self.tmp / "dict.json"
        path.write_text(json.dumps({"label": "髪"}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(load_tag_dictionary(path), {"label": "髪"})
        self.assertEqual(load_tag_dictionary(str(path)), {"label": "髪"})

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_tag_dictionary(self.tmp / "missing.json")


class EmptyTemplateTest(unittest.TestCase):
    """新しい辞書のひな形は、分類済みの辞書（output/tag_dictionary_refined.json）と同じ 8 カテゴリの枠。"""

    CATEGORY_IDS = ["subject", "appearance", "attire", "expression", "action", "sexual_attire", "scene", "other"]
    SUBCATEGORY_IDS = {
        "subject": ["subject"],
        "appearance": ["hair", "eyes", "face", "body_parts"],
        "attire": ["outfit", "headwear", "neckwear", "tops", "bottoms", "legwear", "footwear", "handwear", "attire"],
        "expression": ["expression"],
        "action": ["pose", "object"],
        "scene": ["composition", "background"],
    }

    def test_structure(self):
        template = build_empty_dictionary_template()
        self.assertEqual(template["version"], 1)
        self.assertEqual(DEFAULT_CATEGORY_IDS, self.CATEGORY_IDS)
        self.assertEqual(template["category_order"], self.CATEGORY_IDS)
        self.assertEqual(list(template["categories"]), self.CATEGORY_IDS)
        self.assertEqual(template["aliases"], {})
        self.assertEqual(template["rules"]["other_position"], "keep")
        self.assertEqual(template["updated_at"], "2026-10-28T00:00:00Z")

    def test_categories_have_labels_and_subcategories_but_no_tags(self):
        template = build_empty_dictionary_template()
        categories = template["categories"]
        self.assertEqual(categories["subject"]["label"], "人数・被写体")
        self.assertEqual(categories["appearance"]["label"], "外見(髪・目・顔・体)")
        self.assertEqual(categories["sexual_attire"], {"label": "NSFW", "tags": []})
        self.assertEqual(categories["other"], {"label": "その他", "tags": [], "position": "keep"})
        for category_id, subcategory_ids in self.SUBCATEGORY_IDS.items():
            category = categories[category_id]
            self.assertEqual(category["tags"], [], category_id)
            self.assertEqual(list(category["subcategories"]), subcategory_ids, category_id)
            for subcategory in category["subcategories"].values():
                self.assertEqual(sorted(subcategory), ["label", "tags"])
                self.assertTrue(subcategory["label"])
                self.assertEqual(subcategory["tags"], [])
        # 「手動追加」は、辞書エディタがタグを移したときに作る。ひな形には入れない
        self.assertNotIn("manual", categories["attire"]["subcategories"])
        self.assertEqual(build_custom_tag_dict(template), {})

    def test_template_constant_matches_what_is_built(self):
        template = build_empty_dictionary_template()
        for category_id, label, subcategories in DEFAULT_CATEGORY_TEMPLATE:
            self.assertEqual(template["categories"][category_id]["label"], label)
            built = template["categories"][category_id].get("subcategories", {})
            self.assertEqual({sid: sub["label"] for sid, sub in built.items()}, dict(subcategories))

    def test_returns_independent_copies(self):
        first = build_empty_dictionary_template()
        first["categories"]["appearance"]["tags"].append("x")
        first["categories"]["attire"]["subcategories"]["tops"]["tags"].append("y")
        second = build_empty_dictionary_template()
        self.assertEqual(second["categories"]["appearance"]["tags"], [])
        self.assertEqual(second["categories"]["attire"]["subcategories"]["tops"]["tags"], [])

    def test_hair_and_face_tags_not_in_the_dictionary_fall_into_appearance(self):
        # 厳密モードがオフのとき、辞書にないタグは組み込みの分類を辞書のカテゴリに読み替えて振り分ける。
        # 組み込みの「顔・髪」が、8 カテゴリの「外見」に入る（以前は辞書にないカテゴリIDになった）
        from core.tag_sorter import TagSorter
        template = build_empty_dictionary_template()
        legacy_map = build_legacy_group_map(template)
        self.assertEqual(legacy_map["face_hair"], "appearance")
        classify = TagSorter.build_group_classifier(build_custom_tag_dict(template), legacy_map, False)
        self.assertEqual(classify("light blue hair"), "appearance")
        self.assertEqual(classify("blue eyes"), "appearance")
        self.assertEqual(classify("school uniform"), "attire")
        self.assertEqual(classify("smile"), "expression")
        self.assertEqual(set(legacy_map.values()) - set(template["category_order"]), set())


class BuildCategoryLabelsTest(unittest.TestCase):
    def test_defaults_only(self):
        labels = build_category_labels()
        self.assertEqual(labels["face_hair"], "顔パーツ・髪")
        self.assertEqual(labels["other"], "その他")
        self.assertEqual(build_category_labels({}), labels)
        self.assertEqual(build_category_labels("not a dict"), labels)

    def test_dictionary_labels_override_defaults(self):
        labels = build_category_labels({"categories": {
            "hair": {"label": "髪"},
            "expression": {"label": "表情"},
            "other": {},
            "broken": "x",
            "numeric": {"label": 3},
        }})
        self.assertEqual(labels["hair"], "髪")
        self.assertEqual(labels["expression"], "表情")
        self.assertEqual(labels["other"], "other")
        self.assertEqual(labels["numeric"], "3")
        self.assertNotIn("broken", labels)
        self.assertEqual(labels["face_hair"], "顔パーツ・髪")


class BuildGroupOrderTest(unittest.TestCase):
    def test_uses_category_order(self):
        self.assertEqual(build_group_order(sample_dictionary()), ["hair", "attire", "other"])

    def test_missing_order_falls_back_to_other(self):
        self.assertEqual(build_group_order({}), ["other"])
        self.assertEqual(build_group_order({"category_order": []}), ["other"])

    def test_returns_copy(self):
        dictionary = sample_dictionary()
        build_group_order(dictionary).append("x")
        self.assertEqual(dictionary["category_order"], ["hair", "attire", "other"])


class BuildCustomTagDictTest(unittest.TestCase):
    def test_maps_normalized_tags_and_aliases(self):
        result = build_custom_tag_dict(sample_dictionary())
        self.assertEqual(result["long hair"], "hair")
        self.assertEqual(result["short hair"], "hair")
        self.assertEqual(result["school uniform"], "attire")
        # Alias: normalized key plus the raw lowercase key.
        self.assertEqual(result["long hairs"], "hair")
        self.assertEqual(result["long_hairs"], "hair")
        # Alias whose target is not registered goes to "other".
        self.assertEqual(result["unknown alias"], "other")
        self.assertNotIn("Short_Hair", result)

    def test_skips_invalid_entries(self):
        dictionary = {
            "categories": {"hair": {"tags": ["ok", 1, None, ""]}, "broken": "x"},
            "aliases": {"a": 1, "": "ok"},
        }
        self.assertEqual(build_custom_tag_dict(dictionary), {"ok": "hair"})

    def test_later_category_wins_for_duplicate_tag(self):
        dictionary = {
            "categories": {"a": {"tags": ["dup"]}, "b": {"tags": ["DUP"]}},
        }
        self.assertEqual(build_custom_tag_dict(dictionary), {"dup": "b"})


class BuildLegacyGroupMapTest(unittest.TestCase):
    def test_candidates_are_resolved_against_available_categories(self):
        result = build_legacy_group_map(sample_dictionary())
        self.assertEqual(result, {
            "face_hair": "hair",
            "clothing": "attire",
            "background_scene": "other",
            "other": "other",
        })

    def test_configured_map_has_priority(self):
        dictionary = sample_dictionary()
        dictionary["rules"] = {"legacy_group_map": {
            "clothing": "attire", "face_hair": "attire", "expression": "missing",
        }}
        result = build_legacy_group_map(dictionary)
        self.assertEqual(result["clothing"], "attire")
        self.assertEqual(result["face_hair"], "attire")
        self.assertNotIn("expression", result)

    def test_category_order_counts_as_available(self):
        result = build_legacy_group_map({"category_order": ["pose"], "categories": {}})
        self.assertEqual(result, {"pose_action": "pose"})

    def test_face_and_hair_group_maps_to_appearance(self):
        # 分類済みの辞書は、髪・目・顔・体を1つの「外見」にまとめている
        result = build_legacy_group_map({"category_order": ["appearance", "attire"], "categories": {}})
        self.assertEqual(result["face_hair"], "appearance")
        # 髪や顔のカテゴリがある辞書では、これまでどおりそちらを使う
        result = build_legacy_group_map({"category_order": ["appearance", "hair"], "categories": {}})
        self.assertEqual(result["face_hair"], "hair")


class BuildTagDictIndexTest(unittest.TestCase):
    def test_index_is_position_within_category(self):
        result = build_tag_dict_index(sample_dictionary())
        self.assertEqual(result["long hair"], 0)
        self.assertEqual(result["short hair"], 1)
        self.assertEqual(result["twintails"], 2)
        self.assertEqual(result["school uniform"], 0)
        self.assertEqual(result["skirt"], 1)

    def test_aliases_share_target_index_and_unknown_targets_are_skipped(self):
        result = build_tag_dict_index(sample_dictionary())
        self.assertEqual(result["long hairs"], 0)
        self.assertNotIn("unknown alias", result)

    def test_first_occurrence_wins_and_order_controls_scan(self):
        dictionary = {
            "category_order": ["b", "a"],
            "categories": {"a": {"tags": ["x", "dup"]}, "b": {"tags": ["dup"]}},
        }
        self.assertEqual(build_tag_dict_index(dictionary), {"dup": 0, "x": 0})

    def test_categories_missing_from_order_are_ignored(self):
        dictionary = {
            "category_order": ["a"],
            "categories": {"a": {"tags": ["x"]}, "b": {"tags": ["y"]}},
        }
        self.assertEqual(build_tag_dict_index(dictionary), {"x": 0})


if __name__ == "__main__":
    unittest.main()
