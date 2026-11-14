"""「ヘルプ → LoRA-TagHelper について」で、著作権表示とライセンスが見られること。

PySide6 がない環境では飛ばす。
"""

import os
import re
import unittest
from pathlib import Path
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

ROOT = Path(__file__).resolve().parent.parent

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])
    from ui.widgets import about_dialog
    from ui.widgets.about_dialog import COPYRIGHT, AboutDialog, license_text


class LicenseFileTest(unittest.TestCase):
    def test_license_is_mit_with_copyright(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 azrakuc", text)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AboutDialogTest(unittest.TestCase):
    def test_shows_copyright_and_full_license(self):
        dialog = AboutDialog()
        self.addCleanup(dialog.deleteLater)
        self.assertIn(COPYRIGHT, dialog.copyright_label.text())
        self.assertIn("MIT License", dialog.copyright_label.text())
        self.assertEqual(dialog.license_view.toPlainText(), (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("PySide6", dialog.third_party_view.toPlainText())

    def test_falls_back_when_license_file_is_missing(self):
        with mock.patch.object(about_dialog, "LICENSE_PATH", ROOT / "no-such-LICENSE"):
            text = license_text()
        self.assertIn(COPYRIGHT, text)
        self.assertIn("MIT License", text)

    def test_third_party_list_matches_requirements(self):
        names = {
            re.split(r"[<>=!~\s]", line.strip(), maxsplit=1)[0].lower()
            for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        listed = {name.split()[0].lower() for name, _license, _use in about_dialog.THIRD_PARTY}
        self.assertEqual(listed, names)


if __name__ == "__main__":
    unittest.main()
