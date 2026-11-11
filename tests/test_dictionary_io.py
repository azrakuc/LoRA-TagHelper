"""Tests for core.dictionary_io (shared dictionary save helpers)."""

import json
import re
import time
from datetime import datetime
from unittest import mock

from tests.helpers import TempDirTestCase
from core.backup_manager import BACKUP_DIR_NAME
from core.dictionary_io import backup_dictionary_file, save_dictionary_atomic


class SaveDictionaryAtomicTest(TempDirTestCase):
    def test_writes_pretty_utf8_json_with_trailing_newline(self):
        path = self.tmp / "nested" / "dict.json"
        save_dictionary_atomic(path, {"label": "髪", "tags": ["a"]})
        raw = path.read_bytes()
        self.assertTrue(raw.endswith(b"}\n"))
        self.assertNotIn(b"\r\n", raw)
        self.assertIn("髪".encode("utf-8"), raw)
        self.assertEqual(json.loads(raw.decode("utf-8")), {"label": "髪", "tags": ["a"]})
        self.assertEqual(raw.decode("utf-8"), json.dumps(
            {"label": "髪", "tags": ["a"]}, ensure_ascii=False, indent=2) + "\n")
        self.assertFalse((path.parent / "dict.json.tmp").exists())

    def test_overwrites_existing_file(self):
        path = self.tmp / "dict.json"
        path.write_text("old", encoding="utf-8")
        save_dictionary_atomic(str(path), {"v": 2})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"v": 2})

    def test_unserializable_data_keeps_original(self):
        path = self.tmp / "dict.json"
        path.write_text('{"v": 1}', encoding="utf-8")
        with self.assertRaises(TypeError):
            save_dictionary_atomic(path, {"v": object()})
        self.assertEqual(path.read_text(encoding="utf-8"), '{"v": 1}')


class BackupDictionaryFileTest(TempDirTestCase):
    def test_copies_into_backup_folder_with_microsecond_timestamp(self):
        path = self.tmp / "dict.json"
        path.write_text('{"v": 1}', encoding="utf-8")
        backup = backup_dictionary_file(path)
        self.assertEqual(backup.parent, self.tmp / BACKUP_DIR_NAME)
        self.assertRegex(backup.name, r"^dict\.json\.\d{8}-\d{6}-\d{6}\.bak$")
        self.assertEqual(backup.read_text(encoding="utf-8"), '{"v": 1}')

    def test_consecutive_backups_do_not_collide(self):
        path = self.tmp / "dict.json"
        path.write_text("{}", encoding="utf-8")
        first = backup_dictionary_file(path)
        time.sleep(0.001)
        second = backup_dictionary_file(path)
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())

    def test_missing_source_raises(self):
        with self.assertRaises(OSError):
            backup_dictionary_file(self.tmp / "missing.json")
        self.assertEqual(list(self.tmp.rglob("*.bak")), [])

    def test_same_timestamp_never_overwrites_previous_backup(self):
        path = self.tmp / "dict.json"
        path.write_text('{"v": 1}', encoding="utf-8")
        fixed = datetime(2026, 11, 10, 12, 0, 0, 999999)

        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        with mock.patch("core.dictionary_io.datetime", FixedClock):
            first = backup_dictionary_file(path)
            path.write_text('{"v": 2}', encoding="utf-8")
            second = backup_dictionary_file(path)
        self.assertEqual(first.name, "dict.json.20261110-120000-999999.bak")
        self.assertEqual(second.name, "dict.json.20261110-120001-000000.bak")
        self.assertEqual(first.read_text(encoding="utf-8"), '{"v": 1}')
        self.assertEqual(second.read_text(encoding="utf-8"), '{"v": 2}')

    def test_failed_copy_removes_reserved_name(self):
        path = self.tmp / "dict.json"
        path.write_text("{}", encoding="utf-8")
        with mock.patch("core.dictionary_io.shutil.copy2", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                backup_dictionary_file(path)
        self.assertEqual(list((self.tmp / BACKUP_DIR_NAME).iterdir()), [])


class SettingsDictionaryOperationsTest(TempDirTestCase):
    """Issue #4: dictionary file operations moved out of the settings view."""

    def write(self, name, data):
        path = self.tmp / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_summarize_dictionary_file(self):
        from core.dictionary_io import summarize_dictionary_file

        path = self.write("ok.json", {
            "category_order": ["hair", "other"],
            "categories": {"hair": {"tags": ["long hair", "twintails"]}, "other": {"tags": []}},
            "aliases": {"long_hair": "long hair"},
        })
        order, tag_count = summarize_dictionary_file(path)
        self.assertEqual(order, ["hair", "other"])
        # Same count the settings tab showed before: the alias is registered normalized ("long hair",
        # an existing key) and as written ("long_hair"), so 2 tags + 1 raw alias key.
        self.assertEqual(tag_count, 3)
        with self.assertRaisesRegex(ValueError, "categories"):
            summarize_dictionary_file(self.write("no_categories.json", {"category_order": []}))
        with self.assertRaisesRegex(ValueError, "category_order"):
            summarize_dictionary_file(self.write("no_order.json", {"categories": {}}))
        with self.assertRaises(ValueError):  # broken JSON (json.JSONDecodeError is a ValueError)
            (self.tmp / "broken.json").write_text("{broken", encoding="utf-8")
            summarize_dictionary_file(self.tmp / "broken.json")

    def test_create_dictionary_template(self):
        from core.dictionary_io import create_dictionary_template, summarize_dictionary_file
        from core.tag_dictionary import build_empty_dictionary_template

        path = self.tmp / "new" / "dict.json"
        create_dictionary_template(path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), build_empty_dictionary_template())
        self.assertEqual(summarize_dictionary_file(path)[1], 0)

    def test_merge_load_and_save(self):
        from core.dictionary_io import load_dictionaries_for_merge, save_merged_dictionary

        target = self.write("target.json", {"category_order": ["hair", "other"],
                                             "categories": {"hair": {"tags": ["long hair"]}, "other": {"tags": []}}})
        incoming = self.write("incoming.json", {"category_order": ["hair", "other"],
                                                 "categories": {"hair": {"tags": ["twintails"]}, "other": {"tags": []}}})
        with self.assertRaisesRegex(ValueError, "同じファイル"):
            load_dictionaries_for_merge(target, target)
        existing, new = load_dictionaries_for_merge(target, incoming)
        merged, backup = save_merged_dictionary(target, existing, new, {})
        self.assertEqual(set(merged["categories"]["hair"]["tags"]), {"long hair", "twintails"})
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), merged)
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), existing)  # backup is the old file
        self.assertEqual(backup.parent.name, BACKUP_DIR_NAME)
