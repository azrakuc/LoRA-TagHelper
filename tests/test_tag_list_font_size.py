"""タグを 1 行に 1 つずつ並べる一覧の文字の大きさ（設定の「全般」で変える。#8）。

対象の一覧には目印（プロパティ ``tagList``）を付け、アプリ全体のスタイルの規則で大きさを決める。
ボタン・入力欄・キャプションの文の欄・表の見出しなど、ほかの部品は変えない。
"""

import gc
import json
import os
import unittest
import weakref
from pathlib import Path
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
except ImportError:
    HAS_QT = False
else:
    HAS_QT = True

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import (
        QApplication, QLabel, QListWidget, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTreeWidget,
    )

    APP = QApplication.instance() or QApplication([])
    from core.config_manager import (
        TAG_LIST_FONT_SIZE_DEFAULT, TAG_LIST_FONT_SIZE_MAX, TAG_LIST_FONT_SIZE_MIN, ConfigManager,
    )
    from ui.widgets import translation_ui
    from ui.style import (
        DARK_STYLE, apply_tag_list_font_size, build_style, mark_tag_list, tag_list_font_size, tag_list_row_height,
    )

# 今の表の行の高さ（標準の大きさでは、これまでと同じにする）
STANDARD_ROW_HEIGHT = 30


