"""設定画面の「重み除去の誤削除から除外」と「辞書設定」タブ。

- 「タグ自動整列・自動削除設定」タブで、重み除去の誤削除から除外するタグを編集・保存できる（初期値あり）。
- 問答無用の削除タグと両方に登録すると警告し、読み込み時には重み除去の誤削除から除外が優先される。
- JSON辞書の設定は「辞書設定」タブに移り、選び直すとカテゴリ順・厳密モード・ユーザーカスタム辞書も同じタブにあり、選び直すと合う（#29）。
PySide6 がない環境では飛ばす。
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
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class SettingsViewTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        from core.config_manager import ConfigManager
        from ui.views.settings_view import SettingsView
        self.config = ConfigManager(self.tmp / "config.json")
        self.view = SettingsView(self.config)
        self.addCleanup(setattr, self, "view", None)
        for name in ("information", "warning", "critical"):
            # MagicMock は、引数の親の部品を記録して持ち続ける（#41）
            patcher = mock.patch.object(QMessageBox, name, CallRecorder())
            patcher.start()
            self.addCleanup(patcher.stop)

    def tab_titles(self):
        from PySide6.QtWidgets import QTabWidget
        tabs = self.view.findChild(QTabWidget)
        return [tabs.tabText(index) for index in range(tabs.count())]

    def test_tabs_are_renamed_and_the_dictionary_settings_tab_has_both_dictionaries(self):
        titles = self.tab_titles()
        self.assertIn("🏷️ タグ自動整列・自動削除設定", titles)
        self.assertIn("📚 辞書設定", titles)
        self.assertNotIn("🔤 オートコンプリート辞書", titles)
        dictionary_tab = self.view.dictionary_settings_tab
        self.assertTrue(hasattr(dictionary_tab, "dictionary_path_edit"))
        self.assertTrue(hasattr(dictionary_tab, "autocomplete_csv_path_edit"))
        self.assertFalse(hasattr(self.view.sort_settings_tab, "dictionary_path_edit"))
        # 厳密モード・カテゴリ順・ユーザーカスタム辞書は辞書設定タブにあり、整列タブにはない（#29）
        for name in ("chk_strict_mode", "list_group_order", "custom_dictionary_box", "custom_tag_editor"):
            self.assertTrue(hasattr(dictionary_tab, name), name)
            self.assertFalse(hasattr(self.view.sort_settings_tab, name), name)

    def test_general_items_are_in_the_first_tab_not_fixed_below_the_tabs(self):
        from PySide6.QtWidgets import QTabWidget
        tabs = self.view.findChild(QTabWidget)
        self.assertEqual(self.tab_titles()[0], "🛠️ 全般")
        general = tabs.widget(0)
        for widget in (self.view.external_editor_path_edit, self.view.language_combo, self.view.chk_check_updates,
                       self.view.btn_clear_thumbnail_cache):
            self.assertTrue(general.isAncestorOf(widget))
        self.assertFalse(tabs.isAncestorOf(self.view.btn_save_config))   # 保存のボタンは、どのタブでも押せる

    def test_dictionary_tab_order_is_csv_then_json_then_category_settings(self):
        tab = self.view.dictionary_settings_tab
        tab.resize(900, 900)
        tab.show()
        tops = [
            widget.mapTo(tab, widget.rect().topLeft()).y()
            for widget in (
                tab.autocomplete_csv_path_edit, tab.dictionary_path_edit, tab.chk_strict_mode,
                tab.legacy_controls_splitter,
            )
        ]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(len(set(tops)), 4)

    def test_protected_tags_load_defaults_and_save(self):
        editor = self.view.sort_settings_tab.protected_tag_editor
        self.assertEqual(editor.get_tags(), self.config.protected_tags)
        self.assertIn(":3", editor.get_tags())
        editor.set_tags([":3", "my_tag"])
        self.view.save_to_config()
        saved = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["protected_tags"], [":3", "my_tag"])

    def test_warns_when_a_tag_is_also_an_always_delete_tag(self):
        self.view.editor_always.set_tags(["bow", "My_Tag"])
        self.view.sort_settings_tab.protected_tag_editor.set_tags(["my tag"])
        self.view._check_duplicates()
        self.assertFalse(self.view.warning_frame.isHidden())
        self.assertIn("My_Tag", self.view.lbl_warning.text())
        self.assertIn("重み除去の誤削除から除外", self.view.lbl_warning.text())
        self.view.sort_settings_tab.protected_tag_editor.set_tags([])
        self.view._check_duplicates()
        self.assertTrue(self.view.warning_frame.isHidden())

    def test_selecting_a_dictionary_updates_the_category_settings(self):
        from core.tag_dictionary import build_empty_dictionary_template
        path = self.tmp / "dict.json"
        path.write_text(json.dumps(build_empty_dictionary_template()), encoding="utf-8")
        sort_tab = self.view.dictionary_settings_tab
        self.assertTrue(sort_tab.custom_dictionary_box.isEnabled())
        self.assertFalse(sort_tab.chk_strict_mode.isEnabled())

        with mock.patch("ui.views.dictionary_settings_view.QFileDialog.getOpenFileName",
                        CallRecorder((str(path), ""))):
            self.view.dictionary_settings_tab._browse_dictionary()
        self.assertEqual(self.view.dictionary_settings_tab.dictionary_path(), str(path))
        self.assertFalse(sort_tab.custom_dictionary_box.isEnabled())  # JSON辞書があるときは無効
        self.assertTrue(sort_tab.chk_strict_mode.isEnabled())
        self.assertEqual(sort_tab.get_group_order()[-1], "other")

        self.view.save_to_config()
        self.assertEqual(self.config.tag_dictionary_path, str(path))
        self.assertEqual(self.config.tag_dictionary_mode, "json")

        self.view.dictionary_settings_tab._clear_dictionary()  # 解除すると従来の辞書に戻る
        self.assertTrue(sort_tab.custom_dictionary_box.isEnabled())
        self.assertFalse(sort_tab.chk_strict_mode.isEnabled())
        self.view.save_to_config()
        self.assertEqual(self.config.tag_dictionary_path, "")

    def test_reset_buttons_are_split_between_the_two_tabs(self):
        """整列タブのボタンは先頭固定数と個別位置だけ、辞書設定タブのボタンはカテゴリ順とカスタム辞書だけを戻す。"""
        sort_tab = self.view.sort_settings_tab
        dictionary_tab = self.view.dictionary_settings_tab
        sort_tab.spin_default_fixed.setValue(5)
        sort_tab.txt_fixed_positions.setPlainText("swimsuit = 5")
        dictionary_tab.custom_groups_data = {"attire": ["my_tag"]}
        dictionary_tab.list_group_order.setCurrentRow(0)
        dictionary_tab._move_group_down()
        from core.default_tag_dict import DEFAULT_GROUP_ORDER
        moved_order = dictionary_tab.get_group_order()
        self.assertNotEqual(moved_order, list(DEFAULT_GROUP_ORDER))

        with mock.patch.object(QMessageBox, "question", CallRecorder(QMessageBox.Yes)):
            sort_tab._reset_to_default()
        self.assertEqual(sort_tab.spin_default_fixed.value(), 1)
        self.assertEqual(sort_tab.txt_fixed_positions.toPlainText(), "")
        self.assertEqual(dictionary_tab.get_group_order(), moved_order)  # カテゴリ順は戻さない
        self.assertEqual(dictionary_tab.custom_groups_data, {"attire": ["my_tag"]})

        sort_tab.spin_default_fixed.setValue(5)
        with mock.patch.object(QMessageBox, "question", CallRecorder(QMessageBox.Yes)):
            dictionary_tab._reset_categories()
        self.assertEqual(dictionary_tab.get_group_order(), list(DEFAULT_GROUP_ORDER))
        self.assertEqual(dictionary_tab.custom_groups_data, {})
        self.assertEqual(sort_tab.spin_default_fixed.value(), 5)  # 先頭固定数は戻さない

    def test_category_settings_are_saved_from_the_dictionary_tab(self):
        dictionary_tab = self.view.dictionary_settings_tab
        dictionary_tab.list_group_order.setCurrentRow(0)
        dictionary_tab._move_group_down()
        order = dictionary_tab.get_group_order()
        dictionary_tab.custom_groups_data = {"attire": ["my_tag"]}
        self.view.save_to_config()
        self.assertEqual(self.config.tag_group_order, order)
        self.assertEqual(self.config.custom_tag_groups, {"attire": ["my_tag"]})


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class StripWeightsSettingTest(TempDirTestCase):
    """読み込み時の重み記号の除去を、設定でオン／オフできる（初期値はオン）。"""

    def setUp(self):
        super().setUp()
        from core.config_manager import ConfigManager
        self.config = ConfigManager(self.tmp / "config.json")
        for name in ("information", "warning", "critical"):
            patcher = mock.patch.object(QMessageBox, name, CallRecorder())
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings_view(self):
        from ui.views.settings_view import SettingsView
        view = SettingsView(self.config)
        self.addCleanup(setattr, self, "view", None)
        self.view = view
        return view

    def test_checkbox_is_on_by_default_and_saved(self):
        view = self.settings_view()
        box = view.sort_settings_tab.chk_strip_weights
        self.assertTrue(box.isChecked())
        self.assertIs(view.sort_settings_tab.strip_weights_enabled(), True)
        changed = []
        view.sort_settings_tab.changed.connect(lambda: changed.append(True))
        box.setChecked(False)
        self.assertEqual(changed, [True])  # 変えたことを画面に知らせる
        view.save_to_config()
        self.assertFalse(self.config.strip_weights_on_load)
        saved = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        self.assertIs(saved["ui_settings"]["strip_weights_on_load"], False)
        # 保存した設定が、次に画面を開いたときに出る
        from core.config_manager import ConfigManager
        self.config = ConfigManager(self.tmp / "config.json")
        reopened = self.settings_view()
        self.assertFalse(reopened.sort_settings_tab.chk_strip_weights.isChecked())
        reopened.sort_settings_tab.chk_strip_weights.setChecked(True)
        reopened.save_to_config()
        self.assertTrue(self.config.strip_weights_on_load)

    def test_loading_a_folder_strips_weights_only_when_the_setting_is_on(self):
        from ui.main_window import MainWindow
        folder = self.make_dataset_folder({"1.png": "(smile:1.2), :3, a:0.8"})
        for enabled, expected in ((True, ["smile", ":3", "a"]), (False, ["(smile:1.2)", ":3", "a:0.8"])):
            with self.subTest(strip_weights_on_load=enabled):
                self.config.strip_weights_on_load = enabled
                with mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json"):
                    window = MainWindow(self.config)
                window.dataset.load(str(folder))
                window._on_folder_loaded(str(folder))
                self.assertEqual(window.dataset.items[0].current_tags, expected)
                self.assertEqual(window.dataset.items[0].original_tags, ["(smile:1.2)", ":3", "a:0.8"])
                self.assertEqual(window.dataset.total_modified, 1 if enabled else 0)  # オフなら、読み込んだだけでは変更扱いにならない
                window = None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class LoadingKeepsProtectedTagsTest(TempDirTestCase):
    """読み込み時の自動整理で、重み除去の誤削除から除外したタグは、問答無用の削除タグにあっても消えない。"""

    def test_protected_tags_survive_loading_and_auto_clean(self):
        from core.config_manager import ConfigManager
        from core.dataset import DatasetModel
        from core.tag_cleaner import TagCleaner
        config = ConfigManager(self.tmp / "config.json")
        config.always_delete_tags = ["bow", ":3"]
        dataset = DatasetModel(str(self.make_dataset_folder({"1.png": "1girl, :3, bow, 0:00, (smile:1.2)"})))
        cleaner = TagCleaner(dataset)
        cleaner.strip_weighted_tags(config.protected_tags)
        cleaner.auto_clean(config.effective_always_delete_tags(), config.check_before_delete_tags)
        self.assertEqual(dataset.items[0].current_tags, ["1girl", ":3", "0:00", "smile"])


if __name__ == "__main__":
    unittest.main()
