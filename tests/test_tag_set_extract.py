"""プロンプトセット抽出の行の組み立て（core/tag_set_extract.py）のテスト。"""

import unittest

from core.tag_set import TagSetEntry
from core.tag_set_extract import build_rows, count_tags, excluded_tags_path, load_excluded_tags, save_excluded_tags
from tests.helpers import TempDirTestCase

IMAGES = [
    ("a", ["1girl", "smile", "smile", "blush"]),
    ("b", ["1girl", "blush", "smile"]),
    ("c", ["1girl", "frown"]),
    ("d", ["1girl"]),
]


class BuildRowsTest(unittest.TestCase):
    def test_counts_each_image_once_in_frequency_order(self):
        self.assertEqual(count_tags(IMAGES), [("1girl", 4), ("smile", 2), ("blush", 2), ("frown", 1)])

    def test_excludes_merges_and_skips_empty_rows(self):
        result = build_rows(IMAGES, {"1girl"})
        self.assertEqual(result.entries, [TagSetEntry("a", "smile, blush", True), TagSetEntry("c", "frown", True)])
        self.assertEqual((result.merged, result.empty), (1, 1))

    def test_rows_already_registered_are_not_added_again(self):
        result = build_rows(IMAGES, {"1girl"}, ["blush, smile"])
        self.assertEqual([entry.name for entry in result.entries], ["c"])
        self.assertEqual(result.merged, 2)


class ExcludedStoreTest(TempDirTestCase):
    def test_round_trip_and_delete_when_empty(self):
        self.assertEqual(load_excluded_tags(self.tmp), set())
        save_excluded_tags(self.tmp, {"solo", "1girl"})
        self.assertEqual(load_excluded_tags(self.tmp), {"1girl", "solo"})
        save_excluded_tags(self.tmp, set())
        self.assertFalse(excluded_tags_path(self.tmp).exists())

    def test_broken_file_is_moved_aside(self):
        path = excluded_tags_path(self.tmp)
        path.parent.mkdir(parents=True)
        path.write_text('{"excluded": 1}', encoding="utf-8")
        self.assertEqual(load_excluded_tags(self.tmp), set())
        self.assertFalse(path.exists())
        self.assertEqual(len(list(path.parent.glob("*.bak"))), 1)


if __name__ == "__main__":
    unittest.main()
