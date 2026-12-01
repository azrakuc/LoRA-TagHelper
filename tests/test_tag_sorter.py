"""Characterization tests for core.tag_sorter."""

import unittest

from tests.helpers import TempDirTestCase
from core.dataset import DatasetModel
from core.tag_dictionary import normalize_tag as dictionary_normalize_tag
from core.config_manager import ConfigManager
from tests.test_tag_edit_service import make_item
from core.tag_sorter import TagSorter, normalize_tag, parse_fixed_tag_positions, sort_options


class SorterNormalizeTagTest(unittest.TestCase):
    """Task010: tag_sorter re-exports the single tag_dictionary.normalize_tag."""

    def test_is_the_shared_implementation(self):
        self.assertIs(normalize_tag, dictionary_normalize_tag)

    def test_basic_normalization(self):
        self.assertEqual(normalize_tag(" Long_Hair "), "long hair")

    def test_repeated_spaces_are_collapsed(self):
        self.assertEqual(normalize_tag("long  hair"), "long hair")
        self.assertEqual(normalize_tag("long__hair"), "long hair")

    def test_none_returns_empty(self):
        self.assertEqual(normalize_tag(None), "")


class DoubleSpaceTagMatchingTest(unittest.TestCase):
    """Task010: tags with repeated spaces now match normalized settings."""

    def test_fixed_position_matches_double_space_tag(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(
                ["a", "long  hair", "b"], fixed_count=0, fixed_positions={"long hair": 0}
            ),
            ["long  hair", "a", "b"],
        )

    def test_dictionary_index_matches_double_space_tag(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(
                ["grin", "light  smile", "smile"], fixed_count=0,
                tag_dict_index={"smile": 0, "light smile": 1, "grin": 2},
            ),
            ["smile", "light  smile", "grin"],
        )

    def test_custom_dict_matches_double_space_tag(self):
        self.assertEqual(
            TagSorter.get_tag_group("my__tag", {"my tag": "clothing"}), "clothing"
        )

    def test_parsed_positions_treat_spacing_variants_as_duplicates(self):
        with self.assertRaises(ValueError):
            parse_fixed_tag_positions("long hair = 1\nlong  hair = 2")

    def test_underscore_only_tag_name_is_empty(self):
        with self.assertRaises(ValueError) as context:
            parse_fixed_tag_positions("_ = 1")
        self.assertIn("タグ名が空です", str(context.exception))
        self.assertEqual(TagSorter.get_tag_group("_"), "other")


class ParseFixedTagPositionsTest(unittest.TestCase):
    def test_parses_one_based_lines_into_zero_based(self):
        text = "Long_Hair = 2\n# comment\n\n  smile=1  \n"
        self.assertEqual(parse_fixed_tag_positions(text), {"long hair": 1, "smile": 0})

    def test_empty_text(self):
        self.assertEqual(parse_fixed_tag_positions(""), {})

    def test_last_equals_sign_separates_position(self):
        self.assertEqual(parse_fixed_tag_positions("a=b = 3"), {"a=b": 2})

    def assert_error(self, text, fragment):
        with self.assertRaises(ValueError) as context:
            parse_fixed_tag_positions(text)
        self.assertIn(fragment, str(context.exception))

    def test_errors_report_line_numbers(self):
        self.assert_error("smile", "1行目")
        self.assert_error("ok = 1\n = 2", "2行目: タグ名が空です")
        self.assert_error("smile = x", "1行目: 位置は1以上の整数")
        self.assert_error("smile = 0", "1行目: 位置は1以上の整数")

    def test_duplicate_tag_is_detected_after_normalization(self):
        self.assert_error("long hair = 1\nLong_Hair = 2", "2行目: タグ 'Long_Hair' が重複")

    def test_duplicate_position_is_detected(self):
        self.assert_error("a = 1\nb = 1", "2行目: 位置 1 は 'a' と重複")


