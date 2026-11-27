"""ツールチップの文字が読めること（暗い配色でも、ツールチップは白地に黒文字）。

Qt では、部品に setStyleSheet("color: ...") のように「対象を書かない」スタイルを付けると、
その部品（と子の部品）のツールチップにも効いてしまい、アプリ全体の QToolTip の指定より優先される。
例: 厳密モードのチェックボックスの説明が、白地に薄い灰色で読めなかった。
スタイルは必ず「QLabel { ... }」のように対象を書く。
"""

import ast
import os
import unittest
from pathlib import Path

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import TempDirTestCase

ROOT = Path(__file__).resolve().parent.parent
TOOLTIP_TEXT = "#18181b"
TOOLTIP_BACKGROUND = "#f4f4f5"


def _selectorless_stylesheets():
    """ui/ 以下で、対象（セレクタ）のない setStyleSheet("...") を (ファイル:行, 文字列) で返す。"""
    found = []
    for path in sorted((ROOT / "ui").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "setStyleSheet" and node.args):
                continue
            # 文字列そのもの、または「A if 条件 else B」の両方の文字列を調べる（f文字列や変数は対象外）
            arg = node.args[0]
            candidates = [arg.body, arg.orelse] if isinstance(arg, ast.IfExp) else [arg]
            for candidate in candidates:
                if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                    text = candidate.value.strip()
                    if text and "{" not in text:
                        found.append((f"{path.relative_to(ROOT)}:{node.lineno}", text))
    return found


class SelectorlessStylesheetTest(unittest.TestCase):
    def test_every_stylesheet_names_its_target(self):
        found = _selectorless_stylesheets()
        self.assertEqual(found, [], "対象のないスタイルはツールチップの色まで変えてしまいます。"
                                   "「QLabel { ... }」のように対象を書いてください")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TooltipColorTest(TempDirTestCase):
    """実際の部品で、表示されるツールチップの文字色と背景色を確かめる。"""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ui.style import DARK_STYLE
        cls.app = QApplication.instance() or QApplication([])
        cls._previous_style = cls.app.styleSheet()
        cls.app.setStyleSheet(DARK_STYLE)

    @classmethod
    def tearDownClass(cls):
        cls.app.setStyleSheet(cls._previous_style)

    def tearDown(self):
        # 一覧のサムネイルは別のスレッドで読む。読み終える前に、仮のフォルダを消したり、プロセスを終えたりしない
        from ui.thumbnails import get_thumbnail_loader
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def tooltip_colors(self, widget):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QToolTip
        QToolTip.showText(QPoint(10, 10), "tooltip", widget)
        try:
            for top in self.app.topLevelWidgets():
                if top.metaObject().className() == "QTipLabel" and top.isVisible():
                    top.ensurePolished()
                    palette = top.palette()
                    return palette.color(QPalette.WindowText).name(), palette.color(QPalette.Window).name()
        finally:
            QToolTip.hideText()
        self.fail("ツールチップが表示されませんでした")

    def test_strict_mode_checkbox(self):
        from core.config_manager import ConfigManager
        from ui.views.dictionary_settings_view import DictionarySettingsWidget
        widget = DictionarySettingsWidget(ConfigManager(self.tmp / "config.json"))
        widget.show()
        self.assertEqual(self.tooltip_colors(widget.chk_strict_mode), (TOOLTIP_TEXT, TOOLTIP_BACKGROUND))

    def test_thumbnail_cards_inside_the_dark_grid(self):
        from core.dataset import ImageItem
        from ui.widgets.thumbnail_grid import ThumbnailGrid
        image = self.tmp / "a.png"
        image.write_bytes(b"")
        grid = ThumbnailGrid()
        grid.show()
        grid.set_items([ImageItem(image)])
        self.app.processEvents()
        card = grid.cards[0]
        for widget in (card, card.name_label, card.btn_zoom):
            self.assertEqual(self.tooltip_colors(widget), (TOOLTIP_TEXT, TOOLTIP_BACKGROUND))


if __name__ == "__main__":
    unittest.main()
