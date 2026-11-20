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

    def test_english_has_no_japanese(self):
        for translated in load_messages("en").values():
            self.assertIsNone(JAPANESE.search(translated), translated)

    def test_dialog_texts_go_through_tr(self):
        # レビュー #22: ダイアログ（QMessageBox など）は開いたときに作られるので、画面の部品を調べるテストでは
        # 見つからない。コードを見て、QMessageBox に渡す日本語の文字列が tr() を通っていることを確かめる
        import ast

        from tools.update_locales import source_files

        def has_japanese(node):
            return any(isinstance(sub, ast.Constant) and isinstance(sub.value, str) and JAPANESE.search(sub.value)
                       for sub in ast.walk(node))

        def is_tr_call(node):
            return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "N_")

        def literal_outside_tr(node):
            """node の中に、tr() / N_() の外にある日本語の文字列があるか（tr(...) の中は見ない）。"""
            if is_tr_call(node):
                return False
            if isinstance(node, ast.Constant):
                return isinstance(node.value, str) and bool(JAPANESE.search(node.value))
            return any(literal_outside_tr(child) for child in ast.iter_child_nodes(node))

        problems, checked = [], 0
        for path in source_files():
            if "ui" not in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and ast.unparse(node.func.value) in ("QMessageBox", "QInputDialog", "QFileDialog")):
                    continue
                checked += 1
                for argument in list(node.args) + [keyword.value for keyword in node.keywords]:
                    if has_japanese(argument) and literal_outside_tr(argument):
                        problems.append(f"{path.name}:{node.lineno}: {ast.unparse(argument)[:60]}")
        self.assertGreater(checked, 50)
        self.assertEqual(problems, [])

    def test_no_stray_accelerators_in_menus_tabs_and_buttons(self):
        # メニュー・タブ・ボタンなどでは「&」がショートカットの印になる。文字の & は && と書く。
        # ツールチップやメッセージでは & はそのまま出るので対象外
        import ast

        from tools.update_locales import source_files

        mnemonic_calls = {"QAction", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QToolButton",
                          "addTab", "insertTab", "setTabText", "addMenu"}
        english = load_messages("en")
        checked = 0
        for path in source_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name not in mnemonic_calls:
                    continue
                for arg in node.args:
                    if (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id == "tr"
                            and arg.args and isinstance(arg.args[0], ast.Constant)):
                        translated = english.get(arg.args[0].value, "")
                        checked += 1
                        self.assertIsNone(re.search(r"(?<!&)&(?![&\w])", translated),
                                          f"{path.name}:{node.lineno}: {translated!r}")
        self.assertGreater(checked, 20)


