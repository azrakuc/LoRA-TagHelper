"""Characterization tests for core.backup_manager."""

import time
from datetime import datetime, timedelta
from unittest import mock

from tests.helpers import TempDirTestCase
from core.backup_manager import (
    BACKUP_DIR_NAME,
    BACKUP_TIMESTAMP_FORMAT,
    BackupManager,
    _create_unique_backup_dir,
)
from core.dataset import DatasetModel


class SaveChangesTest(TempDirTestCase):
    def test_writes_only_modified_items_after_backup(self):
        folder = self.make_dataset_folder({"1.png": "a, b", "2.png": "c", "3.png": None})
        dataset = DatasetModel(str(folder))
        dataset.items[0].current_tags = ["b"]
        progress = []
        result = BackupManager().save_changes(dataset, lambda *args: progress.append(args))

        self.assertEqual((result.success_count, result.fail_count), (1, 0))
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "b")
        self.assertEqual((folder / "2.txt").read_text(encoding="utf-8"), "c")
        self.assertFalse((folder / "3.txt").exists())
        self.assertFalse(dataset.items[0].is_modified)
        self.assertEqual(dataset.items[0].original_caption, "b")
        # The backup holds the pre-save content of every existing txt.
        self.assertEqual(result.backup_path.parent, folder / BACKUP_DIR_NAME)
        self.assertEqual((result.backup_path / "1.txt").read_text(encoding="utf-8"), "a, b")
        self.assertEqual((result.backup_path / "2.txt").read_text(encoding="utf-8"), "c")
        self.assertEqual(progress, [("バックアップ", 1, 2), ("バックアップ", 2, 2), ("txt保存", 1, 1)])

    def test_item_without_txt_is_created_when_modified(self):
        folder = self.make_dataset_folder({"1.png": None})
        dataset = DatasetModel(str(folder))
        dataset.items[0].current_tags = ["new"]
        result = BackupManager().save_changes(dataset)
        self.assertEqual(result.success_count, 1)
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "new")
        self.assertTrue(dataset.items[0].has_txt)
        # No existing txt -> no backup directory is kept.
        self.assertIsNone(result.backup_path)
        self.assertEqual(list((folder / BACKUP_DIR_NAME).iterdir()), [])

    def test_saves_as_utf8(self):
        folder = self.make_dataset_folder({"1.png": "a".encode("cp932")})
        dataset = DatasetModel(str(folder))
        dataset.items[0].current_tags = ["笑顔"]
        BackupManager().save_changes(dataset)
        self.assertEqual((folder / "1.txt").read_bytes(), "笑顔".encode("utf-8"))

    def test_save_leaves_no_temp_files_and_keeps_original_on_failure(self):
        folder = self.make_dataset_folder({"1.png": "a", "2.png": "b"})
        dataset = DatasetModel(str(folder))
        dataset.items[0].current_tags = ["x"]
        dataset.items[1].current_tags = ["y"]
        BackupManager().save_changes(dataset)
        self.assertEqual(list(folder.glob(".*.tmp")), [])
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "x")
        # A failed write must not leave a half-written txt (or a temp file) behind.
        folder2 = self.make_dataset_folder({"1.png": None, "2.png": "b"}, name="dataset2")
        dataset2 = DatasetModel(str(folder2))
        dataset2.items[0].current_tags = ["x"]
        dataset2.items[1].current_tags = ["y"]
        (folder2 / "1.txt").mkdir()  # writing to a directory fails
        result = BackupManager().save_changes(dataset2)
        self.assertEqual(result.fail_count, 1)
        self.assertTrue((folder2 / "1.txt").is_dir())
        self.assertEqual(list(folder2.glob(".*.tmp")), [])
        self.assertEqual((folder2 / "2.txt").read_text(encoding="utf-8"), "y")

    def test_write_failure_is_reported_and_other_items_are_saved(self):
        folder = self.make_dataset_folder({"1.png": None, "2.png": "a"})
        dataset = DatasetModel(str(folder))
        dataset.items[0].current_tags = ["x"]
        dataset.items[1].current_tags = ["b"]
        # has_txt is False, so the backup skips it, but writing to a directory fails.
        (folder / "1.txt").mkdir()
        result = BackupManager().save_changes(dataset)
        self.assertEqual((result.success_count, result.fail_count), (1, 1))
        self.assertEqual(result.failed_files[0][0], "1.png")
        self.assertTrue(dataset.items[0].is_modified)
        self.assertEqual((folder / "2.txt").read_text(encoding="utf-8"), "b")

    def test_backup_failure_raises_before_any_write(self):
        folder = self.make_dataset_folder({"1.png": "a", "2.png": "c"})
        dataset = DatasetModel(str(folder))
        dataset.items[1].current_tags = ["d"]
        (folder / "1.txt").unlink()
        (folder / "1.txt").mkdir()  # copying a directory as a file fails
        with self.assertRaises(OSError):
            BackupManager().save_changes(dataset)
        self.assertEqual((folder / "2.txt").read_text(encoding="utf-8"), "c")

    def test_no_folder(self):
        result = BackupManager().save_changes(DatasetModel())
        self.assertEqual((result.success_count, result.fail_count, result.backup_path), (0, 0, None))


