"""設定画面の「自動削除しないタグ」と「辞書設定」タブ。

- 「タグ自動整列・自動削除設定」タブで自動削除しないタグを編集・保存できる（初期値あり）。
- 問答無用の削除タグと両方に登録すると警告し、読み込み時には自動削除しないタグが優先される。
- JSON辞書の設定は「辞書設定」タブに移り、選び直すと整列タブのカテゴリ順と有効／無効が合う。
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

from tests.helpers import TempDirTestCase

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
            patcher = mock.patch.object(QMessageBox, name)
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
        self.assertIn("自動削除しないタグ", self.view.lbl_warning.text())
        self.view.sort_settings_tab.protected_tag_editor.set_tags([])
        self.view._check_duplicates()
        self.assertTrue(self.view.warning_frame.isHidden())

    def test_selecting_a_dictionary_updates_the_sort_tab(self):
        from core.tag_dictionary import build_empty_dictionary_template
        path = self.tmp / "dict.json"
        path.write_text(json.dumps(build_empty_dictionary_template()), encoding="utf-8")
        sort_tab = self.view.sort_settings_tab
        self.assertTrue(sort_tab.custom_dictionary_box.isEnabled())
        self.assertFalse(sort_tab.chk_strict_mode.isEnabled())

        with mock.patch("ui.views.dictionary_settings_view.QFileDialog.getOpenFileName",
                        return_value=(str(path), "")):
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


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class LoadingKeepsProtectedTagsTest(TempDirTestCase):
    """読み込み時の自動整理で、自動削除しないタグは問答無用の削除タグでも消えない。"""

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