class CoreMessagesTest(unittest.TestCase):
    """段階 4: core から画面に出るメッセージも英語になる。識別子の値は言語で変わらない。"""

    def tearDown(self):
        set_language("ja")

    def test_core_messages_follow_the_language(self):
        from core.ai_assist.llm.usage import QuotaError, UsageTracker
        from core.tag_cleaner import CheckTagSummary
        from core.tag_sorter import parse_fixed_tag_positions

        def messages():
            summary = CheckTagSummary("hat")
            summary.action = "delete_all"
            with tempfile.TemporaryDirectory() as tmp:
                tracker = UsageTracker(Path(tmp) / "usage.json", rpd=1)
                tracker.record(None)
                with self.assertRaises(QuotaError) as quota:
                    tracker.check()
            with self.assertRaises(ValueError) as position:
                parse_fixed_tag_positions("hat")
            return summary.status_display, str(quota.exception), str(position.exception)

        self.assertEqual(messages(), ("全削除", "本日のリクエスト上限（1回）に達しました",
                                      "1行目: 'タグ名 = 位置' の形式で入力してください"))
        set_language("en")
        self.assertEqual(messages(), ("Delete all", "Today's request limit (1) has been reached",
                                      "Line 1: use the form 'tag = position'"))

    def test_identifiers_do_not_change_but_their_display_does(self):
        from core.backup_manager import PHASE_BACKUP
        from core.dataset import PHASE_LOAD_IMAGES
        from core.default_tag_dict import DEFAULT_TAG_GROUPS
        from core.tag_dictionary import build_category_labels

        set_language("en")
        # 値（処理の中で比べる識別子）は日本語のまま。表示するときに訳す
        self.assertEqual(PHASE_BACKUP, "バックアップ")
        self.assertEqual(tr(PHASE_BACKUP), "Backing up")
        self.assertEqual(tr(PHASE_LOAD_IMAGES), "Checking images and creating missing txt files")
        self.assertEqual(dict((gid, label) for gid, label, _ in DEFAULT_TAG_GROUPS)["expression"], "表情・視線")
        self.assertEqual(build_category_labels(None)["expression"], "Expression & gaze")
        # 利用者の JSON 辞書のカテゴリ名はデータなので、そのまま出す
        self.assertEqual(build_category_labels({"categories": {"expression": {"label": "表情"}}})["expression"], "表情")

    def test_new_dictionary_template_is_written_in_the_language_it_is_created_in(self):
        # 新しい辞書のひな形のラベルは、作るときの表示言語で書く（英語の利用者は、英語の辞書を作れる）。
        # カテゴリ・サブカテゴリのIDと構造は、言語で変わらない。作ったあとの辞書は、言語を変えても変わらない
        import copy
        from core.tag_dictionary import DEFAULT_CATEGORY_TEMPLATE, build_empty_dictionary_template

        japanese = build_empty_dictionary_template()
        self.assertEqual(japanese["categories"]["subject"]["label"], "人数・被写体")
        set_language("en")
        english = build_empty_dictionary_template()
        self.assertEqual(english["categories"]["subject"]["label"], "People & subject")
        self.assertEqual(english["categories"]["attire"]["label"], "Attire")
        self.assertEqual(english["categories"]["attire"]["subcategories"]["footwear"]["label"], "Footwear")
        self.assertEqual(english["categories"]["other"]["label"], "Other")
        self.assertNotEqual(english["categories"]["subject"]["label"], japanese["categories"]["subject"]["label"])

        def structure(dictionary):
            return {
                category_id: (sorted(category), list(category.get("subcategories", {})))
                for category_id, category in dictionary["categories"].items()
            }
        self.assertEqual(structure(english), structure(japanese))
        self.assertEqual(english["category_order"], japanese["category_order"])

        saved = copy.deepcopy(english)
        set_language("ja")
        self.assertEqual(english, saved)  # 作ったあとの辞書は、表示言語を変えても書き換わらない
        # すべてのラベルに英訳がある（日本語のまま英語の辞書に入らない）
        set_language("en")
        template = build_empty_dictionary_template()
        labels = [category["label"] for category in template["categories"].values()]
        labels += [sub["label"] for category in template["categories"].values()
                   for sub in category.get("subcategories", {}).values()]
        self.assertEqual([label for label in labels if any(ord(char) > 0x2FFF for char in label)], [])
        self.assertEqual(len(DEFAULT_CATEGORY_TEMPLATE), len(template["categories"]))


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

    def test_no_japanese_left_in_any_tab(self):
        # 段階 3: 英語で全タブを開き、画面の部品に日本語が残っていないこと
        from PySide6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget,
                                       QPlainTextEdit, QTableWidget, QTabWidget, QTextEdit, QWidget)

        window = self._window("en")
        for index in range(window.tabs.count()):
            window.tabs.setCurrentIndex(index)
            self.app.processEvents()

        # このテストの設定には JSON 辞書がないので、カテゴリ名は組み込み辞書のもの（訳される）。
        # 利用者の JSON 辞書のカテゴリ名はデータなので、実際の画面ではそのまま出る
        allowed_texts = {"日本語"}  # 言語の名前は、その言語自身の呼び方で出す

        def owner(widget):
            while widget is not None and not type(widget).__module__.startswith("ui."):
                widget = widget.parentWidget()
            return type(widget).__name__ if widget is not None else "?"

        left = []

        def check(widget, kind, text):
            if text and JAPANESE.search(text) and text not in allowed_texts:
                left.append(f"{owner(widget)} {kind}: {text[:60]!r}")

        for widget in window.findChildren(QWidget):
            check(widget, "tooltip", widget.toolTip())
            if isinstance(widget, QLabel):
                check(widget, "label", widget.text())
            if isinstance(widget, QAbstractButton):
                check(widget, "button", widget.text())
            if isinstance(widget, QGroupBox):
                check(widget, "group", widget.title())
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                check(widget, "placeholder", widget.placeholderText())
            if isinstance(widget, QTabWidget):
                for i in range(widget.count()):
                    check(widget, "tab", widget.tabText(i))
            if isinstance(widget, QComboBox):
                for i in range(widget.count()):
                    check(widget, "combo", widget.itemText(i))
            if isinstance(widget, QTableWidget):
                for i in range(widget.columnCount()):
                    header = widget.horizontalHeaderItem(i)
                    check(widget, "header", header.text() if header else "")
            if isinstance(widget, QListWidget):
                for i in range(widget.count()):
                    check(widget, "list", widget.item(i).text())
        self.assertEqual(left, [])

    def test_about_dialog_in_english(self):
        from ui.widgets.about_dialog import AboutDialog

        self._window("en")
        dialog = AboutDialog()
        self.assertEqual(dialog.windowTitle(), "About LoRA-TagHelper")
        self.assertIn("Released under the MIT License.", dialog.copyright_label.text())
        self.assertIsNone(JAPANESE.search(dialog.third_party_view.toPlainText()))



class TrCallArgumentsTest(unittest.TestCase):
    def test_no_tr_call_passes_a_value_named_text(self):
        # tr(text, **values) の1つ目の引数名と同じ名前で値を渡すと TypeError になる（接続テストで起きた）
        import ast
        root = Path(__file__).resolve().parent.parent
        bad = []
        for path in list((root / "ui").rglob("*.py")) + list((root / "core").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr"                         and any(keyword.arg == "text" for keyword in node.keywords):
                    bad.append(f"{path.relative_to(root)}:{node.lineno}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