class BackupBeforeEmptyTxtCreationTest(TempDirTestCase):
    def test_backs_up_existing_txt_only_when_some_are_missing(self):
        folder = self.make_dataset_folder({"1.png": "a", "2.png": None})
        progress = []
        backup = BackupManager().create_backup_before_empty_txt_creation(
            folder, lambda *args: progress.append(args)
        )
        self.assertEqual([path.name for path in backup.glob("*.txt")], ["1.txt"])
        self.assertEqual(progress, [("既存txtをバックアップ中", 1, 1)])

    def test_returns_none_when_nothing_is_missing_or_nothing_exists(self):
        manager = BackupManager()
        complete = self.make_dataset_folder({"1.png": "a"}, name="complete")
        empty = self.make_dataset_folder({"1.png": None}, name="empty")
        self.assertIsNone(manager.create_backup_before_empty_txt_creation(complete))
        self.assertIsNone(manager.create_backup_before_empty_txt_creation(empty))
        self.assertIsNone(manager.create_backup_before_empty_txt_creation(self.tmp / "missing"))
        self.assertFalse((complete / BACKUP_DIR_NAME).exists())


class _FixedClock(datetime):
    """datetime whose now() always returns the same instant (forces name collisions)."""
    FIXED = datetime(2026, 11, 10, 12, 0, 0, 123456)

    @classmethod
    def now(cls, tz=None):
        return cls.FIXED


class UniqueBackupDirTest(TempDirTestCase):
    def test_same_timestamp_gets_next_free_microsecond(self):
        first = _create_unique_backup_dir(self.tmp, now=_FixedClock.FIXED)
        second = _create_unique_backup_dir(self.tmp, now=_FixedClock.FIXED)
        self.assertEqual(first.name, "20261110_120000_123456")
        self.assertEqual(second.name, "20261110_120000_123457")
        # Names keep the format the history tab parses, and sort newest first.
        self.assertEqual(datetime.strptime(second.name, BACKUP_TIMESTAMP_FORMAT),
                         _FixedClock.FIXED + timedelta(microseconds=1))
        self.assertEqual(BackupManager().list_backups(self.tmp), [second, first])

    def test_blocked_backup_root_still_raises(self):
        (self.tmp / BACKUP_DIR_NAME).write_text("not a directory", encoding="utf-8")
        with self.assertRaises(OSError):
            _create_unique_backup_dir(self.tmp)

    def test_colliding_backups_never_overwrite_a_restore_point(self):
        folder = self.make_dataset_folder({"1.png": "restore point", "2.png": None})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        with mock.patch("core.backup_manager.datetime", _FixedClock):
            first = manager.create_backup(dataset)
            (folder / "1.txt").write_text("current state", encoding="utf-8")
            second = manager.create_backup(dataset)
            # Previously raised FileExistsError for the pre-creation backup.
            third = manager.create_backup_before_empty_txt_creation(folder)
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual((first / "1.txt").read_text(encoding="utf-8"), "restore point")
        self.assertEqual((second / "1.txt").read_text(encoding="utf-8"), "current state")

    def test_back_to_back_backups_with_real_clock_are_distinct(self):
        folder = self.make_dataset_folder({"1.png": "a"})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        backups = [manager.create_backup(dataset) for _ in range(200)]
        self.assertEqual(len(set(backups)), 200)

    def test_restore_right_after_backup_restores_the_selected_point(self):
        # The scenario that exposed the bug: the pre-restore safety backup must not
        # land in (and overwrite) the restore point created a moment earlier.
        folder = self.make_dataset_folder({"1.png": "restore point"})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        with mock.patch("core.backup_manager.datetime", _FixedClock):
            restore_point = manager.create_backup(dataset)
            (folder / "1.txt").write_text("current state", encoding="utf-8")
            dataset.load()
            self.assertEqual(manager.restore_from_backup(restore_point, dataset), (1, 0))
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "restore point")
        self.assertEqual((restore_point / "1.txt").read_text(encoding="utf-8"), "restore point")


