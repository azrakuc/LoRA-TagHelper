"""Characterization tests for core.tag_parser."""

import unittest

from tests import helpers  # noqa: F401  (adds the project root to sys.path)
from core.tag_parser import (
    deduplicate_tags,
    format_tags,
    parse_tags,
    remove_exact_tag,
    strip_tag_weight,
)


class ParseTagsTest(unittest.TestCase):
    def test_empty_inputs_return_empty_list(self):
        self.assertEqual(parse_tags(""), [])
        self.assertEqual(parse_tags(None), [])

    def test_splits_on_comma_strips_and_drops_empty(self):
        self.assertEqual(
            parse_tags(" 1girl,  long hair ,, ,smile "),
            ["1girl", "long hair", "smile"],
        )

    def test_keeps_order_and_duplicates(self):
        self.assertEqual(parse_tags("b, a, b"), ["b", "a", "b"])

    def test_does_not_normalize_case_or_underscore(self):
        self.assertEqual(parse_tags("Long_Hair"), ["Long_Hair"])

    def test_newlines_are_not_separators(self):
        self.assertEqual(parse_tags("a\nb, c"), ["a\nb", "c"])


class FormatTagsTest(unittest.TestCase):
    def test_joins_with_comma_space(self):
        self.assertEqual(format_tags(["a", "b c"]), "a, b c")
        self.assertEqual(format_tags([]), "")

    def test_round_trip(self):
        text = "1girl, long hair, smile"
        self.assertEqual(format_tags(parse_tags(text)), text)


class DeduplicateTagsTest(unittest.TestCase):
    def test_removes_exact_duplicates_keeping_first(self):
        self.assertEqual(deduplicate_tags(["a", "b", "a", "c", "b"]), ["a", "b", "c"])

    def test_is_case_and_underscore_sensitive(self):
        self.assertEqual(
            deduplicate_tags(["Smile", "smile", "long_hair", "long hair"]),
            ["Smile", "smile", "long_hair", "long hair"],
        )


class RemoveExactTagTest(unittest.TestCase):
    def test_removes_all_exact_matches_only(self):
        self.assertEqual(
            remove_exact_tag(["smile", "light smile", "smile", "Smile"], "smile"),
            ["light smile", "Smile"],
        )

    def test_missing_tag_returns_equal_list(self):
        self.assertEqual(remove_exact_tag(["a"], "b"), ["a"])


class StripTagWeightTest(unittest.TestCase):
    def test_plain_tag_is_returned_unchanged(self):
        self.assertEqual(strip_tag_weight("long hair"), "long hair")

    def test_unchanged_tag_keeps_surrounding_whitespace(self):
        # Nothing to strip -> the original string is returned as-is.
        self.assertEqual(strip_tag_weight("  long hair "), "  long hair ")

    def test_parentheses_are_removed(self):
        self.assertEqual(strip_tag_weight("(smile)"), "smile")
        self.assertEqual(strip_tag_weight("((smile))"), "smile")
        self.assertEqual(strip_tag_weight("( smile )"), "smile")

    def test_numeric_weight_is_removed(self):
        self.assertEqual(strip_tag_weight("(smile:1.2)"), "smile")
        self.assertEqual(strip_tag_weight("smile:1.2"), "smile")
        self.assertEqual(strip_tag_weight("smile: -0.5"), "smile")
        self.assertEqual(strip_tag_weight("smile:.8"), "smile")
        self.assertEqual(strip_tag_weight("smile:2"), "smile")

    def test_non_numeric_colon_suffix_is_kept(self):
        self.assertEqual(strip_tag_weight("artist:name"), "artist:name")

    def test_unbalanced_parentheses_are_kept(self):
        self.assertEqual(strip_tag_weight("(smile"), "(smile")
        self.assertEqual(strip_tag_weight("smile)"), "smile)")

    def test_emoticon_and_time_tags_are_kept(self):
        # 重みの前にタグ名がない・数字だけのときは、重みではなく Danbooru のタグ
        for tag in (":3", "0:00", "7:08", "7:24"):
            self.assertEqual(strip_tag_weight(tag), tag)
        # 強調の括弧や重みが付いていれば、それだけを外す
        self.assertEqual(strip_tag_weight("(:3)"), ":3")
        self.assertEqual(strip_tag_weight("(:3:1.2)"), ":3")

    def test_only_parentheses_around_the_whole_tag_are_removed(self):
        # 先頭の ( が途中で閉じるタグは、全体を囲んでいない
        self.assertEqual(strip_tag_weight("(o)_(o)"), "(o)_(o)")
        self.assertEqual(strip_tag_weight("(+)_(+)"), "(+)_(+)")
        self.assertEqual(strip_tag_weight("((o)_(o))"), "(o)_(o)")
        # エスケープした括弧は数えない
        self.assertEqual(strip_tag_weight(r"(foo \(bar\):1.1)"), r"foo \(bar\)")


if __name__ == "__main__":
    unittest.main()
