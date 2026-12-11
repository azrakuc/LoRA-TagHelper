"""タグセット（core/tag_set.py）のテスト。"""

import unittest

from core.tag_set import (
    TagSetEntry, format_publish_text, load_tag_sets, normalize_entries, normalize_tags, save_tag_sets, tag_sets_path,
)
from core.work_record import WorkRecord
from tests.helpers import TempDirTestCase

ENTRIES = [
    TagSetEntry("トリガー (Trigger)", "my_character, blue eyes,"),
    TagSetEntry("髪結い (hair up) ※Trigger全文掲載", "my_character, hair up", True),
    TagSetEntry("私服 (casual)", "casual, blue jacket"),
]


class FormatTest(unittest.TestCase):
    def test_publish_text_has_no_markdown_or_indent(self):
        self.assertEqual(format_publish_text(ENTRIES), "\n".join([
            "トリガー (Trigger)",
            "my_character, blue eyes,",
            "髪結い (hair up) ※Trigger全文掲載",
            "my_character, hair up,",
            "",
            "私服 (casual)",
            "casual, blue jacket,",
        ]))

    def test_empty_parts_are_skipped(self):
        entries = [TagSetEntry(), TagSetEntry("名前だけ"), TagSetEntry("", "a"), TagSetEntry(is_child=True)]
        self.assertEqual(format_publish_text(entries), "名前だけ\n\na,")
        self.assertEqual(format_publish_text([]), "")

    def test_normalize_keeps_order_and_drops_blanks_and_duplicates(self):
        self.assertEqual(normalize_tags(" b ,a,, b,\r\nc\n"), "b, a, c")
        self.assertEqual(normalize_entries([TagSetEntry(" n ", "x,x"), TagSetEntry(" ", " , ")]),
                         [TagSetEntry("n", "x")])


class StoreTest(TempDirTestCase):
    def test_round_trip_and_delete_when_empty(self):
        self.assertEqual(load_tag_sets(self.tmp), [])
        entries = normalize_entries(ENTRIES)
        save_tag_sets(self.tmp, entries)
        self.assertEqual(load_tag_sets(self.tmp), entries)
        self.assertEqual(list(tag_sets_path(self.tmp).parent.glob("*.tmp")), [])
        save_tag_sets(self.tmp, [])
        self.assertFalse(tag_sets_path(self.tmp).exists())

    def test_clearing_work_record_keeps_tag_sets(self):
        save_tag_sets(self.tmp, normalize_entries(ENTRIES))
        WorkRecord(self.tmp).clear()
        self.assertTrue(tag_sets_path(self.tmp).exists())

    def test_broken_file_is_moved_aside(self):
        path = tag_sets_path(self.tmp)
        path.parent.mkdir(parents=True)
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_tag_sets(self.tmp)
        self.assertFalse(path.exists())
        self.assertEqual(len(list(path.parent.glob("tag_sets.json.*.bak"))), 1)


if __name__ == "__main__":
    unittest.main()
