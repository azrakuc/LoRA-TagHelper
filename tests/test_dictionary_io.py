"""Tests for core.dictionary_io (shared dictionary save helpers)."""

import json
import re
import time
from datetime import datetime
from unittest import mock

from tests.helpers import TempDirTestCase
from core.backup_manager import BACKUP_DIR_NAME
from core.dictionary_io import (
    DICTIONARY_BACKUP_KEEP, backup_dictionary_file, prune_dictionary_backups, save_dictionary_atomic,
)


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


class PruneDictionaryBackupsTest(TempDirTestCase):
    """#20 M1: dictionary backups are capped (newest N kept) so the folder does not grow forever."""

    def setUp(self):
        super().setUp()
        self.backup_dir = self.tmp / BACKUP_DIR_NAME
        self.backup_dir.mkdir()

    def make(self, name):
        path = self.backup_dir / name
        path.write_text("x", encoding="utf-8")
        return path

    def names(self):
        return sorted(p.name for p in self.backup_dir.iterdir())

    def test_default_keeps_the_newest_30(self):
        self.assertEqual(DICTIONARY_BACKUP_KEEP, 30)

    def test_deletes_only_the_oldest_beyond_the_limit(self):
        for day in range(1, 11):
            self.make(f"dict.json.202611{day:02d}-120000-000000.bak")
        deleted = prune_dictionary_backups(self.backup_dir, "dict.json", keep=4)
        self.assertEqual(len(deleted), 6)
        self.assertEqual(self.names(), [f"dict.json.202611{day:02d}-120000-000000.bak" for day in range(7, 11)])

    def test_both_name_formats_are_ordered_by_time(self):
        # 古い形式（マイクロ秒なし）と新しい形式が混ざっても、時刻の順に数える
        old_format = self.make("dict.json.20261101-132543.bak")
        same_second_later = self.make("dict.json.20261101-132543-500000.bak")
        newest = self.make("dict.json.20261102-000000-000001.bak")
        prune_dictionary_backups(self.backup_dir, "dict.json", keep=2)
        self.assertFalse(old_format.exists())
        self.assertTrue(same_second_later.exists())
        self.assertTrue(newest.exists())

    def test_other_files_are_never_touched(self):
        other_dictionary = self.make("other.json.20200101-000000-000000.bak")
        dataset_backup = self.backup_dir / "20200101_000000"      # データセットの復元ポイント（フォルダ）
        dataset_backup.mkdir()
        note = self.make("notes.txt")
        stray = self.make("dict.json.bak")
        for day in range(1, 6):
            self.make(f"dict.json.202611{day:02d}-120000-000000.bak")
        prune_dictionary_backups(self.backup_dir, "dict.json", keep=1)
        for path in (other_dictionary, dataset_backup, note, stray):
            self.assertTrue(path.exists(), path.name)
        self.assertEqual(len([n for n in self.names() if n.startswith("dict.json.2026")]), 1)

    def test_nothing_is_deleted_when_under_the_limit(self):
        self.make("dict.json.20261101-120000-000000.bak")
        self.assertEqual(prune_dictionary_backups(self.backup_dir, "dict.json", keep=5), [])
        self.assertEqual(len(self.names()), 1)

    def test_at_least_one_is_always_kept(self):
        self.make("dict.json.20261101-120000-000000.bak")
        self.make("dict.json.20261102-120000-000000.bak")
        prune_dictionary_backups(self.backup_dir, "dict.json", keep=0)
        self.assertEqual(self.names(), ["dict.json.20261102-120000-000000.bak"])

    def test_missing_folder_is_not_an_error(self):
        self.assertEqual(prune_dictionary_backups(self.tmp / "nope", "dict.json"), [])

    def test_failing_to_delete_one_file_does_not_stop_the_rest(self):
        for day in range(1, 6):
            self.make(f"dict.json.202611{day:02d}-120000-000000.bak")
        real_unlink = type(self.backup_dir).unlink

        def flaky(path, *args, **kwargs):
            if path.name.endswith("20261101-120000-000000.bak"):
                raise PermissionError("in use")
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(type(self.backup_dir), "unlink", flaky):
            with self.assertLogs("core.dictionary_io", level="WARNING"):
                deleted = prune_dictionary_backups(self.backup_dir, "dict.json", keep=2)
        self.assertEqual(len(deleted), 2)  # 5 個のうち古い 3 個を消そうとして、1 個は失敗
        self.assertIn("dict.json.20261101-120000-000000.bak", self.names())

    def test_backup_dictionary_file_prunes_after_copying(self):
        path = self.tmp / "dict.json"
        path.write_text('{"v": 1}', encoding="utf-8")
        for day in range(1, 36):
            self.make(f"dict.json.2026{(day - 1) // 28 + 1:02d}{(day - 1) % 28 + 1:02d}-120000-000000.bak")
        backup = backup_dictionary_file(path)
        remaining = [n for n in self.names() if n.startswith("dict.json.")]
        self.assertEqual(len(remaining), DICTIONARY_BACKUP_KEEP)
        self.assertIn(backup.name, remaining)           # 今作ったバックアップは必ず残る
        self.assertNotIn("dict.json.20260101-120000-000000.bak", remaining)

    def test_a_pruning_failure_does_not_fail_the_backup(self):
        path = self.tmp / "dict.json"
        path.write_text('{"v": 1}', encoding="utf-8")
        with mock.patch("core.dictionary_io.prune_dictionary_backups", side_effect=OSError("boom")):
            with self.assertLogs("core.dictionary_io", level="WARNING"):
                backup = backup_dictionary_file(path)
        self.assertTrue(backup.exists())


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


