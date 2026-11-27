"""画面の部品が、参照を手放したら消えること（Issue #23）。

部品が、自分自身や親を、lambda・メソッド・属性で持つと、Qt 側（C++）がその参照を持つので、Python の
ガベージコレクションでは消せない循環になる。親のない部品（テストで作るもの）は、消えないままプロセスの
終了まで残り、終了時に Qt が落ちる（終了コードが 0 にならない）。アプリの中では親があるので目立たないが、
同じ形を持ち込まないように、ここで確かめる。PySide6 がない環境では飛ばす。
"""

import gc
import os
import unittest
import weakref
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])


def _is_freed(ref) -> bool:
    gc.collect()
    APP.processEvents()
    return ref() is None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WidgetLifetimeTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _config(self):
        from core.config_manager import ConfigManager
        return ConfigManager(self.tmp / "config.json")

    def test_main_window_is_freed(self):
        from ui.main_window import MainWindow
        window = MainWindow(self._config())
        ref = weakref.ref(window)
        del window
        self.assertTrue(_is_freed(ref), "MainWindow が消えません。lambda や属性で、自分自身を持っていないか確かめてください")

    def test_each_tab_is_freed_with_the_window(self):
        from ui.main_window import MainWindow
        window = MainWindow(self._config())
        refs = {name: weakref.ref(getattr(window, name)) for name in (
            "dataset_view", "tag_check_view", "preview_view", "tag_manager_view", "tag_set_equalizer_view",
            "tag_editor_view", "history_view", "tag_cleansing_view", "settings_view", "save_controller", "restore_controller", "events")}
        del window
        gc.collect()
        APP.processEvents()
        self.assertEqual([name for name, ref in refs.items() if ref() is not None], [])

    def test_tag_check_view_is_freed(self):
        from core.dataset import DatasetModel
        from core.history_manager import HistoryManager
        from core.tag_cleaner import TagCleaner
        from core.undo_stack import UndoStack
        from ui.views.tag_check_view import TagCheckView
        dataset = DatasetModel()
        view = TagCheckView(dataset, TagCleaner(dataset), UndoStack(), HistoryManager(self.tmp / "h.json"),
                            config_mgr=self._config())
        ref = weakref.ref(view)
        del view
        self.assertTrue(_is_freed(ref))

    def test_tag_manager_views_are_freed(self):
        # タブ4「タグマネージャー」と、その中のタグ編集（v0.15）。親なしで作っても、手放したら消える
        from core.dataset import DatasetModel
        from core.undo_stack import UndoStack
        from ui.views.tag_editor_view import TagEditorView
        from ui.views.tag_manager_view import TagManagerView
        widgets = [TagManagerView(DatasetModel(), UndoStack(), self._config()),
                   TagEditorView(DatasetModel(), UndoStack(), self._config())]
        refs = [weakref.ref(widget) for widget in widgets]
        del widgets
        self.assertTrue(all(_is_freed(ref) for ref in refs))

    def test_settings_tabs_are_freed(self):
        from ui.views.dictionary_settings_view import DictionarySettingsWidget
        from ui.views.settings_view import SettingsView
        from ui.views.sort_settings_view import TagSortSettingsWidget
        config = self._config()
        widgets = [SettingsView(config), TagSortSettingsWidget(config), DictionarySettingsWidget(config)]
        refs = [weakref.ref(widget) for widget in widgets]
        del widgets
        gc.collect()
        APP.processEvents()
        self.assertEqual([ref() for ref in refs], [None, None, None])

    def test_dialogs_are_freed(self):
        import json
        from core.tag_dictionary import build_empty_dictionary_template
        from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
        from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog
        path = self.tmp / "dict.json"
        path.write_text(json.dumps(build_empty_dictionary_template()), encoding="utf-8")
        template = build_empty_dictionary_template()
        editor = DictionaryEditorDialog(str(path), ["smile"])
        merge = DictionaryMergeDialog(template, template)
        refs = [weakref.ref(editor), weakref.ref(merge)]
        del editor, merge
        gc.collect()
        APP.processEvents()
        self.assertEqual([ref() for ref in refs], [None, None])

    def test_save_and_restore_controllers_find_their_window_through_the_parent(self):
        from ui.main_window import MainWindow
        window = MainWindow(self._config())
        self.assertIs(window.save_controller.window, window)
        self.assertIs(window.restore_controller.window, window)
        self.assertNotIn("window", vars(window.save_controller))
        self.assertNotIn("window", vars(window.restore_controller))


if __name__ == "__main__":
    unittest.main()
