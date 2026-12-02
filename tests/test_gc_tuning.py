"""ui/gc_tuning.py（読み込み後の gc.freeze）と、MainWindow の freeze_heap_after_load のテスト（v0.15 段階 6）。"""

import gc
import os
import weakref
import unittest
from unittest import mock

from tests.helpers import TempDirTestCase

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
    from ui.gc_tuning import freeze_long_lived_objects
    from ui.thumbnails import get_thumbnail_loader


class _Calls:
    """freeze_long_lived_objects の代わり: 呼ばれた回数を数える（部品を持たない）。"""

    def __init__(self):
        self.count = 0

    def __call__(self):
        self.count += 1


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FreezeLongLivedObjectsTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(gc.unfreeze)    # ほかのテストの回収に影響を残さない
        gc.unfreeze()

    def test_moves_objects_out_of_collection_and_is_repeatable(self):
        keep = [[i] for i in range(1000)]
        freeze_long_lived_objects()
        first = gc.get_freeze_count()
        self.assertGreater(first, 0)
        freeze_long_lived_objects()               # 続けて呼んでも、外したものが重ならない
        self.assertLessEqual(gc.get_freeze_count(), first + 50_000)
        self.assertGreaterEqual(gc.get_freeze_count(), first // 2)
        self.assertEqual(len(keep), 1000)

    def test_cycles_left_behind_are_collected_by_the_next_call(self):
        class Node:
            pass

        node = Node()
        node.me = node                             # 循環参照
        freeze_long_lived_objects()                # 循環のまま外される
        ref = weakref.ref(node)
        del node
        gc.collect()
        self.assertIsNotNone(ref())                # 外したものは、自動の回収では集まらない
        freeze_long_lived_objects()                # 次の呼び出しで、戻して回収する
        self.assertIsNone(ref())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MainWindowFreezeOptionTest(TempDirTestCase):
    def make_window(self, **kwargs):
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from ui.main_window import MainWindow
        window = MainWindow(ConfigManager(self.tmp / "config.json"), **kwargs)
        folder = str(self.make_dataset_folder({"a.png": "a, b"}))
        window.dataset.load(folder)
        return window, folder

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_default_does_not_freeze(self):
        calls = _Calls()
        window, folder = self.make_window()
        with mock.patch("ui.main_window.freeze_long_lived_objects", calls):
            window._on_folder_loaded(folder)
        self.assertEqual(calls.count, 0)

    def test_freezes_once_after_each_load_when_asked(self):
        calls = _Calls()
        window, folder = self.make_window(freeze_heap_after_load=True)
        with mock.patch("ui.main_window.freeze_long_lived_objects", calls):
            window._on_folder_loaded(folder)
            window._on_folder_loaded(folder)
        self.assertEqual(calls.count, 2)

    def test_the_app_entry_point_asks_for_it(self):
        source = (self.repo_root() / "lora-taghelper.py").read_text(encoding="utf-8")
        self.assertIn("MainWindow(config_mgr, freeze_heap_after_load=True)", source)

    @staticmethod
    def repo_root():
        from pathlib import Path
        return Path(__file__).resolve().parent.parent


if __name__ == "__main__":
    unittest.main()