class _StyleTestBase(TempDirTestCase):
    """アプリ全体のスタイルを変えるので、テストのあとで元に戻す。"""

    def setUp(self):
        super().setUp()
        original = APP.styleSheet()
        APP.setStyleSheet(DARK_STYLE)
        apply_tag_list_font_size(TAG_LIST_FONT_SIZE_DEFAULT)
        self.addCleanup(APP.setStyleSheet, original)
        self.addCleanup(apply_tag_list_font_size, TAG_LIST_FONT_SIZE_DEFAULT)

    @staticmethod
    def pixel_size(widget) -> int:
        widget.ensurePolished()
        return widget.font().pixelSize()

    @staticmethod
    def table_with_rows(marked=True, rows=3):
        table = QTableWidget(rows, 2)
        table.setHorizontalHeaderLabels(["タグ", "訳"])
        for row in range(rows):
            for column in range(2):
                table.setItem(row, column, QTableWidgetItem(f"tag_{row}{column}"))
        if marked:
            mark_tag_list(table)
        return table


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagListStyleTest(_StyleTestBase):
    def test_style_has_a_rule_for_marked_lists_only(self):
        style = build_style(18)
        self.assertIn('QAbstractItemView[tagList="true"]', style)
        self.assertIn("font-size: 18px", style.split('QAbstractItemView[tagList="true"]')[1])
        self.assertTrue(style.startswith(DARK_STYLE))                   # 全体のスタイルは、そのまま
        self.assertIn("font-size: 13px", build_style().split('QAbstractItemView[tagList="true"]')[1])

    def test_sizes_outside_the_range_are_pulled_into_it(self):
        self.assertIn("font-size: 24px", build_style(99).split('QAbstractItemView[tagList="true"]')[1])
        self.assertIn("font-size: 10px", build_style(1).split('QAbstractItemView[tagList="true"]')[1])
        self.assertEqual(apply_tag_list_font_size(99), TAG_LIST_FONT_SIZE_MAX)
        self.assertEqual(tag_list_font_size(), TAG_LIST_FONT_SIZE_MAX)
        self.assertEqual(apply_tag_list_font_size(1), TAG_LIST_FONT_SIZE_MIN)
        self.assertEqual(apply_tag_list_font_size("x"), TAG_LIST_FONT_SIZE_DEFAULT)    # 数でなければ標準

    def test_only_the_marked_lists_change_size(self):
        marked_table, marked_tree = self.table_with_rows(), QTreeWidget()
        marked_list, plain_table, plain_list = QListWidget(), self.table_with_rows(marked=False), QListWidget()
        for view in (marked_tree, marked_list):
            mark_tag_list(view)
        button, label = QPushButton("ボタン"), QLabel("ラベル")
        tagged, others_ = (marked_table, marked_tree, marked_list), (plain_table, plain_list, button, label)

        def sizes():
            return [self.pixel_size(widget) for widget in tagged]

        def others():
            return [self.pixel_size(widget) for widget in others_]
        self.assertEqual((sizes(), others()), ([13] * 3, [13] * 4))
        apply_tag_list_font_size(20)
        self.assertEqual(sizes(), [20] * 3)
        self.assertEqual(others(), [13] * 4)                                   # ほかの部品は変えない
        self.assertEqual(self.pixel_size(marked_table.horizontalHeader()), 13)   # 表の見出しも変えない
        apply_tag_list_font_size(TAG_LIST_FONT_SIZE_DEFAULT)
        self.assertEqual((sizes(), others()), ([13] * 3, [13] * 4))

    def test_a_list_made_after_the_change_starts_at_the_current_size(self):
        apply_tag_list_font_size(17)
        late = QListWidget()
        mark_tag_list(late)
        self.assertEqual(self.pixel_size(late), 17)

    def test_marking_is_a_property_and_can_be_checked(self):
        view = QListWidget()
        self.assertIsNot(view.property("tagList"), True)
        mark_tag_list(view)
        self.assertIs(view.property("tagList"), True)

    def test_the_standard_size_keeps_the_old_row_height_of_tables(self):
        table = self.table_with_rows()
        self.assertEqual(table.verticalHeader().defaultSectionSize(), STANDARD_ROW_HEIGHT)
        self.assertEqual(tag_list_row_height(table), STANDARD_ROW_HEIGHT)

    def test_table_rows_grow_with_the_size_and_are_not_clipped(self):
        table = self.table_with_rows()
        heights = {}
        for size in (13, 18, 24):
            apply_tag_list_font_size(size)
            table.ensurePolished()
            heights[size] = table.verticalHeader().defaultSectionSize()
            self.assertEqual(table.rowHeight(1), heights[size])
            self.assertGreaterEqual(heights[size], table.sizeHintForRow(0), size)      # 文字の上下が切れない
        self.assertLess(heights[13], heights[24])
        apply_tag_list_font_size(TAG_LIST_FONT_SIZE_DEFAULT)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), STANDARD_ROW_HEIGHT)

    def test_a_table_made_at_a_large_size_gets_the_same_row_height_as_the_existing_one(self):
        existing = self.table_with_rows()
        apply_tag_list_font_size(22)
        existing.ensurePolished()
        late = self.table_with_rows()
        self.assertEqual(late.verticalHeader().defaultSectionSize(), existing.verticalHeader().defaultSectionSize())
        self.assertGreaterEqual(late.verticalHeader().defaultSectionSize(), late.sizeHintForRow(0))

    def test_tables_that_size_rows_by_their_contents_are_measured_again(self):
        # 画像比較の表: 付与画像の名前が複数行。行ごとに高さが違うので、大きさが変わったら測り直す
        table = QTableWidget(2, 1)
        for row in range(2):
            table.setItem(row, 0, QTableWidgetItem("a.png\nb.png\nc.png"))
        mark_tag_list(table, rows_by_contents=True)
        table.resizeRowsToContents()
        small = table.rowHeight(0)
        apply_tag_list_font_size(24)
        table.ensurePolished()
        self.assertGreater(table.rowHeight(0), small)
        self.assertGreaterEqual(table.rowHeight(1), table.sizeHintForRow(1))         # 3 行分の文字が切れない
        apply_tag_list_font_size(TAG_LIST_FONT_SIZE_DEFAULT)
        self.assertEqual(table.rowHeight(0), small)

    def test_unmarked_tables_keep_their_row_height(self):
        plain = self.table_with_rows(marked=False)
        apply_tag_list_font_size(24)
        self.assertEqual(plain.verticalHeader().defaultSectionSize(), STANDARD_ROW_HEIGHT)

    def test_changing_the_size_does_not_keep_the_lists_alive(self):
        # 目印を付けた部品を、スタイルの側が持たない（持つと、部品が消えなくなる。#23・#24）
        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            table = self.table_with_rows()
            tree = QTreeWidget()
            mark_tag_list(tree)
            refs = [weakref.ref(table), weakref.ref(tree)]
            apply_tag_list_font_size(18)
            table = tree = None
            self.assertEqual([ref() for ref in refs], [None, None])
        finally:
            if gc_was_enabled:
                gc.enable()

    def test_completion_popup_follows_the_size(self):
        from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
        edit = TagAutocompleteLineEdit()
        popup = edit._completer.popup()
        self.assertIs(popup.property("tagList"), True)
        apply_tag_list_font_size(19)
        self.assertEqual(self.pixel_size(popup), 19)
        edit = popup = None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagListsAreMarkedTest(_StyleTestBase):
    """対象の一覧（タグを 1 行に 1 つずつ並べるところ）だけに目印が付いている。"""

    def setUp(self):
        super().setUp()
        from ui.main_window import MainWindow
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = MainWindow(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "window", None)
        self.addCleanup(translation_ui.set_translator, None)       # MainWindow が登録したもの
        self.addCleanup(translation_ui.set_ai_service, None)

    def is_marked(self, view) -> bool:
        return view.property("tagList") is True

    def test_every_tag_list_is_marked(self):
        w = self.window
        views = {
            "タブ2 要チェックタグ（表）": w.tag_check_view.table_tags,
            "タブ2 不要タグ削除（表）": w.tag_check_view.remove_tab.table,
            "タブ2 不要タグ削除（削除の対象）": w.tag_check_view.remove_tab.target_list,
            "タブ4 タグ編集（中央）": w.tag_manager_view.editor_view.tree_tags,
            "タブ4 タグ編集（右）": w.tag_manager_view.editor_view.list_counts,
            "タブ5 削除履歴": w.history_view.table_history,
            "タブ5 タグ別まとめ": w.history_view.tree_summary,
            "タブ6 画像比較": w.tag_cleansing_view.compare_tab.compare_table,
            "タブ6 集計・確認": w.tag_cleansing_view.stats_tab.findings_table,
            "設定 問答無用の削除タグ": w.settings_view.editor_always.list_tags,
            "設定 要チェックタグ": w.settings_view.editor_check.list_tags,
            "設定 保護するタグ": w.settings_view.sort_settings_tab.protected_tag_editor.list_tags,
            "設定 ユーザーカスタム辞書のタグ": w.settings_view.dictionary_settings_tab.custom_tag_editor.list_tags,
        }
        ai_view = w.tag_cleansing_view.ai_view
        self.assertIsNotNone(ai_view)
        views["タブ6 AIタグ補完（候補）"] = ai_view.candidates
        views["タブ6 AIタグ補完（追加したタグ）"] = ai_view.added_list
        for name, view in views.items():
            self.assertTrue(self.is_marked(view), name)
        self.assertIs(w.tag_cleansing_view.compare_tab.compare_table.property("tagListRowsByContents"), True)

    def test_lists_that_are_not_tag_lists_are_not_marked(self):
        w = self.window
        others = {
            "タブ4 画像の一覧": w.tag_manager_view.editor_view.list_images,
            "タブ4 タグコピペ（元の画像）": w.tag_manager_view.copy_view.table_source,
            "タブ4 タグコピペ（貼り付け先）": w.tag_manager_view.copy_view.table_targets,
            "タブ4 タグコピペ（カテゴリ）": w.tag_manager_view.copy_view.list_categories,
            "タブ3 ファイル": w.preview_view.table_files,
            "タブ3 カテゴリの順": w.preview_view.list_category_order,
            "タブ5 プロジェクト": w.history_view.list_projects,
            "設定 カテゴリの順": w.settings_view.dictionary_settings_tab.list_group_order,
            "タブ6 AIタグ補完（画像）": w.tag_cleansing_view.ai_view.image_list,
        }
        for name, view in others.items():
            self.assertFalse(self.is_marked(view), name)

    def test_the_dictionary_dialogs_are_marked(self):
        from tests.test_dictionary_dialogs import _dictionary
        from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
        from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog
        tags = [f"tag{i}" for i in range(6)]
        path = Path(self.tmp / "dict.json")
        path.write_text(json.dumps(_dictionary(tags[:3], tags[3:])), encoding="utf-8")
        editor = DictionaryEditorDialog(str(path), tags)
        merge = DictionaryMergeDialog(_dictionary(tags[:3], tags[3:]), _dictionary(tags[3:], tags[:3]))
        self.assertTrue(self.is_marked(editor.table))
        self.assertTrue(self.is_marked(merge.table))
        self.assertGreater(merge.table.rowCount(), 0)
        apply_tag_list_font_size(24)
        merge.table.ensurePolished()
        for row in range(merge.table.rowCount()):            # 取り込みの画面の行の高さは、決め打ちにせず、文字の大きさに合わせる
            self.assertEqual(merge.table.rowHeight(row), tag_list_row_height(merge.table), row)
        self.assertGreater(merge.table.rowHeight(0), STANDARD_ROW_HEIGHT)
        editor = merge = None

    def test_changing_the_size_changes_every_marked_list_but_not_the_buttons(self):
        w = self.window
        apply_tag_list_font_size(21)
        for view in (w.tag_check_view.table_tags, w.tag_manager_view.editor_view.tree_tags,
                     w.tag_manager_view.editor_view.list_counts, w.history_view.tree_summary):
            self.assertEqual(self.pixel_size(view), 21)
        for widget in (w.tag_manager_view.editor_view.btn_remove, w.tag_manager_view.editor_view.edit_tag,
                       w.tag_manager_view.editor_view.list_images, w.tag_check_view.txt_item_caption):
            self.assertEqual(self.pixel_size(widget), 13)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class SettingsGeneralTabTest(_StyleTestBase):
    """設定の「全般」で大きさを決め、［💾 設定を保存］で反映する。"""

    def setUp(self):
        super().setUp()
        from ui.views.settings_view import SettingsView
        self.config = ConfigManager(self.tmp / "config.json")
        self.view = SettingsView(self.config)
        self.addCleanup(setattr, self, "view", None)
        for name in ("information", "warning", "critical"):
            patcher = mock.patch.object(QMessageBox, name, CallRecorder())
            patcher.start()
            self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))["ui_settings"]

    def test_the_spin_box_is_in_the_general_tab_with_the_allowed_range(self):
        from PySide6.QtWidgets import QTabWidget
        general = self.view.findChild(QTabWidget).widget(0)
        spin = self.view.spin_tag_list_font_size
        self.assertTrue(general.isAncestorOf(spin))
        self.assertEqual((spin.minimum(), spin.maximum(), spin.value()), (10, 24, 13))
        self.assertEqual(spin.suffix().strip(), "px")

    def test_it_shows_the_saved_value(self):
        from ui.views.settings_view import SettingsView
        self.config.tag_list_font_size = 18
        view = SettingsView(self.config)
        self.assertEqual(view.spin_tag_list_font_size.value(), 18)
        view = None

    def test_saving_stores_the_value_and_applies_it_without_a_restart(self):
        marked, plain = self.table_with_rows(), self.table_with_rows(marked=False)
        self.view.spin_tag_list_font_size.setValue(20)
        self.assertEqual(self.pixel_size(marked), 13)               # 保存するまでは変わらない
        self.view.save_to_config()
        self.assertEqual(self.saved()["tag_list_font_size"], 20)
        self.assertEqual(tag_list_font_size(), 20)
        self.assertEqual(self.pixel_size(marked), 20)
        self.assertEqual(self.pixel_size(plain), 13)
        self.assertGreaterEqual(marked.verticalHeader().defaultSectionSize(), marked.sizeHintForRow(0))
        self.view.spin_tag_list_font_size.setValue(13)               # 標準に戻す
        self.view.save_to_config()
        self.assertEqual((self.saved()["tag_list_font_size"], self.pixel_size(marked)), (13, 13))
        self.assertEqual(marked.verticalHeader().defaultSectionSize(), STANDARD_ROW_HEIGHT)

    def test_a_save_that_stops_on_an_error_does_not_apply_the_size(self):
        marked = self.table_with_rows()
        self.view.spin_tag_list_font_size.setValue(22)
        with mock.patch.object(self.view.sort_settings_tab, "validate_fixed_positions", return_value=False):
            self.view.save_to_config()
        self.assertEqual(self.config.tag_list_font_size, 13)        # 保存しない（設定も、画面も変えない）
        self.assertEqual(self.pixel_size(marked), 13)
        self.assertEqual(tag_list_font_size(), 13)


class StartupTest(unittest.TestCase):
    def test_the_app_starts_with_the_saved_size(self):
        source = (Path(__file__).resolve().parent.parent / "lora-taghelper.py").read_text(encoding="utf-8")
        self.assertIn("apply_tag_list_font_size(config_mgr.tag_list_font_size)", source)
        self.assertNotIn("app.setStyleSheet(DARK_STYLE)", source)      # 固定のスタイルのままにしない


if __name__ == "__main__":
    unittest.main()
