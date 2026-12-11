"""タブ6「🧩 タグセット作成」（TagSetBuilderView）のテスト。画面は出さない。"""

import os
import unittest
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.tag_set import TagSetEntry, load_tag_sets, save_tag_sets, tag_sets_path
    from ui.dataset_events import Change
    from ui.dialogs import SAVE_CHOICE_CANCEL, SAVE_CHOICE_DISCARD, SAVE_CHOICE_SAVE
    from ui.thumbnails import get_thumbnail_loader
    from ui.views import tag_set_builder_view
    from ui.views.tag_set_builder_view import PublishDialog, TagSetBuilderView


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagSetBuilderViewTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.make_dataset_folder({"a.png": "1girl, red", "b.png": "1boy"})
        self.dataset = DatasetModel()
        self.dataset.load(str(self.folder))
        self.view = TagSetBuilderView(self.dataset)
        self.addCleanup(setattr, self, "view", None)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def add(self, name, tags):
        self.view.add_parent_row()
        row = self.view.rows[-1]
        row.edit_name.setText(name)
        row.edit_tags.setPlainText(tags)
        return row

    def select(self, row):
        self.view.list_images.setCurrentIndex(self.view.image_model.index(row))

    def ask(self, choice):
        recorder = CallRecorder(choice)
        patcher = mock.patch.object(tag_set_builder_view, "ask_save_tag_sets", recorder)
        patcher.start()
        self.addCleanup(patcher.stop)
        return recorder

    def test_selecting_an_image_shows_its_caption_read_only(self):
        self.assertTrue(self.view.view_caption.isReadOnly())
        self.select(1)
        self.assertEqual(self.view.view_caption.toPlainText(), "1boy")
        self.dataset.items[1].current_tags = ["1boy", "blue"]
        self.view.refresh()
        self.assertEqual(self.view.view_caption.toPlainText(), "1boy, blue")

    def test_filter_by_file_name(self):
        self.view.edit_filter.setText("B")
        self.view._apply_filter()
        self.assertEqual([item.filename for item in self.view.image_model.items()], ["b.png"])

    def test_save_normalizes_and_writes(self):
        self.assertFalse(self.view.btn_save.isEnabled())
        self.add("トリガー", "x, x ,y,")
        self.assertTrue(self.view.is_modified())
        self.assertTrue(self.view.btn_save.isEnabled())
        self.assertTrue(self.view.save())
        self.assertEqual(load_tag_sets(self.folder), [TagSetEntry("トリガー", "x, y")])
        self.assertEqual(self.view.rows[0].edit_tags.toPlainText(), "x, y")
        self.assertFalse(self.view.is_modified())
        self.assertEqual(self.dataset.items[0].current_tags, ["1girl", "red"])   # キャプションは変えない

    def test_move_remove_and_publish_text(self):
        self.add("A", "a")
        second = self.add("B", "b")
        self.view.move_row(second, -1)
        self.assertEqual([entry.name for entry in self.view.entries()], ["B", "A"])
        self.view.rows[1].combo_kind.setCurrentIndex(1)
        self.assertEqual(self.view.publish_text(), "B\nb,\n- A\na,")
        self.view.remove_row(second)
        self.assertEqual([entry.name for entry in self.view.entries()], ["A"])

    def test_publish_dialog_copies_all(self):
        dialog = PublishDialog("A\na,")
        dialog.copy_all()
        self.assertEqual(QApplication.clipboard().text(), "A\na,")
        dialog = None

    def test_reload_of_the_same_folder_keeps_unsaved_rows(self):
        self.add("A", "a")
        asked = self.ask(SAVE_CHOICE_CANCEL)
        self.assertTrue(self.view.confirm_leave(str(self.folder)))
        self.dataset.load(str(self.folder))
        self.view.reload()
        self.view.refresh()
        self.assertEqual([entry.name for entry in self.view.entries()], ["A"])
        self.assertFalse(asked.called)

    def test_switching_folder_asks_and_saves(self):
        self.add("A", "a")
        self.ask(SAVE_CHOICE_SAVE)
        other = self.make_dataset_folder({"c.png": "z"}, name="other")
        save_tag_sets(other, [TagSetEntry("O", "o")])
        self.assertTrue(self.view.confirm_leave(str(other)))
        self.dataset.load(str(other))
        self.view.reload()
        self.view.refresh()
        self.assertEqual(load_tag_sets(self.folder), [TagSetEntry("A", "a")])
        self.assertEqual([entry.name for entry in self.view.entries()], ["O"])

    def test_cancel_keeps_rows_and_discard_reverts(self):
        self.add("A", "a")
        self.ask(SAVE_CHOICE_CANCEL)
        self.assertFalse(self.view.confirm_leave())
        self.assertEqual(len(self.view.rows), 1)
        self.ask(SAVE_CHOICE_DISCARD)
        self.assertTrue(self.view.confirm_leave())
        self.assertEqual(self.view.rows, [])
        self.assertFalse(tag_sets_path(self.folder).exists())

    def test_no_dataset_disables_buttons(self):
        view = TagSetBuilderView(DatasetModel())
        self.assertFalse(view.btn_add.isEnabled())
        self.assertFalse(view.btn_save.isEnabled())
        self.assertTrue(view.confirm_leave())
        view = None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MainWindowTagSetTest(TempDirTestCase):
    """MainWindow とのつなぎ: 保存していないタグセットがあれば、別のフォルダの読み込みと終了の前に聞く。"""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from ui.main_window import MainWindow
        self.window = MainWindow(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "window", None)
        self.folder = self.make_dataset_folder({"a.png": "1girl"})
        self.window.dataset.load(str(self.folder))
        self.window.events.notify(Change.LOADED)
        self.window.tabs.setCurrentWidget(self.window.tag_cleansing_view)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_cancel_stops_loading_another_folder_and_closing(self):
        builder = self.window.tag_cleansing_view.builder_tab
        builder.add_parent_row()
        builder.rows[0].edit_name.setText("A")
        asked = CallRecorder(SAVE_CHOICE_CANCEL)
        other = self.make_dataset_folder({"b.png": "x"}, name="other")
        with mock.patch.object(tag_set_builder_view, "ask_save_tag_sets", asked):
            self.window.dataset_view.load_folder(str(other))
            self.assertIsNone(self.window.dataset_view._load_thread)
            self.assertEqual(self.window.dataset.folder_path, self.folder)
            self.assertFalse(self.window.close())
        self.assertEqual(len(asked.calls), 2)
        self.assertEqual([entry.name for entry in builder.entries()], ["A"])
        builder = None


if __name__ == "__main__":
    unittest.main()
