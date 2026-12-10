"""アプリのアイコン（ウィンドウ・タスクバーと、exe にまとめた版）。"""

import os
import unittest
from pathlib import Path

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AppIconTest(unittest.TestCase):
    def test_the_icon_has_the_sizes_windows_uses(self):
        from ui.app_icon import icon_path
        sizes = {size.width() for size in QIcon(str(icon_path())).availableSizes()}
        self.assertLessEqual({16, 24, 32, 48, 256}, sizes)

    def test_the_icon_is_set_for_all_windows(self):
        from ui.app_icon import apply_app_icon
        self.addCleanup(APP.setWindowIcon, QIcon())
        apply_app_icon(APP)
        self.assertFalse(APP.windowIcon().isNull())

    def test_the_exe_is_built_with_the_icon(self):
        from tools import build_exe
        from ui.app_icon import icon_path
        command = build_exe.nuitka_command(Path("entry.py"), Path("work"))
        self.assertIn(f"--windows-icon-from-ico={icon_path()}", command)


if __name__ == "__main__":
    unittest.main()
