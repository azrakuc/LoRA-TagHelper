"""Deterministic ordering in core.tag_quality_checker (case-only tag variants)."""

import itertools
import unittest
from types import SimpleNamespace

from tests import helpers  # noqa: F401
from core.tag_quality_checker import (
    ISSUE_CONTRADICTION,
    ISSUE_CSV_UNKNOWN,
    ISSUE_SPACING_VARIANT,
    TagQualityChecker,
)

CAPTIONS = [
    ["Long Hair", "smile", "short hair"],
    ["long hair", "Smile", "expressionless"],
    ["long_hair", "LONG HAIR", "smile"],
]


def dataset_from(captions):
    return SimpleNamespace(items=[SimpleNamespace(current_tags=list(tags), has_txt=True) for tags in captions])


def snapshot(checker, dataset):
    stats = checker.get_statistics(dataset)
    issues = checker.find_issues(dataset, csv_tags={"long hair", "smile"})
    unknown = checker.find_unknown_tags(dataset, {"categories": {"x": {"tags": ["smile"]}}})
    return stats.frequency, stats.isolated_tags, issues, unknown


class DeterministicOrderTest(unittest.TestCase):
    def test_results_do_not_depend_on_image_or_tag_order(self):
        checker = TagQualityChecker()
        expected = snapshot(checker, dataset_from(CAPTIONS))
        for image_order in itertools.permutations(CAPTIONS):
            reordered = [list(reversed(tags)) for tags in image_order]
            self.assertEqual(snapshot(checker, dataset_from(reordered)), expected)

    def test_lowercase_variant_is_the_replacement_candidate(self):
        issues = TagQualityChecker().find_issues(dataset_from(CAPTIONS))
        spacing = {issue.tag: issue.candidates for issue in issues if issue.issue == ISSUE_SPACING_VARIANT}
        # The all-lowercase form is the canonical one; previously this depended on set order.
        self.assertEqual(spacing, {
            "LONG HAIR": ("long hair",), "Long Hair": ("long hair",), "long_hair": ("long hair",),
            "Smile": ("smile",),
        })
        self.assertEqual(list(spacing), ["LONG HAIR", "Long Hair", "long_hair", "Smile"])

    def test_issue_order(self):
        issues = TagQualityChecker().find_issues(dataset_from(CAPTIONS), csv_tags={"long hair", "smile"})
        kinds = [issue.issue for issue in issues]
        self.assertEqual(kinds, sorted(kinds))
        contradiction = [issue.tag for issue in issues if issue.issue == ISSUE_CONTRADICTION]
        self.assertEqual(contradiction, ["expressionless", "long hair", "LONG HAIR", "Long Hair",
                                         "long_hair", "short hair", "smile", "Smile"])
        csv_unknown = [issue.tag for issue in issues if issue.issue == ISSUE_CSV_UNKNOWN]
        self.assertEqual(csv_unknown, ["expressionless", "short hair"])


if __name__ == "__main__":
    unittest.main()


class NormalizedCsvMemoTest(unittest.TestCase):
    """CSV の正規化の結果を覚えても、結果は変わらない（v0.15 段階 6）。"""

    CAPTIONS = [["Long Hair", "smile", "blush"], ["long_hair", "Smile"], ["red eyes", "solo"]]

    def test_same_results_with_a_memo_and_after_the_csv_changes(self):
        dataset = dataset_from(self.CAPTIONS)
        csv_tags = {"long hair", "smile"}
        checker = TagQualityChecker()
        first = (checker.find_issues(dataset, csv_tags), checker.find_unknown_tags(dataset, {}, csv_tags))
        again = (checker.find_issues(dataset, csv_tags), checker.find_unknown_tags(dataset, {}, csv_tags))
        fresh = (TagQualityChecker().find_issues(dataset, set(csv_tags)),
                 TagQualityChecker().find_unknown_tags(dataset, {}, set(csv_tags)))
        self.assertEqual(first, again)
        self.assertEqual(first, fresh)
        csv_tags.add("blush")                          # 同じ集合を書き換えたら（数が変わるので）やり直す
        changed = (checker.find_issues(dataset, csv_tags), checker.find_unknown_tags(dataset, {}, csv_tags))
        self.assertEqual(changed, (TagQualityChecker().find_issues(dataset, set(csv_tags)),
                                   TagQualityChecker().find_unknown_tags(dataset, {}, set(csv_tags))))
        self.assertNotEqual(changed, first)
        other = {"red eyes"}                           # 別の集合を渡したら、前の結果は使わない
        self.assertEqual([i.tag for i in checker.find_issues(dataset, other) if i.issue == ISSUE_CSV_UNKNOWN],
                         [i.tag for i in TagQualityChecker().find_issues(dataset, set(other))
                          if i.issue == ISSUE_CSV_UNKNOWN])

    def test_no_csv_tags(self):
        dataset = dataset_from(self.CAPTIONS)
        checker = TagQualityChecker()
        self.assertEqual(checker.find_unknown_tags(dataset, {}), TagQualityChecker().find_unknown_tags(dataset, {}))
        self.assertTrue(all(i.issue != ISSUE_CSV_UNKNOWN for i in checker.find_issues(dataset)))
