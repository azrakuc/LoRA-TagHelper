"""Undo の差分化と Redo の画面（v0.15 段階 4）のテスト。画面は出さない。PySide6 がない環境では飛ばす。"""

import os
import unittest
from functools import partial
from unittest import mock

from tests.helpers import TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.history_manager import HistoryManager
    from core.tag_cleaner import TagCleaner
    from core.undo_stack import UndoStack
    from ui.thumbnails import get_thumbnail_loader

CAPTIONS = {"1.png": "a, b", "2.png": "c", "3.png": "d"}


def _changed_items(stack):
    """直前に積んだ段の画像（Undo に積んだ画像だけを確かめるため）。"""
    return [item for item, _state in stack._undo_steps[-1]]


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MainWindowRedoTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from ui.main_window import MainWindow
        self.window = MainWindow(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "window", None)
        self.window.dataset.load(str(self.make_dataset_folder(CAPTIONS)))

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_redo_shortcuts(self):
        self.assertEqual(self.window.act_redo.shortcuts(),
                         [QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])

    def test_undo_then_redo_from_the_menu_and_the_tag_editor(self):
        window, item = self.window, self.window.dataset.items[0]
        with window.undo_stack.record(window.dataset):
            item.current_tags = ["x"]
        window._undo()
        self.assertEqual(item.current_tags, ["a", "b"])
        self.assertTrue(window.undo_stack.can_redo)
        window._update_status_bar()
        self.assertIn("Redo: " + "可", window.status_bar.currentMessage())

        window.act_redo.trigger()
        self.assertEqual(item.current_tags, ["x"])
        self.assertFalse(window.undo_stack.can_redo)

        window.tag_editor_view.undo_requested.emit()
        self.assertEqual(item.current_tags, ["a", "b"])
        window.tag_editor_view.redo_requested.emit()
        self.assertEqual(item.current_tags, ["x"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorRedoTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        from ui.views.tag_editor_view import TagEditorView
        self.dataset = DatasetModel(str(self.make_dataset_folder(CAPTIONS)))
        self.undo = UndoStack()
        self.view = TagEditorView(self.dataset, self.undo, ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "view", None)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_edit_records_only_the_selected_images(self):
        items = self.dataset.items
        self.view.select_items(items[:2])
        self.view.edit_tag.setText("new")
        self.assertTrue(self.view.add_from_input())
        self.assertEqual(_changed_items(self.undo), items[:2])

    def test_redo_button_follows_the_history(self):
        from ui.dataset_events import Change, DatasetChange
        self.view.select_items(self.dataset.items[:1])
        self.assertFalse(self.view.btn_redo.isEnabled())
        self.view.edit_tag.setText("new")
        self.view.add_from_input()
        self.undo.undo(self.dataset)
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertTrue(self.view.btn_redo.isEnabled())
        self.undo.redo(self.dataset)
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertFalse(self.view.btn_redo.isEnabled())
        self.assertTrue(self.view.btn_undo.isEnabled())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagCheckUndoTest(TempDirTestCase):
    """タブ2: 確認チェックの 1 枚ずつの切り替えと、キャプションの直接編集。"""

    def setUp(self):
        super().setUp()
        from ui.views.tag_check_view import TagCheckView
        self.dataset = DatasetModel(str(self.make_dataset_folder(CAPTIONS)))
        self.undo = UndoStack()
        self.view = TagCheckView(self.dataset, TagCleaner(self.dataset), self.undo,
                                 HistoryManager(self.tmp / "h.json"), config_mgr=ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "view", None)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_toggling_one_check_is_one_undo_step(self):
        grid = self.view.thumb_grid
        grid.set_items(self.dataset.items)
        item = self.dataset.items[1]
        grid.cards[1].chk_confirm.setChecked(True)
        self.assertTrue(item.is_checked)
        self.assertEqual(self.undo.depth, 1)
        self.assertEqual(_changed_items(self.undo), [item])
        self.undo.undo(self.dataset)
        self.assertFalse(item.is_checked)
        self.undo.redo(self.dataset)
        self.assertTrue(item.is_checked)

    def test_caption_edit_records_only_the_edited_image(self):
        item = self.dataset.items[2]
        self.view._on_image_selected(item)
        self.view.txt_item_caption.setPlainText("d, e")
        self.view.txt_item_caption.setPlainText("d, e, f")
        self.assertEqual(self.undo.depth, 1)
        self.assertEqual(_changed_items(self.undo), [item])
        self.undo.undo(self.dataset)
        self.assertEqual(item.current_tags, ["d"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ThumbnailGridRecorderTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        from ui.widgets.thumbnail_grid import ThumbnailGrid
        self.dataset = DatasetModel(str(self.make_dataset_folder(CAPTIONS)))
        self.grid = ThumbnailGrid(thumb_size=40)
        self.addCleanup(setattr, self, "grid", None)
        self.grid.set_items(self.dataset.items)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_without_recorder_the_check_is_applied_directly(self):
        self.grid.cards[0].chk_confirm.setChecked(True)
        self.assertTrue(self.dataset.items[0].is_checked)
        stack = UndoStack()
        self.grid.set_check_recorder(partial(stack.record, self.dataset))
        self.grid.cards[0].chk_confirm.setChecked(False)
        self.assertFalse(self.dataset.items[0].is_checked)
        self.assertEqual(stack.depth, 1)

    def test_check_all_is_recorded_once_by_the_caller(self):
        stack = UndoStack()
        self.grid.set_check_recorder(partial(stack.record, self.dataset))
        with stack.record(self.dataset):
            self.grid.set_all_checked(True)
        self.assertEqual(stack.depth, 1)
        self.assertTrue(all(item.is_checked for item in self.dataset.items))
        stack.undo(self.dataset)
        self.assertFalse(any(item.is_checked for item in self.dataset.items))
        # 一括設定のあとは、1 枚ずつの切り替えがまた記録される（カードの表示は Undo 前のままなので、
        # 1 回目の切り替えは画像の状態を変えず、積まない）
        self.assertEqual(stack.depth, 0)
        self.grid.cards[2].chk_confirm.setChecked(False)
        self.assertEqual(stack.depth, 0)
        self.grid.cards[2].chk_confirm.setChecked(True)
        self.assertEqual(stack.depth, 1)
        self.assertFalse(stack.can_redo)   # 新しく積んだので Redo は消える


if __name__ == "__main__":
    unittest.main()
