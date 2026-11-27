"""タブ4「タグマネージャー」（TagManagerView、v0.15 段階 3）のテスト。画面は出さない。"""

import os
import unittest

from tests.helpers import TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.undo_stack import UndoStack
    from ui.dataset_events import Change, DatasetChange
    from ui.thumbnails import get_thumbnail_loader
    from ui.views.tag_manager_view import PAGE_COPY, PAGE_EDIT, TagManagerView


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagManagerViewTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        folder = self.tmp / "dataset"
        folder.mkdir()
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(QColor("red"))
        for name in ("a", "b", "c", "d"):
            self.assertTrue(image.save(str(folder / f"{name}.png")))
            (folder / f"{name}.txt").write_text(f"1girl, {name}_tag", encoding="utf-8")
        self.dataset = DatasetModel()
        self.dataset.load(str(folder))
        self.config_path = self.tmp / "config.json"
        self.view = self.make_view()
        self.addCleanup(setattr, self, "view", None)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def make_view(self):
        return TagManagerView(self.dataset, UndoStack(), ConfigManager(self.config_path))

    def item(self, name):
        return next(item for item in self.dataset.items if item.image_path.stem == name)

    def target_names(self):
        table = self.view.copy_view.table_targets
        rows = sorted(index.row() for index in table.selectionModel().selectedRows())
        return [self.dataset.items[row].image_path.stem for row in rows]

    def select_targets(self, *names):
        table = self.view.copy_view.table_targets
        table.clearSelection()
        for row, item in enumerate(self.dataset.items):
            if item.image_path.stem in names:
                table.selectionModel().select(table.model().index(row, 0),
                                              QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def test_opens_tag_copy_first_and_remembers_the_last_page(self):
        self.assertEqual(self.view.current_page, PAGE_COPY)
        self.assertIs(self.view.stack.currentWidget(), self.view.copy_view)
        self.assertTrue(self.view.btn_copy_page.isChecked())
        self.view.btn_edit_page.click()
        self.assertEqual(self.view.current_page, PAGE_EDIT)
        self.assertIs(self.view.stack.currentWidget(), self.view.editor_view)
        self.assertEqual(ConfigManager(self.config_path).tag_manager_page, PAGE_EDIT)
        again = self.make_view()                       # 次に開くと、前回の画面
        self.assertEqual(again.current_page, PAGE_EDIT)
        self.assertTrue(again.btn_edit_page.isChecked())

    def test_selection_is_carried_over_both_ways(self):
        self.view.copy_view.refresh_items()
        self.select_targets("b", "d")
        self.view.show_page(PAGE_EDIT)
        self.assertEqual(self.view.editor_view.selected_items(), [self.item("b"), self.item("d")])
        self.view.editor_view.select_items([self.item("a"), self.item("c")])
        self.view.show_page(PAGE_COPY)
        self.assertEqual(self.target_names(), ["a", "c"])

    def test_changes_reach_the_hidden_page_once_when_it_is_shown(self):
        self.view.show_page(PAGE_COPY)
        editor = self.view.editor_view
        editor.select_items([self.item("a")])
        self.item("a").current_tags.append("blush")       # ほかのタブで変わった
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertNotIn("blush", [u.key for u in editor.tags_model.usages()])   # 隠れている間は届かない
        self.select_targets("a")                           # 切り替えると、適用先の選択を引き継ぐ
        self.view.show_page(PAGE_EDIT)
        self.assertIn("blush", [u.key for u in editor.tags_model.usages()])
        self.view.apply_dataset_change(DatasetChange(Change.LOADED))   # 表示中にはすぐ届く
        self.assertEqual(editor.selected_items(), [])

    def test_editor_changes_do_not_refresh_the_editor_itself_but_reach_tag_copy(self):
        self.view.show_page(PAGE_EDIT)
        editor = self.view.editor_view
        editor.select_items([self.item("a")])
        editor.edit_tag.setText("new_tag")
        self.assertTrue(editor.add_from_input())
        self.view.apply_dataset_change(DatasetChange(Change.TAGS, source=editor))
        self.view.show_page(PAGE_COPY)
        row = self.dataset.items.index(self.item("a"))
        self.assertEqual(self.view.copy_view.table_targets.item(row, 2).text(), "3")   # タグの数が更新される


if __name__ == "__main__":
    unittest.main()
