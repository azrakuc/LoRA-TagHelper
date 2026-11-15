"""Tests for tag translations in tab 2, the dictionary editor and the settings (Google Translate)."""

import json
import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import DUMMY_IMAGE_BYTES, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])
    from core.config_manager import ConfigManager
    from core.tag_dictionary import build_empty_dictionary_template
    from core.tag_suggester import TagSuggestion
    from core.tag_translation import GoogleTranslateSettings, GoogleTranslateStore, TagTranslator
    from ui.widgets import translation_ui


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TranslationUITestBase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.dictionary_path = self.tmp / "dict.json"
        dictionary = build_empty_dictionary_template()
        dictionary["translations"] = {"hat": "帽子（辞書）"}
        self.dictionary_path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.tag_dictionary_path = str(self.dictionary_path)
        self.config.tag_dictionary_mode = "json"
        self.sent = []

        def fake_google(texts, api_key):
            self.sent.append(list(texts))
            return [f"G:{t}" for t in texts]
        self.translator = TagTranslator(self.config, GoogleTranslateStore(self.tmp / "gt.json"), fake_google)
        self.translator.set_csv_entries([TagSuggestion("smile", "笑顔")])
        translation_ui.set_translator(self.translator)
        self.addCleanup(translation_ui.set_translator, None)
        self.dialogs = []
        self.answer = QMessageBox.Yes

        def fake_exec(box):
            self.dialogs.append((box.icon(), box.text(), box.standardButton(box.defaultButton())))
            return self.answer
        self.warnings = []
        self.infos = []
        for name, replacement in (("exec", fake_exec),
                                  ("warning", lambda *a, **k: self.warnings.append(a[2])),
                                  ("information", lambda *a, **k: self.infos.append(a[2])),
                                  ("critical", lambda *a, **k: self.infos.append(a[2]))):
            p = mock.patch.object(QMessageBox, name, replacement)
            p.start()
            self.addCleanup(p.stop)

    def enable_google(self, used=0, free_chars=1000):
        GoogleTranslateSettings(enabled=True, free_chars=free_chars, alert_percent=80).to_config(self.config.config)
        self.translator.store.usage.clear()
        if used:
            self.translator.store.add_usage(used)
        p = mock.patch("ui.widgets.translation_ui.get_google_api_key", return_value="KEY")
        p.start()
        self.addCleanup(p.stop)


class GoogleFlowTest(TranslationUITestBase):
    def test_disabled_by_default(self):
        self.assertFalse(translation_ui.translate_missing_with_google(None, ["zxzx"]))
        self.assertEqual(self.sent, [])
        button = translation_ui.make_google_button()
        self.assertFalse(button.isEnabled())

    def test_sends_only_untranslated_and_alerts_at_80_percent(self):
        self.enable_google(used=790)  # 1000文字中 790 → 送信後 80% 以上
        self.assertTrue(translation_ui.translate_missing_with_google(None, ["hat", "smile", "zxzx", "my_memo"]))
        self.assertEqual(self.sent, [["zxzx", "my memo"]])
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Question, QMessageBox.Yes))
        self.assertIn("790", text)
        self.assertEqual(len(self.warnings), 1)  # 80% に達したのでアラート
        self.assertIn("80.1", self.warnings[0])
        self.assertTrue(translation_ui.make_google_button().isEnabled())

    def test_no_alert_below_threshold(self):
        self.enable_google(used=0)
        translation_ui.translate_missing_with_google(None, ["zxzx"])
        self.assertEqual(self.warnings, [])

    def test_over_free_tier_warns_and_defaults_to_no(self):
        self.enable_google(used=998)
        self.answer = QMessageBox.No
        self.assertFalse(translation_ui.translate_missing_with_google(None, ["zxzx"]))
        icon, text, default = self.dialogs[-1]
        self.assertEqual((icon, default), (QMessageBox.Warning, QMessageBox.No))
        self.assertEqual(self.sent, [])