class GetTagGroupTest(unittest.TestCase):
    def test_builtin_dictionary(self):
        self.assertEqual(TagSorter.get_tag_group("blonde hair"), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("Blonde_Hair"), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("school uniform"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("standing"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("smile"), "expression")
        self.assertEqual(TagSorter.get_tag_group("simple background"), "background_scene")

    def test_rule_based_patterns(self):
        self.assertEqual(TagSorter.get_tag_group("holding sword"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("frilled skirt"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("looking away"), "expression")
        self.assertEqual(TagSorter.get_tag_group("night city sky"), "background_scene")

    def test_rules_are_checked_in_definition_order(self):
        # "holding " (pose_action) is defined before "hat" (clothing).
        self.assertEqual(TagSorter.get_tag_group("holding hat"), "pose_action")

    def test_suffix_rule_has_no_word_boundary(self):
        # "string" ends with "ring" -> clothing (current quirk).
        self.assertEqual(TagSorter.get_tag_group("string"), "clothing")

    def test_unknown_and_empty_tags_are_other(self):
        self.assertEqual(TagSorter.get_tag_group("zzz"), "other")
        self.assertEqual(TagSorter.get_tag_group("1girl"), "other")
        self.assertEqual(TagSorter.get_tag_group("   "), "other")

    def test_custom_dict_has_priority_and_keys_are_normalized(self):
        custom = {"My_Tag": "clothing", "smile": "face_hair"}
        self.assertEqual(TagSorter.get_tag_group("my tag", custom), "clothing")
        self.assertEqual(TagSorter.get_tag_group("smile", custom), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("blonde hair", custom), "face_hair")

    def test_first_matching_custom_key_wins(self):
        custom = {"a_b": "first", "A B": "second"}
        self.assertEqual(TagSorter.get_tag_group("a b", custom), "first")

    def test_strict_mode_sends_unknown_tags_to_other(self):
        custom = {"my tag": "clothing"}
        self.assertEqual(
            TagSorter.get_tag_group("blonde hair", custom, strict_mode=True), "other"
        )
        self.assertEqual(
            TagSorter.get_tag_group("my tag", custom, strict_mode=True), "clothing"
        )

    def test_strict_mode_without_custom_dict_is_ignored(self):
        self.assertEqual(TagSorter.get_tag_group("blonde hair", None, strict_mode=True), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("blonde hair", {}, strict_mode=True), "face_hair")

    def test_legacy_group_map_applies_to_every_source(self):
        mapping = {"face_hair": "hair", "clothing": "attire", "pose_action": "pose"}
        self.assertEqual(TagSorter.get_tag_group("blonde hair", None, mapping), "hair")
        self.assertEqual(TagSorter.get_tag_group("holding sword", None, mapping), "pose")
        self.assertEqual(TagSorter.get_tag_group("x", {"x": "clothing"}, mapping), "attire")
        self.assertEqual(TagSorter.get_tag_group("zzz", None, mapping), "other")


class BuildGroupClassifierTest(unittest.TestCase):
    def test_matches_get_tag_group(self):
        cases = [
            (None, None, False),
            ({"My_Tag": "clothing", "my tag": "face_hair", "smile": "face_hair"}, None, False),
            ({"my tag": "clothing"}, {"clothing": "attire", "face_hair": "hair"}, True),
            ({}, {"face_hair": "hair"}, True),
        ]
        tags = ["my tag", "MY__TAG", "smile", "blonde hair", "holding sword", "zzz", "", "_", "string"]
        for custom, legacy, strict in cases:
            classify = TagSorter.build_group_classifier(custom, legacy, strict)
            for tag in tags:
                with self.subTest(custom=custom, legacy=legacy, strict=strict, tag=tag):
                    self.assertEqual(classify(tag), TagSorter.get_tag_group(tag, custom, legacy, strict))


class SortCaptionTagsTest(unittest.TestCase):
    TAGS = ["1girl", "smile", "blonde hair", "zzz", "holding sword", "school uniform"]

    def test_empty(self):
        self.assertEqual(TagSorter.sort_caption_tags([]), [])

    def test_default_order_with_one_fixed_tag(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(self.TAGS),
            ["1girl", "blonde hair", "school uniform", "holding sword", "smile", "zzz"],
        )

    def test_fixed_count_zero_and_overflow(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(["smile", "blonde hair"], fixed_count=0),
            ["blonde hair", "smile"],
        )
        self.assertEqual(
            TagSorter.sort_caption_tags(["smile", "blonde hair"], fixed_count=10),
            ["smile", "blonde hair"],
        )
        self.assertEqual(
            TagSorter.sort_caption_tags(["smile", "blonde hair"], fixed_count=-1),
            ["blonde hair", "smile"],
        )

    def test_input_order_is_kept_inside_bucket(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(["x", "smile", "blush", "grin"], fixed_count=0),
            ["smile", "blush", "grin", "x"],
        )

    def test_custom_group_order_and_other_always_last(self):
        order = ["other", "expression", "face_hair"]
        self.assertEqual(
            TagSorter.sort_caption_tags(self.TAGS, fixed_count=0, group_order=order),
            # Groups missing from the order are sent to "other".
            ["smile", "blonde hair", "1girl", "zzz", "holding sword", "school uniform"],
        )

    def test_fixed_positions_override_fixed_prefix(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(self.TAGS, fixed_positions={"SMILE": 0}),
            ["smile", "1girl", "blonde hair", "school uniform", "holding sword", "zzz"],
        )

    def test_same_fixed_position_keeps_input_order(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(
                ["a", "b", "c", "d"], fixed_count=0, fixed_positions={"c": 1, "b": 1}
            ),
            ["a", "b", "c", "d"],
        )

    def test_fixed_position_beyond_end_is_appended(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(["a", "b"], fixed_count=0, fixed_positions={"a": 99}),
            ["b", "a"],
        )

    def test_negative_fixed_position_is_clamped_to_zero(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(["a", "b"], fixed_count=0, fixed_positions={"b": -5}),
            ["b", "a"],
        )

    def test_tag_dict_index_sorts_inside_bucket_with_unknown_last(self):
        index = {"blush": 0, "smile": 1}
        self.assertEqual(
            TagSorter.sort_caption_tags(
                ["grin", "smile", "blush"], fixed_count=0, tag_dict_index=index
            ),
            ["blush", "smile", "grin"],
        )

    def test_strict_mode_and_custom_dict(self):
        self.assertEqual(
            TagSorter.sort_caption_tags(
                ["blonde hair", "mine"], fixed_count=0,
                custom_dict={"mine": "face_hair"}, strict_mode=True,
            ),
            ["mine", "blonde hair"],
        )

    def test_first_matching_custom_key_wins_in_sort_path(self):
        # Task011: the sort path uses a pre-normalized dict; first key must still win.
        custom = {"a_b": "face_hair", "A B": "expression", "a  b": "clothing"}
        self.assertEqual(
            TagSorter.sort_caption_tags(["smile", "A_B"], fixed_count=0, custom_dict=custom),
            ["A_B", "smile"],
        )

    def test_custom_group_value_none_goes_to_other(self):
        self.assertIsNone(TagSorter.get_tag_group("x", {"x": None}))
        self.assertEqual(
            TagSorter.sort_caption_tags(["x", "smile"], fixed_count=0, custom_dict={"x": None}),
            ["smile", "x"],
        )

    def test_does_not_mutate_input(self):
        tags = list(self.TAGS)
        TagSorter.sort_caption_tags(tags)
        self.assertEqual(tags, self.TAGS)


class SortDatasetTest(TempDirTestCase):
    def test_sorts_items_and_counts_changes(self):
        folder = self.make_dataset_folder({
            "1.png": "1girl, smile, blonde hair",
            "2.png": "1girl, blonde hair, smile",
            "3.png": "",
            "4.png": None,
        })
        dataset = DatasetModel(str(folder))
        modified = TagSorter.sort_dataset(dataset)
        self.assertEqual(modified, 1)
        self.assertEqual(dataset.items[0].current_tags, ["1girl", "blonde hair", "smile"])
        self.assertEqual(dataset.items[1].current_tags, ["1girl", "blonde hair", "smile"])
        self.assertEqual(dataset.items[2].current_tags, [])
        self.assertFalse(dataset.items[3].has_txt)

    def test_source_tags_by_path_replaces_input(self):
        folder = self.make_dataset_folder({"1.png": "a, b"})
        dataset = DatasetModel(str(folder))
        item = dataset.items[0]
        modified = TagSorter.sort_dataset(
            dataset, fixed_count=0,
            source_tags_by_path={str(item.image_path): ["smile", "blonde hair"]},
        )
        self.assertEqual(modified, 1)
        self.assertEqual(item.current_tags, ["blonde hair", "smile"])


class SortOptionsTest(TempDirTestCase):
    def test_without_config(self):
        options = sort_options()
        self.assertEqual(options["fixed_count"], 1)
        self.assertIsNone(options["custom_dict"])
        self.assertFalse(options["strict_mode"])
        self.assertEqual(sort_options(None, 3, ["general"])["group_order"], ["general"])

    def test_saved_settings_are_used_unless_given(self):
        config = ConfigManager(self.tmp / "config.json")
        config.fixed_tag_count = 2
        options = sort_options(config)
        self.assertEqual(options["fixed_count"], 2)
        self.assertEqual(options["group_order"], config.get_tag_dictionary_group_order())
        self.assertEqual(options["fixed_positions"], config.get_fixed_tag_positions())
        self.assertEqual(options["strict_mode"], config.sort_strict_mode)
        given = sort_options(config, 0, ["other"])
        self.assertEqual((given["fixed_count"], given["group_order"]), (0, ["other"]))

    def test_options_can_be_passed_to_the_sorter(self):
        config = ConfigManager(self.tmp / "config.json")
        tags = ["smile", "1girl", "long_hair"]
        self.assertEqual(sorted(TagSorter.sort_caption_tags(tags, **sort_options(config))), sorted(tags))


class SortItemsTest(unittest.TestCase):
    OPTIONS = {
        "fixed_count": 1,
        "group_order": ["character", "hair", "expression", "other"],
        "custom_dict": {"Long_Hair": "hair", "smile": "expression", "alice": "character"},
    }

    def test_same_result_as_sorting_one_by_one_and_only_the_given_items(self):
        lists = [["1girl", "smile", "long_hair", "alice", "blush"], ["smile", "alice"], [],
                 ["1girl", "alice", "long_hair", "smile"]]
        items = [make_item(tags) for tags in lists]
        untouched = make_item(["1girl", "smile", "alice"])
        expected = [TagSorter.sort_caption_tags(tags, **self.OPTIONS) for tags in lists]
        changed = TagSorter.sort_items(items, **self.OPTIONS)
        self.assertEqual([item.current_tags for item in items], expected)
        self.assertEqual(changed, sum(1 for tags, result in zip(lists, expected) if tags != result))
        self.assertEqual(untouched.current_tags, ["1girl", "smile", "alice"])
        self.assertEqual(TagSorter.sort_items(items, **self.OPTIONS), 0)       # 並んでいれば変えない


if __name__ == "__main__":
    unittest.main()
