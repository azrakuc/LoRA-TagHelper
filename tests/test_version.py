"""バージョンの表示が食い違わないこと（core/version.py、README、開発状況の文書、「について」画面）。"""

import os
import re
import unittest
from pathlib import Path

from core.version import __version__

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

ROOT = Path(__file__).resolve().parent.parent
STATUS_PAGE = ROOT / "docs" / "DEVELOPMENT_STATUS.md"


class VersionConsistencyTest(unittest.TestCase):
    def test_version_format(self):
        # Git のタグは v<番号>。X.Y か X.Y.Z。開発中は末尾に .devN を付ける（例: 0.15.dev0）
        self.assertRegex(__version__, r"^\d+\.\d+(\.\d+)?(\.dev\d+)?$")

    def test_dev_build_flag_follows_the_version(self):
        from core.version import IS_DEV_BUILD

        self.assertEqual(IS_DEV_BUILD, ".dev" in __version__)

    def test_readme_shows_the_current_version_in_both_languages(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(rf"\*\*v{re.escape(__version__)}\*\*", readme)), 2,
                         "README の英語と日本語の両方に、現在のバージョンを書いてください")

    # docs/DEVELOPMENT_STATUS.md は個人のメモで GitHub には上げない（.gitignore）。ある環境でだけ確かめる。
    def test_status_page_shows_the_current_version(self):
        if not STATUS_PAGE.exists():
            self.skipTest("docs/DEVELOPMENT_STATUS.md はローカルだけのファイル")
        status = STATUS_PAGE.read_text(encoding="utf-8")
        self.assertIn(f"現在のバージョンは **v{__version__}**", status)

    def test_status_page_lists_every_version_once(self):
        if not STATUS_PAGE.exists():
            self.skipTest("docs/DEVELOPMENT_STATUS.md はローカルだけのファイル")
        status = STATUS_PAGE.read_text(encoding="utf-8")
        listed = re.findall(r"^\| (v\d+\.\d+(?:\.\d+)?) \|", status, flags=re.M)
        self.assertEqual(len(listed), len(set(listed)), listed)
        self.assertIn(f"v{__version__}", listed, "現在のバージョンを、バージョンの一覧に加えてください")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AboutVersionTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])
        self.addCleanup(self._back_to_japanese)

    @staticmethod
    def _back_to_japanese():
        from core.i18n import set_language

        set_language("ja")

    def test_about_dialog_shows_the_version_in_both_languages(self):
        from core.i18n import set_language
        from ui.widgets.about_dialog import AboutDialog

        for language, expected in (("ja", f"バージョン {__version__}"), ("en", f"Version {__version__}")):
            set_language(language)
            dialog = AboutDialog()
            self.assertEqual(dialog.version_label.text(), expected)


if __name__ == "__main__":
    unittest.main()