class ZipDictionaryTest(TempDirTestCase):
    """ZIP に入った JSON 辞書（v0.14.5）。ZIP の中の JSON は 1 つだけ。"""

    def make_zip(self, name, members):
        import zipfile
        path = self.tmp / name
        with zipfile.ZipFile(path, "w") as archive:
            for member, text in members.items():
                archive.writestr(member, text)
        return path

    def dictionary_text(self, tags=("long hair",)):
        from core.tag_dictionary import build_empty_dictionary_template
        dictionary = build_empty_dictionary_template()
        dictionary["categories"]["appearance"]["tags"] = list(tags)
        return json.dumps(dictionary, ensure_ascii=False)

    def test_the_single_json_is_found_and_read(self):
        from core.dictionary_io import dictionary_name_in_zip, is_zip_path, load_dictionary_file
        path = self.make_zip("dict.zip", {
            "folder/my_dict.json": self.dictionary_text(),
            "folder/readme.txt": "notes",
            "__MACOSX/folder/._my_dict.json": "mac",      # macOS が足すファイルは数えない
        })
        self.assertTrue(is_zip_path(path))
        self.assertTrue(is_zip_path(self.tmp / "A.ZIP"))
        self.assertFalse(is_zip_path(self.tmp / "a.json"))
        self.assertEqual(dictionary_name_in_zip(path), "folder/my_dict.json")
        self.assertEqual(load_dictionary_file(path)["categories"]["appearance"]["tags"], ["long hair"])
        self.assertFalse((self.tmp / "my_dict.json").exists())    # 読むだけでは、ファイルを作らない

    def test_zero_or_several_jsons_and_broken_files_are_rejected(self):
        from core.dictionary_io import dictionary_name_in_zip, load_dictionary_file
        cases = {
            "none.zip": ({"readme.txt": "x"}, "ありません"),
            "two.zip": ({"a.json": "{}", "b/c.JSON": "{}"}, "2 個"),
        }
        for name, (members, expected) in cases.items():
            with self.assertRaises(ValueError) as caught:
                dictionary_name_in_zip(self.make_zip(name, members))
            self.assertIn(expected, str(caught.exception))
        broken = self.tmp / "broken.zip"
        broken.write_bytes(b"not a zip")
        with self.assertRaises(ValueError):
            dictionary_name_in_zip(broken)
        with self.assertRaises(ValueError) as caught:
            load_dictionary_file(self.make_zip("bad.zip", {"d.json": "{not json"}))
        self.assertIn("d.json", str(caught.exception))

    def test_merge_reads_the_incoming_dictionary_from_a_zip(self):
        from core.dictionary_io import load_dictionaries_for_merge
        target = self.tmp / "current.json"
        target.write_text(self.dictionary_text(("long hair",)), encoding="utf-8")
        incoming = self.make_zip("incoming.zip", {"new.json": self.dictionary_text(("twintails",))})
        existing, new = load_dictionaries_for_merge(target, incoming)
        self.assertEqual(new["categories"]["appearance"]["tags"], ["twintails"])
        self.assertEqual(existing["categories"]["appearance"]["tags"], ["long hair"])

    def test_extract_writes_next_to_the_zip_and_backs_up_before_overwriting(self):
        from core.dictionary_io import dictionary_path_from_zip, extract_dictionary_from_zip
        path = self.make_zip("dict.zip", {"inner/my_dict.json": self.dictionary_text(("twintails",))})
        target = self.tmp / "my_dict.json"
        self.assertEqual(dictionary_path_from_zip(path), target)
        self.assertEqual(extract_dictionary_from_zip(path), target)
        self.assertIn("twintails", target.read_text(encoding="utf-8"))
        target.write_text(self.dictionary_text(("edited",)), encoding="utf-8")
        with self.assertRaises(FileExistsError):
            extract_dictionary_from_zip(path)                       # 同じ名前があれば、聞いてから上書きする
        self.assertIn("edited", target.read_text(encoding="utf-8"))
        extract_dictionary_from_zip(path, overwrite=True)
        self.assertIn("twintails", target.read_text(encoding="utf-8"))
        backups = list((self.tmp / BACKUP_DIR_NAME).glob("my_dict.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertIn("edited", backups[0].read_text(encoding="utf-8"))
        self.assertFalse((self.tmp / "my_dict.json.tmp").exists())

    def test_extract_does_not_write_a_broken_json(self):
        from core.dictionary_io import extract_dictionary_from_zip
        path = self.make_zip("bad.zip", {"bad.json": "{not json"})
        with self.assertRaises(ValueError):
            extract_dictionary_from_zip(path)
        self.assertFalse((self.tmp / "bad.json").exists())
