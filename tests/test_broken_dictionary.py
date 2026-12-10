"""選んでいる JSON辞書が壊れていても起動でき、タグや辞書を書き換える操作は何も書き換えないこと。"""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.tag_suggester import TagSuggester
from tests.helpers import CallRecorder, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

# 壊れ方: JSON の書き間違い、文字コード違い、形の違い
BROKEN_CONTENTS = {
    "syntax": b"{ broken",
    "encoding": '{"categories": {}, "memo": "メモ"}'.encode("cp932"),
    "top level list": b"[1, 2]",
    "categories list": b'{"categories": [1], "category_order": []}',
    "category_order number": b'{"categories": {}, "category_order": 5}',
    "aliases list": b'{"categories": {}, "category_order": ["other"], "aliases": [1]}',
}
GOOD_DICTIONARY = {"category_order": ["hair", "other"], "categories": {"hair": {"label": "髪", "tags": ["long hair"]}}}


class BrokenDictionaryTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        # 手元に Danbooru タグ CSV があると、辞書を読まない道を通ってしまう（利用者には、ないのがふつう）
        patcher = mock.patch.object(TagSuggester, "default_csv_path", return_value=self.tmp / "missing.csv")
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self, content=BROKEN_CONTENTS["syntax"]):
        path = self.tmp / "dict.json"
        path.write_bytes(content)
        manager = ConfigManager(self.tmp / "config.json")
        manager.tag_dictionary_path = str(path)
        return manager


class BrokenDictionaryCoreTest(BrokenDictionaryTestCase):
    def test_display_values_fall_back_to_builtin(self):
        for name, content in BROKEN_CONTENTS.items():
            with self.subTest(name):
                manager = self.config(content)
                self.assertTrue(manager.tag_dictionary_error())
                self.assertEqual(manager.get_category_labels()["face_hair"], ConfigManager(
                    self.tmp / "none.json").get_category_labels()["face_hair"])
                self.assertEqual(manager.get_tag_dictionary_group_order(), list(DEFAULT_GROUP_ORDER))
                self.assertEqual(manager.get_sort_category_classifier()("long hair"), "face_hair")

    def test_suggestions_fall_back_to_builtin_without_the_csv(self):
        builtin = TagSuggester().entries
        odd_tags = {"tags not a list": b'{"categories": {"a": {"tags": 5}}}',
                    "tag not a string": b'{"categories": {"a": {"tags": [1]}}}'}
        for name, content in {**BROKEN_CONTENTS, **odd_tags}.items():
            with self.subTest(name):
                path = self.config(content).tag_dictionary_path
                self.assertEqual(TagSuggester(dictionary_path=path).entries, builtin)

    def test_no_error_without_dictionary_or_with_a_good_one(self):
        self.assertEqual(ConfigManager(self.tmp / "config.json").tag_dictionary_error(), "")
        self.assertEqual(self.config(json.dumps(GOOD_DICTIONARY).encode("utf-8")).tag_dictionary_error(), "")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class BrokenDictionaryWindowTest(BrokenDictionaryTestCase):
    def setUp(self):
        super().setUp()
        self.warning = CallRecorder()
        for target, value in (("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json"),
                              ("PySide6.QtWidgets.QMessageBox.warning", self.warning),
                              # ほかのダイアログが出ても、テストが止まらないようにする
                              ("PySide6.QtWidgets.QMessageBox.information", CallRecorder()),
                              ("PySide6.QtWidgets.QMessageBox.critical", CallRecorder())):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self, content=BROKEN_CONTENTS["syntax"]):
        from ui.main_window import MainWindow
        manager = self.config(content)
        manager.tag_dictionary_group_order = ["my", "order"]
        self.main = MainWindow(manager)
        self.addCleanup(setattr, self, "main", None)
        folder = self.make_dataset_folder({"a.png": "long hair, sitting", "b.png": "smile"})
        self.main.dataset.load(folder)
        self.main._on_folder_loaded(str(folder))
        return self.main

    def test_window_opens_and_every_tab_shows_the_dataset(self):
        for name, content in BROKEN_CONTENTS.items():
            with self.subTest(name):
                window = self.window(content)
                window.show()
                for index in range(window.tabs.count()):
                    window.tabs.setCurrentIndex(index)
                    APP.processEvents()
                window.tag_cleansing_view.stats_tab.refresh_findings()
                window.close()

    def test_dictionary_editors_do_not_open(self):
        window = self.window()
        opened = CallRecorder()
        cleansing = window.tag_cleansing_view
        for module in ("preview_view", "tag_check_view", "tag_cleansing_compare", "tag_cleansing_findings"):
            patcher = mock.patch(f"ui.views.{module}.DictionaryEditorDialog", opened)
            patcher.start()
            self.addCleanup(patcher.stop)
        window.preview_view._current_diff_item = window.dataset.items[0]
        window.preview_view._open_dictionary_editor()
        window.tag_check_view._open_other_category_editor()
        cleansing.compare_tab._edit_compared_tags_dictionary()
        with mock.patch.object(cleansing.stats_tab, "_finding_targets", CallRecorder(({"tag": "smile"}, []))):
            cleansing.stats_tab._edit_finding_dictionary()
        self.assertFalse(opened.called)
        self.assertEqual(len(self.warning.calls), 4)

    def test_category_order_is_not_overwritten(self):
        window = self.window()
        window.preview_view._save_category_order()
        window.preview_view._reset_category_order()
        self.assertEqual(window.config_mgr.tag_dictionary_group_order, ["my", "order"])
        self.assertTrue(self.warning.called)

    def test_translation_is_neither_saved_nor_sent_automatically(self):
        from ui.widgets import translation_ui
        window = self.window()
        self.assertFalse(translation_ui.save_translation(window, "smile", "笑顔"))
        self.assertTrue(self.warning.called)
        translator = SimpleNamespace(settings=SimpleNamespace(runs_automatically=True), config_mgr=window.config_mgr)
        send = CallRecorder(True)
        with mock.patch.object(translation_ui, "get_translator", CallRecorder(translator)):
            with mock.patch.object(translation_ui, "translate_missing", send):
                self.assertFalse(translation_ui.translate_automatically(None, ["smile"]))
        self.assertFalse(send.called)
        self.assertEqual((self.tmp / "dict.json").read_bytes(), BROKEN_CONTENTS["syntax"])

    def test_startup_warning_only_for_an_unreadable_dictionary(self):
        from ui.widgets.dictionary_warning import warn_unreadable_dictionary
        self.assertTrue(warn_unreadable_dictionary(None, self.config()))
        self.assertEqual(len(self.warning.calls), 1)
        self.assertFalse(warn_unreadable_dictionary(None, self.config(json.dumps(GOOD_DICTIONARY).encode("utf-8"))))
        self.assertEqual(len(self.warning.calls), 1)


if __name__ == "__main__":
    unittest.main()
