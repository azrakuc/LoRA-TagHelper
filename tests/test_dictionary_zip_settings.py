"""設定の「辞書設定」タブで、ZIP に入った JSON 辞書を選ぶ・マージする（v0.14.5）。画面は出さない。"""

import json
import os
import unittest
import zipfile
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.tag_dictionary import build_empty_dictionary_template
    from ui.views import dictionary_settings_view
    from ui.views.dictionary_settings_view import DictionarySettingsWidget

OPEN_FILE = "ui.views.dictionary_settings_view.QFileDialog.getOpenFileName"


def dictionary_text(tags, label=None):
    dictionary = build_empty_dictionary_template()
    dictionary["categories"]["appearance"]["tags"] = list(tags)
    if label:
        dictionary["categories"]["subject"]["label"] = label
    return json.dumps(dictionary, ensure_ascii=False)


class _AcceptingMergeDialog:
    """DictionaryMergeDialog の代わり（競合はなく、そのまま取り込む）。"""

    def __init__(self, existing, incoming, parent=None):
        self.incoming = incoming

    def exec(self):
        return QDialog.Accepted

    def selected_choices(self):
        return {}


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ZipDictionarySettingsTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.current = self.tmp / "current.json"
        self.current.write_text(dictionary_text(["long hair"]), encoding="utf-8")
        config = ConfigManager(self.tmp / "config.json")
        config.tag_dictionary_path = str(self.current)
        config.tag_dictionary_mode = "json"
        self.tab = DictionarySettingsWidget(config)
        self.tab.load_data()          # 設定画面と同じく、設定から今の辞書を読む
        self.addCleanup(setattr, self, "tab", None)
        self.dialogs = {}
        for name in ("information", "critical", "question"):
            self.dialogs[name] = CallRecorder(return_value=QMessageBox.Yes)
            patcher = mock.patch.object(QMessageBox, name, self.dialogs[name])
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_zip(self, name, members):
        path = self.tmp / name
        with zipfile.ZipFile(path, "w") as archive:
            for member, text in members.items():
                archive.writestr(member, text)
        return path

    def browse(self, path):
        with mock.patch(OPEN_FILE, CallRecorder(return_value=(str(path), ""))):
            self.tab._browse_dictionary()

    def test_choosing_a_zip_extracts_the_json_and_uses_it(self):
        path = self.make_zip("shared.zip", {"shared/tags.json": dictionary_text(["twintails"], label="Subject Z")})
        self.browse(path)
        extracted = self.tmp / "tags.json"
        self.assertTrue(extracted.is_file())
        self.assertEqual(self.tab.dictionary_path(), str(extracted))
        self.assertIn("1. Subject Z", [self.tab.list_group_order.item(i).text()
                                       for i in range(self.tab.list_group_order.count())])
        self.assertFalse(self.dialogs["question"].called)          # 同じ名前がなければ聞かない

    def test_existing_file_is_overwritten_only_after_asking(self):
        path = self.make_zip("again.zip", {"tags.json": dictionary_text(["twintails"])})
        existing = self.tmp / "tags.json"
        existing.write_text(dictionary_text(["edited"]), encoding="utf-8")
        self.dialogs["question"].return_value = QMessageBox.No
        self.browse(path)
        self.assertIn("edited", existing.read_text(encoding="utf-8"))   # やめたら変えない
        self.assertEqual(self.tab.dictionary_path(), str(self.current))
        self.dialogs["question"].return_value = QMessageBox.Yes
        self.browse(path)
        self.assertIn("twintails", existing.read_text(encoding="utf-8"))
        self.assertEqual(self.tab.dictionary_path(), str(existing))

    def test_a_zip_without_exactly_one_json_is_reported(self):
        path = self.make_zip("two.zip", {"a.json": "{}", "b.json": "{}"})
        self.browse(path)
        self.assertIn("2 個", self.dialogs["critical"].last_args[2])
        self.assertEqual(self.tab.dictionary_path(), str(self.current))     # 選んでいる辞書は変わらない

    def test_merge_accepts_a_zip(self):
        incoming = self.make_zip("incoming.zip", {"new.json": dictionary_text(["twintails"])})
        with mock.patch(OPEN_FILE, CallRecorder(return_value=(str(incoming), ""))), \
                mock.patch.object(dictionary_settings_view, "DictionaryMergeDialog", _AcceptingMergeDialog):
            self.tab._merge_dictionary()
        merged = json.loads(self.current.read_text(encoding="utf-8"))
        self.assertEqual(set(merged["categories"]["appearance"]["tags"]), {"long hair", "twintails"})
        self.assertFalse(self.dialogs["critical"].called)
        self.assertFalse((self.tmp / "new.json").exists())     # マージでは、ファイルを取り出さない


if __name__ == "__main__":
    unittest.main()
