"""画面の多言語対応（Issue #15）: 翻訳の仕組み、翻訳ファイル、英語で起動したときの表示。"""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import i18n
from core.config_manager import ConfigManager
from core.i18n import normalize_language, resolve_language, set_language, tr

ROOT = Path(__file__).resolve().parent.parent
JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
PLACEHOLDER = re.compile(r"{(\w*)}")

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False


def load_messages(language):
    return json.loads((ROOT / "locales" / f"{language}.json").read_text(encoding="utf-8"))["messages"]


class TranslateTest(unittest.TestCase):
    def tearDown(self):
        set_language("ja")

    def test_japanese_returns_source_text(self):
        set_language("ja")
        self.assertEqual(tr("情報"), "情報")
        self.assertEqual(tr("全画像から合計 {count} 個の重複タグを整理しました。", count=3),
                         "全画像から合計 3 個の重複タグを整理しました。")

    def test_english_translates_and_formats(self):
        self.assertEqual(set_language("en"), "en")
        self.assertEqual(tr("情報"), "Information")
        self.assertEqual(tr("全画像から合計 {count} 個の重複タグを整理しました。", count=3),
                         "Removed 3 duplicate tags across all images.")

    def test_untranslated_text_falls_back_to_source(self):
        set_language("en")
        self.assertEqual(tr("まだ訳していない文 {n}", n=1), "まだ訳していない文 1")

    def test_broken_translation_does_not_raise(self):
        set_language("en")
        with mock.patch.dict(i18n._messages, {"件数 {count}": "Count {wrong}"}):
            with self.assertLogs("core.i18n", level="WARNING"):
                self.assertEqual(tr("件数 {count}", count=2), "件数 2")

    def test_missing_locale_file_keeps_japanese(self):
        with self.assertLogs("core.i18n", level="WARNING"):
            self.assertEqual(set_language("xx"), "ja")
        self.assertEqual(tr("情報"), "情報")

    def test_language_names_and_resolution(self):
        self.assertEqual(i18n.available_languages()[:2], ["ja", "en"])
        self.assertEqual(i18n.language_name("en"), "English")
        self.assertEqual(normalize_language("ja_JP"), "ja")
        self.assertEqual(normalize_language("Japanese_Japan.932"), "ja")
        self.assertEqual(normalize_language("en-US"), "en")
        self.assertEqual(resolve_language("auto", "ja_JP"), "ja")
        self.assertEqual(resolve_language("auto", "en_GB"), "en")
        self.assertEqual(resolve_language("auto", "fr_FR"), "en")  # 訳がない言語は英語
        self.assertEqual(resolve_language("ja", "en_US"), "ja")   # 設定が OS より優先
        self.assertEqual(resolve_language("xx", "ja_JP"), "ja")   # 知らない設定値は自動扱い


class LocaleFilesTest(unittest.TestCase):
    def test_locale_files_match_the_code(self):
        # tr() / N_() の文がすべて ja.json にあり、ほかの言語にも訳がある（訳し漏れの検出）
        from tools import update_locales

        with mock.patch("builtins.print") as printed:
            result = update_locales.main(["--check"])
        self.assertEqual(result, 0, [call.args for call in printed.call_args_list])

    def test_translations_keep_placeholders(self):
        source = load_messages("ja")
        for language in i18n.available_languages():
            if language == "ja":
                continue
            for text, translated in load_messages(language).items():
                if translated:
                    self.assertEqual(sorted(PLACEHOLDER.findall(translated)), sorted(PLACEHOLDER.findall(text)),
                                     f"{language}: {text!r}")
            self.assertEqual(set(load_messages(language)), set(source))

    def test_english_has_no_japanese_or_stray_accelerators(self):
        for text, translated in load_messages("en").items():
            self.assertIsNone(JAPANESE.search(translated), translated)
            # メニューやタブでは「&」がショートカットの印になる。文字の & は && と書く
            self.assertIsNone(re.search(r"(?<!&)&(?![&\w])", translated), translated)


class LanguageSettingTest(unittest.TestCase):
    def test_language_setting_defaults_to_auto_and_is_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            manager = ConfigManager(path)
            self.assertEqual(manager.language, "auto")
            manager.language = "en"
            manager.save()
            self.assertEqual(ConfigManager(path).language, "en")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["ui_settings"]["language"], "en")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class EnglishMainWindowTest(unittest.TestCase):
    """英語で起動すると、メニュー・タブ名・「について」画面が英語になる。"""

    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", Path(self.tmp.name) / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(set_language, "ja")

    def _window(self, language):
        from ui.i18n_setup import install_translations
        from ui.main_window import MainWindow

        from PySide6.QtCore import QLocale, QTranslator

        config = ConfigManager(Path(self.tmp.name) / "config.json")
        config.language = language
        before = set(self.app.findChildren(QTranslator))
        default_locale = QLocale()
        self.assertEqual(install_translations(self.app, config.language), language)

        def restore():
            # Qt の翻訳はアプリ全体に効くので、ほかのテストに残さない
            for translator in set(self.app.findChildren(QTranslator)) - before:
                self.app.removeTranslator(translator)
                translator.deleteLater()
            QLocale.setDefault(default_locale)

        self.addCleanup(restore)
        window = MainWindow(config)
        self.addCleanup(window.deleteLater)
        return window

    def _visible_texts(self, window):
        texts = [window.windowTitle()]
        for action in window.menuBar().actions():
            texts.append(action.text())
            texts.extend(item.text() for item in action.menu().actions() if not item.isSeparator())
        texts.extend(window.tabs.tabText(i) for i in range(window.tabs.count()))
        return texts

    def test_menus_and_tabs_in_english(self):
        window = self._window("en")
        texts = self._visible_texts(window)
        self.assertEqual([a.text() for a in window.menuBar().actions()], ["&File", "&Edit", "&Tools", "&Help"])
        self.assertIn("📋 3. Sort && save", texts)
        self.assertEqual([t for t in texts if JAPANESE.search(t)], [])

    def test_menus_and_tabs_in_japanese(self):
        window = self._window("ja")
        self.assertEqual([a.text() for a in window.menuBar().actions()],
                         ["ファイル (&F)", "編集 (&E)", "ツール (&T)", "ヘルプ (&H)"])

    def test_about_dialog_in_english(self):
        from ui.widgets.about_dialog import AboutDialog

        self._window("en")
        dialog = AboutDialog()
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "About LoRA-TagHelper")
        self.assertIn("Released under the MIT License.", dialog.copyright_label.text())
        self.assertIsNone(JAPANESE.search(dialog.third_party_view.toPlainText()))


if __name__ == "__main__":
    unittest.main()
