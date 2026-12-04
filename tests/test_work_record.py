"""作業記録（作業完了の印・確認済）の保存と読み込み。"""

import json
import unittest
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

from core.dataset import DatasetModel
from core.work_record import STATE_DIR_NAME, STATE_FILE_NAME, WorkRecord

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    HAS_QT = True
except ImportError:  # pragma: no cover - core tests run without Qt
    HAS_QT = False

if HAS_QT:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from ui.dataset_events import Change
    from ui.thumbnails import get_thumbnail_loader

CAPTIONS = {"1.png": "a, b", "2.png": "c", "3.png": "d"}


class DatasetWorkRecordTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.make_dataset_folder(CAPTIONS)
        self.path = self.folder / STATE_DIR_NAME / STATE_FILE_NAME

    def load(self, **kwargs):
        dataset = DatasetModel()
        dataset.load(str(self.folder), **kwargs)
        return dataset

    def marks(self, dataset):
        return {item.filename: (item.is_work_done, item.is_checked) for item in dataset.items}

    def test_marks_survive_loading_the_folder_again(self):
        dataset = self.load()
        dataset.items[0].is_work_done = True
        dataset.items[1].is_checked = True
        dataset.items[2].is_work_done = dataset.items[2].is_checked = True
        self.assertTrue(dataset.save_work_record())
        self.assertEqual(self.marks(self.load()),
                         {"1.png": (True, False), "2.png": (False, True), "3.png": (True, True)})
        # タグと .txt は変わらず、記録のフォルダの中は画像として読まない
        self.assertEqual((self.folder / "1.txt").read_text(encoding="utf-8"), "a, b")
        self.assertEqual(self.load().total_images, 3)

    def test_nothing_is_written_without_marks_and_the_file_goes_away_with_the_last_mark(self):
        dataset = self.load()
        self.assertFalse(dataset.save_work_record())
        self.assertFalse(self.path.parent.exists())
        dataset.items[0].is_work_done = True
        dataset.save_work_record()
        self.assertFalse(dataset.save_work_record())      # 変わっていなければ書かない
        dataset.items[0].is_work_done = False
        self.assertTrue(dataset.save_work_record())
        self.assertFalse(self.path.parent.exists())

    def test_records_of_images_that_were_not_loaded_are_kept(self):
        sub = self.folder / "sub"
        sub.mkdir()
        (sub / "4.png").write_bytes(b"x")
        dataset = self.load(depth=1)
        next(item for item in dataset.items if item.filename == "sub/4.png").is_work_done = True
        dataset.save_work_record()
        shallow = self.load(depth=0)
        shallow.items[0].is_checked = True
        shallow.save_work_record()
        images = json.loads(self.path.read_text(encoding="utf-8"))["images"]
        self.assertEqual(images, {"1.png": ["checked"], "sub/4.png": ["done"]})

    def test_a_broken_file_is_kept_aside_and_loading_continues(self):
        self.path.parent.mkdir()
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertLogs(level="WARNING"):
            dataset = self.load()
        self.assertEqual(dataset.total_images, 3)
        backups = list(self.path.parent.glob("*.bak"))
        self.assertEqual([backup.read_text(encoding="utf-8") for backup in backups], ["{broken"])

    def test_a_failed_write_keeps_the_record_and_is_retried(self):
        dataset = self.load()
        dataset.items[0].is_work_done = True

        def fail(*_args):
            raise OSError("no")

        with mock.patch("core.work_record.os.replace", new=fail):
            with self.assertRaises(OSError):
                dataset.save_work_record()
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])
        self.assertTrue(dataset.save_work_record())
        self.assertTrue(WorkRecord(self.folder).images)

    def test_clear_removes_all_marks_and_the_file(self):
        dataset = self.load()
        dataset.items[0].is_work_done = dataset.items[1].is_checked = True
        dataset.save_work_record()
        dataset.clear_work_record()
        self.assertEqual(set(self.marks(dataset).values()), {(False, False)})
        self.assertFalse(self.path.parent.exists())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MainWindowWorkRecordTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from ui.main_window import MainWindow
        self.window = MainWindow(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "window", None)
        self.folder = self.make_dataset_folder(CAPTIONS)
        self.path = self.folder / STATE_DIR_NAME / STATE_FILE_NAME
        self.window.dataset.load(str(self.folder))

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["images"]

    def test_the_work_done_button_saves_at_once(self):
        editor = self.window.tag_editor_view
        editor.refresh_items()
        editor.select_items([self.window.dataset.items[0]])
        editor.toggle_work_done()
        self.assertEqual(self.saved(), {"1.png": ["done"]})
        editor.toggle_work_done()
        self.assertFalse(self.path.exists())

    def test_a_checked_mark_is_saved_with_the_dataset_event_and_on_close(self):
        self.window.dataset.items[1].is_checked = True
        self.window.events.notify(Change.TAGS)
        self.assertEqual(self.saved(), {"2.png": ["checked"]})
        self.window.dataset.items[2].is_checked = True
        self.window.close()
        self.assertEqual(self.saved(), {"2.png": ["checked"], "3.png": ["checked"]})

    def test_the_settings_button_clears_the_record_only_after_confirming(self):
        self.window.dataset.items[0].is_work_done = True
        self.window.events.notify(Change.TAGS)
        button = self.window.settings_view.btn_clear_work_record
        with mock.patch("ui.main_window.confirm_clear_work_record", new=CallRecorder(False)):
            button.click()
        self.assertTrue(self.path.exists())
        with mock.patch("ui.main_window.confirm_clear_work_record", new=CallRecorder(True)):
            button.click()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.window.dataset.items[0].is_work_done)

    def test_the_confirmation_defaults_to_no(self):
        from ui.dialogs import confirm_clear_work_record
        question = CallRecorder(QMessageBox.No)
        with mock.patch.object(QMessageBox, "question", new=question):
            self.assertFalse(confirm_clear_work_record(None, "dataset"))
        self.assertEqual(question.calls[0][0][-1], QMessageBox.No)

    def test_a_save_failure_is_shown_in_the_status_bar(self):
        def fail(*_args):
            raise OSError("disk full")

        self.window.dataset.items[0].is_work_done = True
        with mock.patch("core.work_record.os.replace", new=fail), self.assertLogs("ui.main_window", level="WARNING"):
            self.window.events.notify(Change.TAGS)
        self.assertIn("disk full", self.window.status_bar.currentMessage())


if __name__ == "__main__":
    unittest.main()
