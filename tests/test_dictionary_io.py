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