class TagCheckTableTest(TranslationUITestBase):
    def test_translation_column_and_edit_saves_to_dictionary(self):
        from core.dataset import DatasetModel
        from core.tag_cleaner import TagCleaner
        from core.undo_stack import UndoStack
        from ui.views.tag_check_view import TagCheckView

        data = self.tmp / "data"
        data.mkdir()
        (data / "a.png").write_bytes(DUMMY_IMAGE_BYTES)
        (data / "a.txt").write_text("hat, smile, zxzx", encoding="utf-8")
        dataset = DatasetModel(str(data))
        cleaner = TagCleaner(dataset)
        cleaner.update_summaries(["hat", "smile", "zxzx"])
        history = mock.Mock()
        view = TagCheckView(dataset, cleaner, UndoStack(), history, config_mgr=self.config)
        view.refresh_views()
        rows = {view.table_tags.item(r, 0).text(): view.table_tags.item(r, 1) for r in range(view.table_tags.rowCount())}
        self.assertEqual(rows["hat"].text(), "帽子（辞書）")
        self.assertEqual(rows["smile"].text(), "笑顔")
        self.assertEqual(rows["zxzx"].text(), "")
        self.assertTrue(rows["zxzx"].flags() & Qt.ItemIsEditable)
        self.assertFalse(view.table_tags.item(0, 0).flags() & Qt.ItemIsEditable)
        saved = []
        view.dictionary_saved.connect(lambda: saved.append(True))
        rows["zxzx"].setText("作業メモ")  # 手で入力
        APP.processEvents()
        data_json = json.loads(self.dictionary_path.read_text(encoding="utf-8"))
        self.assertEqual(data_json["translations"]["zxzx"], "作業メモ")
        self.assertEqual(saved, [True])
        # 削除用サブタブの表にも訳が出る
        view.remove_tab.refresh()
        remove_rows = {view.remove_tab.table.item(r, 0).data(Qt.UserRole): view.remove_tab.table.item(r, 1).text()
                       for r in range(view.remove_tab.table.rowCount())}
        self.assertEqual(remove_rows.get("zxzx"), "作業メモ")


class DictionaryEditorTest(TranslationUITestBase):
    def test_edit_and_google_fill_then_save(self):
        from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
        self.enable_google()
        dialog = DictionaryEditorDialog(str(self.dictionary_path), ["hat", "smile", "hinagishi nozomi", "zxzx"])
        cells = {dialog.table.item(r, 0).text(): r for r in range(dialog.table.rowCount())}
        self.assertEqual(dialog.table.item(cells["hat"], 1).text(), "帽子（辞書）")
        dialog.table.item(cells["hinagishi nozomi"], 1).setText("雛岸のぞみ")  # 手で入力した行は Google で上書きしない
        dialog._translate_with_google()
        self.assertEqual(self.sent, [["hinagishi nozomi", "zxzx"]])
        self.assertEqual(dialog.table.item(cells["zxzx"], 1).text(), "G:zxzx")
        self.assertEqual(dialog.table.item(cells["hinagishi nozomi"], 1).text(), "雛岸のぞみ")
        dialog._save()
        saved = json.loads(self.dictionary_path.read_text(encoding="utf-8"))["translations"]
        # 手で直した訳だけを辞書に入れる（Google の訳はキャッシュのまま）
        self.assertEqual(saved, {"hat": "帽子（辞書）", "hinagishi nozomi": "雛岸のぞみ"})


class SettingsWidgetTest(TranslationUITestBase):
    def test_load_apply_and_usage_display(self):
        from ui.views.translation_settings import TranslationSettingsWidget
        self.translator.store.add_usage(450)
        with mock.patch("ui.views.translation_settings.get_google_api_key", return_value=""), \
                mock.patch("ui.views.translation_settings.set_google_api_key") as set_key:
            GoogleTranslateSettings(enabled=False, free_chars=1000, alert_percent=80).to_config(self.config.config)
            widget = TranslationSettingsWidget()
            widget.load(self.config.config)
            self.assertIn("45.0", widget.usage_label.text())
            self.assertNotIn("⚠", widget.usage_label.text())
            widget.alert_percent.setValue(40)
            self.assertIn("⚠", widget.usage_label.text())
            widget.enabled.setChecked(True)
            widget.api_key.setText("NEWKEY")
            self.assertEqual(widget.apply(self.config.config), "")
        set_key.assert_called_once_with("NEWKEY")
        self.assertEqual(GoogleTranslateSettings.from_config(self.config.config),
                         GoogleTranslateSettings(enabled=True, free_chars=1000, alert_percent=40))


if __name__ == "__main__":
    unittest.main()