class ListAndRestoreTest(TempDirTestCase):
    def make_backup(self, manager, dataset):
        backup = manager.create_backup(dataset)
        time.sleep(0.01)  # keep timestamped directory names distinct
        return backup

    def test_list_backups_newest_first(self):
        folder = self.make_dataset_folder({"1.png": "a"})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        self.assertEqual(manager.list_backups(folder), [])
        first = self.make_backup(manager, dataset)
        second = self.make_backup(manager, dataset)
        self.assertEqual(manager.list_backups(folder), [second, first])

    def test_restore_replaces_txt_and_reloads(self):
        folder = self.make_dataset_folder({"1.png": "old1", "2.png": None, "3.png": None})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        backup = self.make_backup(manager, dataset)
        (folder / "1.txt").write_text("new1", encoding="utf-8")
        (folder / "2.txt").write_text("created later", encoding="utf-8")
        (folder / "3.txt").write_text("", encoding="utf-8")
        dataset.load()
        items_before = dataset.items

        self.assertEqual(manager.restore_from_backup(backup, dataset), (1, 0))
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "old1")
        # Non-empty txt missing from the backup is deleted, empty ones are kept.
        self.assertFalse((folder / "2.txt").exists())
        self.assertTrue((folder / "3.txt").exists())
        self.assertEqual(dataset.items[0].current_tags, ["old1"])
        # The dataset was reloaded (MainWindow clears its Undo history when this happens).
        self.assertIsNot(dataset.items, items_before)
        # The pre-restore state was preserved as a new backup.
        backups = manager.list_backups(folder)
        self.assertEqual(len(backups), 2)
        newest = backups[0]
        self.assertEqual((newest / "1.txt").read_text(encoding="utf-8"), "new1")
        self.assertEqual((newest / "2.txt").read_text(encoding="utf-8"), "created later")

    def test_restore_rejects_foreign_or_empty_backups(self):
        folder = self.make_dataset_folder({"1.png": "a"})
        dataset = DatasetModel(str(folder))
        manager = BackupManager()
        items_before = dataset.items
        foreign = self.tmp / "foreign"
        foreign.mkdir()
        (foreign / "1.txt").write_text("x", encoding="utf-8")
        self.assertEqual(manager.restore_from_backup(foreign, dataset), (0, 1))
        empty = folder / BACKUP_DIR_NAME / "empty"
        empty.mkdir(parents=True)
        self.assertEqual(manager.restore_from_backup(empty, dataset), (0, 1))
        self.assertEqual(manager.restore_from_backup(self.tmp / "missing", dataset), (0, 0))
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "a")
        # Rejected backups leave the dataset untouched (no reload, so Undo history is kept).
        self.assertIs(dataset.items, items_before)
