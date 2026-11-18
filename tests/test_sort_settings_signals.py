"""並び順の設定画面の通知（changed）。

「デフォルト先頭固定タグ数」の数値欄の valueChanged（int 付き）を、値を持たない changed.emit に直接つないで
いたため、値を変えるたびに「TypeError: changed() only accepts 0 argument(s), 1 given!」が表示されていた。
PySide6 はこのエラーを例外にせず表示するだけなので、表示（stderr）が空であることも確かめる。
PySide6 がない環境では飛ばす。
"""

import contextlib
import io
import os
import unittest

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import TempDirTestCase


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FixedCountSpinBoxSignalTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from core.config_manager import ConfigManager
        from ui.views.sort_settings_view import TagSortSettingsWidget
        self.widget = TagSortSettingsWidget(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "widget", None)

    def test_changing_the_value_emits_changed_without_errors(self):
        received = []

        def on_changed():
            received.append(True)

        self.widget.changed.connect(on_changed)
        spin = self.widget.spin_default_fixed
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            spin.setValue(spin.value() + 2)
            spin.setValue(spin.value() - 1)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(len(received), 2)


if __name__ == "__main__":
    unittest.main()
