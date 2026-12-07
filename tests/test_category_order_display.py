"""カテゴリ順の表示（タブ3「カテゴリ順」と、設定の「辞書設定」タブ）。

設定の「辞書設定」タブのカテゴリ順は、JSON 辞書のカテゴリID（例: ``subject (subject)``）のまま出ていた。
タブ3と同じ「番号. カテゴリ名」（ツールチップにID）にそろえた。表示と並べ替えは
ui/widgets/category_order_list.py の共通処理を使う。PySide6 がない環境では飛ばす。
"""

import json
import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import CallRecorder, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QListWidget, QMessageBox

    APP = QApplication.instance() or QApplication([])


def texts(list_widget):
    return [list_widget.item(index).text() for index in range(list_widget.count())]


def tooltips(list_widget):
    return [list_widget.item(index).toolTip() for index in range(list_widget.count())]


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class CategoryOrderListTest(unittest.TestCase):
    def make(self, order, labels):
        from ui.widgets.category_order_list import fill_category_order
        widget = QListWidget()
        self.addCleanup(setattr, self, "widget", None)
        self.widget = widget
        fill_category_order(widget, order, labels)
        return widget

    def test_items_show_number_and_label_with_the_id_as_tooltip(self):
        from ui.widgets.category_order_list import category_order
        widget = self.make(["a", "b", "other"], {"a": "人数・被写体", "b": "衣装", "other": "その他"})
        self.assertEqual(texts(widget), ["1. 人数・被写体", "2. 衣装", "3. その他"])
        self.assertEqual(tooltips(widget), ["a", "b", "other"])
        self.assertEqual(category_order(widget), ["a", "b", "other"])

    def test_unknown_category_falls_back_to_its_id(self):
        widget = self.make(["x", "other"], {"other": "その他"})
        self.assertEqual(texts(widget), ["1. x", "2. その他"])

    def test_moving_renumbers_and_keeps_labels_even_with_dots_in_them(self):
        from ui.widgets.category_order_list import category_order, move_category
        widget = self.make(["a", "b", "c", "other"], {"a": "A. one", "b": "B", "c": "C", "other": "Other"})
        widget.setCurrentRow(0)
        self.assertTrue(move_category(widget, 1))
        self.assertEqual(category_order(widget), ["b", "a", "c", "other"])
        self.assertEqual(texts(widget), ["1. B", "2. A. one", "3. C", "4. Other"])
        self.assertEqual(widget.currentRow(), 1)
        self.assertEqual(tooltips(widget), ["b", "a", "c", "other"])

    def test_other_never_moves_and_nothing_swaps_with_it(self):
        from ui.widgets.category_order_list import category_order, move_category
        widget = self.make(["a", "b", "other"], {})
        widget.setCurrentRow(2)
        self.assertFalse(move_category(widget, -1))   # その他は動かさない
        widget.setCurrentRow(1)
        self.assertFalse(move_category(widget, 1))    # その他と入れ替えない
        widget.setCurrentRow(0)
        self.assertFalse(move_category(widget, -1))   # 先頭より前へは行かない
        widget.setCurrentRow(-1)
        self.assertFalse(move_category(widget, 1))    # 何も選んでいない
        self.assertEqual(category_order(widget), ["a", "b", "other"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class SettingsAndTab3ShowTheSameOrderTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        from core.config_manager import ConfigManager
        from core.dataset import DatasetModel
        from core.tag_dictionary import build_empty_dictionary_template
        from core.undo_stack import UndoStack
        from ui.views.preview_view import PreviewView
        from ui.views.settings_view import SettingsView
        self.dictionary_path = self.tmp / "dict.json"
        self.dictionary_path.write_text(
            json.dumps(build_empty_dictionary_template(), ensure_ascii=False), encoding="utf-8")
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.tag_dictionary_path = str(self.dictionary_path)
        self.config.tag_dictionary_mode = "json"
        self.settings = SettingsView(self.config)
        self.tab3 = PreviewView(DatasetModel(), UndoStack(), self.config)
        self.addCleanup(setattr, self, "settings", None)
        self.addCleanup(setattr, self, "tab3", None)
        for name in ("information", "warning", "critical"):
            patcher = mock.patch.object(QMessageBox, name, CallRecorder())
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_settings_tab_shows_numbered_labels_like_tab_3(self):
        self.tab3.refresh_category_order()
        settings_list = self.settings.dictionary_settings_tab.list_group_order
        self.assertEqual(texts(settings_list), texts(self.tab3.list_category_order))
        self.assertEqual(tooltips(settings_list), tooltips(self.tab3.list_category_order))
        self.assertEqual(texts(settings_list)[:3], ["1. 人数・被写体", "2. 外見(髪・目・顔・体)", "3. 衣装"])
        self.assertEqual(texts(settings_list)[-1], "8. その他")
        self.assertEqual(tooltips(settings_list)[0], "subject")

    def test_moving_in_the_settings_tab_renumbers(self):
        tab = self.settings.dictionary_settings_tab
        tab.list_group_order.setCurrentRow(0)
        tab._move_group_down()
        self.assertEqual(texts(tab.list_group_order)[:3], ["1. 外見(髪・目・顔・体)", "2. 人数・被写体", "3. 衣装"])
        self.assertEqual(tab.get_group_order()[:2], ["appearance", "subject"])
        # 保存した順が、タブ3にもそのまま出る
        self.settings.save_to_config()
        self.tab3.refresh_category_order()
        self.assertEqual(texts(self.tab3.list_category_order)[:2], texts(tab.list_group_order)[:2])

    def test_choosing_another_dictionary_shows_its_labels(self):
        from core.tag_dictionary import build_empty_dictionary_template
        other = build_empty_dictionary_template()
        other["category_order"] = ["scene", "subject", "other"]
        other["categories"]["scene"]["label"] = "Scene"
        other["categories"]["subject"]["label"] = "Subject"
        other["categories"]["other"]["label"] = "Other"
        other_path = self.tmp / "other.json"
        other_path.write_text(json.dumps(other, ensure_ascii=False), encoding="utf-8")
        tab = self.settings.dictionary_settings_tab
        with mock.patch("ui.views.dictionary_settings_view.QFileDialog.getOpenFileName",
                        CallRecorder((str(other_path), ""))):
            tab._browse_dictionary()
        # 保存する前でも、選んだ辞書のカテゴリ名で出す
        self.assertEqual(texts(tab.list_group_order), ["1. Scene", "2. Subject", "3. Other"])
        self.assertEqual(tab.get_group_order(), ["scene", "subject", "other"])

    def test_without_a_json_dictionary_the_built_in_names_are_shown(self):
        tab = self.settings.dictionary_settings_tab
        tab._clear_dictionary()
        self.assertEqual(texts(tab.list_group_order)[0], "1. 顔パーツ・髪")
        self.assertEqual(tooltips(tab.list_group_order)[0], "face_hair")
        self.assertEqual(texts(tab.list_group_order)[-1], "6. その他")

    def test_unreadable_dictionary_falls_back_to_the_ids_without_failing(self):
        broken = self.tmp / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        tab = self.settings.dictionary_settings_tab
        tab.dictionary_path_edit.setText(str(broken))
        tab._populate_group_order(["subject", "other"])
        self.assertEqual(tooltips(tab.list_group_order), ["subject", "other"])
        self.assertEqual(texts(tab.list_group_order)[1], "2. その他")  # 組み込みの名前がある分は、その名前


if __name__ == "__main__":
    unittest.main()
