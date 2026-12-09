"""exe にまとめた版のライセンス文書（Dev #1）。"""

import os
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import TempDirTestCase
from tools import collect_licenses

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])


class _Metadata(dict):
    def get_all(self, key):
        value = self.get(key, [])
        return value if isinstance(value, list) else [value]


class _Distribution:
    """インストールされたパッケージの代わり。files の中身は root の下に置く。"""

    def __init__(self, root: Path, name: str, version: str, files, license_expression="MIT"):
        self.root, self.version, self.files = root, version, list(files)
        self.metadata = _Metadata({"Name": name, "License-Expression": license_expression,
                                   "Project-URL": f"Home, https://example.invalid/{name}"})
        for relative in self.files:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text(f"{name}: {relative}", encoding="utf-8")

    def locate_file(self, relative):
        return self.root / relative


class CollectLicensesTest(TempDirTestCase):
    def collect(self, distributions):
        python = self.tmp / "python-license.txt"
        python.write_text("python license", encoding="utf-8")
        return collect_licenses.collect(self.tmp / "app", distributions, python, "3.13.0")

    def test_texts_of_python_qt_and_each_library_are_collected(self):
        site = self.tmp / "site"
        library = _Distribution(site, "demo", "1.2", ["demo-1.2.dist-info/licenses/LICENSE",
                                                      "demo-1.2.dist-info/METADATA", "demo/LICENSE_notes.py"])
        qt = _Distribution(site, "PySide6_Essentials", "6.12", ["pyside6_essentials-6.12.dist-info/licenses/Commercial.txt"],
                           "LGPL-3.0-only")
        folder = self.collect([library, qt])
        found = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())
        self.assertEqual(found, ["Python/LICENSE.txt", "Qt/GPL-3.0.txt", "Qt/LGPL-3.0.txt",
                                 "THIRD_PARTY_NOTICES.txt", "demo/LICENSE"])
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", (folder / "Qt/LGPL-3.0.txt").read_text(encoding="utf-8"))
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (folder / "Qt/GPL-3.0.txt").read_text(encoding="utf-8"))
        notices = (folder / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
        for expected in ("demo 1.2 — MIT — https://example.invalid/demo", "PySide6_Essentials 6.12 — LGPL-3.0-only",
                         "Python 3.13.0", "download.qt.io"):
            self.assertIn(expected, notices)

    def test_a_library_without_a_license_text_stops_the_build(self):
        library = _Distribution(self.tmp / "site", "bare", "1.0", ["bare-1.0.dist-info/METADATA"])
        with self.assertRaises(SystemExit) as stopped:
            self.collect([library])
        self.assertIn("bare", str(stopped.exception))

    def test_the_home_or_source_page_is_listed_rather_than_the_first_url(self):
        library = _Distribution(self.tmp / "site", "demo", "1.0", ["demo-1.0.dist-info/LICENSE"])
        library.metadata["Project-URL"] = ["Funding, https://example.invalid/sponsor",
                                           "Source, https://example.invalid/source"]
        notices = (self.collect([library]) / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
        self.assertIn("https://example.invalid/source", notices)
        self.assertNotIn("sponsor", notices)

    def test_modules_are_read_from_the_nuitka_report(self):
        report = self.tmp / "report.xml"
        report.write_text('<report><module name="openai.types"/><module name="openai"/><module name="core"/></report>',
                          encoding="utf-8")
        self.assertEqual(collect_licenses.report_module_names(report), {"openai", "core"})


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AboutDialogTest(unittest.TestCase):
    def test_the_packaged_app_says_where_the_license_texts_are(self):
        from ui.widgets import about_dialog
        for packaged in (False, True):
            with mock.patch.object(about_dialog, "is_packaged", return_value=packaged):
                dialog = about_dialog.AboutDialog()
            self.assertEqual("licenses" in dialog.third_party_view.toPlainText(), packaged)
            dialog = None


if __name__ == "__main__":
    unittest.main()
