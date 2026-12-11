"""
モダンなダークテーマスタイルシート (QSS)
"""

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QTableView

from core.app_paths import resource_dir
from core.config_manager import TAG_LIST_FONT_SIZE_DEFAULT, TAG_LIST_FONT_SIZE_MAX, TAG_LIST_FONT_SIZE_MIN

# 注意を引く色（重なった名前の欄、目立たせるタグ）
HIGHLIGHT_BORDER_COLOR = "#f59e0b"
HIGHLIGHT_TEXT_COLOR = "#fbbf24"

# タグセット作成の、親と子のまとまりの背景
GROUP_BACKGROUND_COLOR = "#303038"

# チェック印の画像（QSS の url() は区切りに / を使う）
_ICON_DIR = (resource_dir() / "ui" / "icons").as_posix()

DARK_STYLE = """
/* 全体基本スタイル */
QWidget {
    background-color: #18181b;
    color: #f4f4f5;
    font-family: 'Segoe UI', 'Meiryo', sans-serif;
    font-size: 13px;
    selection-background-color: #3b82f6;
    selection-color: #ffffff;
}

/* メインウィンドウとダイアログ */
QMainWindow, QDialog {
    background-color: #121215;
}

/* メニューバー */
QMenuBar {
    background-color: #18181b;
    border-bottom: 1px solid #27272a;
    padding: 2px 4px;
}
QMenuBar::item {
    background-color: transparent;
    padding: 6px 12px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #27272a;
    color: #60a5fa;
}
QMenu {
    background-color: #1e1e24;
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 16px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #3b82f6;
    color: #ffffff;
}
QMenu::item:disabled {
    background-color: transparent;
    color: #63636b;
}
QMenu::separator {
    height: 1px;
    background-color: #3f3f46;
    margin: 4px 8px;
}

/* タブバー */
QTabWidget::pane {
    border: 1px solid #27272a;
    background-color: #18181b;
    border-radius: 8px;
    margin-top: -1px;
}
QTabBar::tab {
    background-color: #202026;
    color: #a1a1aa;
    padding: 10px 20px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
    font-weight: 500;
}
QTabBar::tab:hover {
    background-color: #27272a;
    color: #f4f4f5;
}
QTabBar::tab:selected {
    background-color: #18181b;
    color: #3b82f6;
    border-top: 2px solid #3b82f6;
}

/* プッシュボタン */
QPushButton {
    background-color: #27272a;
    color: #f4f4f5;
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 7px 16px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #3f3f46;
    border-color: #52525b;
}
QPushButton:pressed {
    background-color: #18181b;
}
QPushButton:disabled {
    background-color: #202024;
    color: #71717a;
    border-color: #27272a;
}

/* アクションボタン：プライマリ（青） */
QPushButton#primaryBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: none;
    font-weight: bold;
}
QPushButton#primaryBtn:hover {
    background-color: #3b82f6;
}
QPushButton#primaryBtn:pressed {
    background-color: #1d4ed8;
}

/* アクションボタン：保存・成功（緑） */
QPushButton#successBtn {
    background-color: #059669;
    color: #ffffff;
    border: none;
    font-weight: bold;
}
QPushButton#successBtn:hover {
    background-color: #10b981;
}

/* アクションボタン：削除・危険（赤） */
QPushButton#dangerBtn {
    background-color: #dc2626;
    color: #ffffff;
    border: none;
    font-weight: bold;
}
QPushButton#dangerBtn:hover {
    background-color: #ef4444;
}

/* アクションボタン：警告（黄/橙） */
QPushButton#warningBtn {
    background-color: #d97706;
    color: #ffffff;
    border: none;
    font-weight: bold;
}
QPushButton#warningBtn:hover {
    background-color: #f59e0b;
}

/* 高コントラストのツールチップ */
QToolTip {
    background-color: #f4f4f5;
    color: #18181b;
    border: 1px solid #a1a1aa;
    border-radius: 4px;
    padding: 5px 8px;
}

/* 入力欄 */
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #121215;
    color: #f4f4f5;
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 6px 10px;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border-color: #3b82f6;
}

/* テーブル & リスト */
QTableWidget, QTableView, QListWidget, QListView {
    background-color: #141418;
    border: 1px solid #27272a;
    border-radius: 6px;
    gridline-color: #27272a;
    color: #e4e4e7;
    alternate-background-color: #1a1a20;
}
QTableWidget::item, QListWidget::item {
    padding: 6px;
    border-radius: 4px;
}
QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #2563eb;
    color: #ffffff;
}

/* ヘッダー */
QHeaderView::section {
    background-color: #202026;
    color: #d4d4d8;
    padding: 8px;
    border: none;
    border-right: 1px solid #27272a;
    border-bottom: 1px solid #27272a;
    font-weight: bold;
}

/* スプリッター */
QSplitter::handle {
    background-color: #27272a;
}
QSplitter::handle:hover {
    background-color: #3b82f6;
}

/* スクロールバー */
QScrollBar:vertical {
    border: none;
    background: #18181b;
    width: 10px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: #3f3f46;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #52525b;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    border: none;
    background: #18181b;
    height: 10px;
    margin: 0px;
}
QScrollBar::handle:horizontal {
    background: #3f3f46;
    min-width: 24px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background: #52525b;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* グループボックス */
QGroupBox {
    border: 1px solid #3f3f46;
    border-radius: 8px;
    margin-top: 1.2em;
    padding: 14px 10px 10px 10px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    padding: 0 6px;
    color: #60a5fa;
}

/* ラベル */
QLabel {
    color: #e4e4e7;
}

/* ラベルの役割（set_label_role で指定） */
QLabel[role="hint"] {
    color: #a1a1aa;
    font-size: 11px;
}
QLabel[role="muted"] {
    color: #a1a1aa;
}
QLabel[role="sectionTitle"] {
    font-weight: bold;
    font-size: 14px;
    color: #60a5fa;
}
QLabel[role="subTitle"] {
    font-weight: bold;
    color: #e4e4e7;
}

/* 検証結果などの状態表示（set_label_status で指定。未指定時は役割の色） */
QLabel[role="hint"][status="ok"] {
    color: #34d399;
}
QLabel[role="hint"][status="warning"] {
    color: #fbbf24;
}
QLabel[role="hint"][status="error"] {
    color: #f87171;
}

/* ステータスバー */
QStatusBar {
    background-color: #121215;
    border-top: 1px solid #27272a;
    color: #a1a1aa;
}

/* チェックボックスの四角（黒い背景でも見えるよう、明るい枠にする。チェック時は青で塗る）
   対象: チェックボックス、チェックできるグループ、一覧・ツリー・表のチェック欄 */
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator {
    width: 14px;
    height: 14px;
    border: 1px solid #d4d4d8;
    border-radius: 3px;
    background-color: #09090b;
}
QCheckBox::indicator:hover, QGroupBox::indicator:hover, QAbstractItemView::indicator:hover {
    border-color: #60a5fa;
}
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked {
    border-color: #60a5fa;
    background-color: #2563eb;
    image: url(@ICONS@/check.svg);
}
QCheckBox::indicator:indeterminate, QAbstractItemView::indicator:indeterminate {
    border-color: #60a5fa;
    background-color: #2563eb;
    image: url(@ICONS@/partial.svg);
}
QCheckBox::indicator:disabled, QGroupBox::indicator:disabled {
    border-color: #52525b;
    background-color: #202024;
}
QCheckBox::indicator:checked:disabled, QGroupBox::indicator:checked:disabled {
    background-color: #3f3f46;
}
""".replace("@ICONS@", _ICON_DIR)

# ---- タグの一覧の文字の大きさ（#8） ----
# タグを 1 行に 1 つずつ並べる一覧には、目印（プロパティ tagList）を付ける。大きさは、目印のある一覧だけに効く
# アプリ全体のスタイルの規則で決める（ボタン・入力欄・キャプションの文の欄・表の見出しは変えない）。
# 大きさは数値で持つだけで、一覧の部品は持たない（持つと、部品が消えなくなる。#23・#24）。
TAG_LIST_PROPERTY = "tagList"
ROWS_BY_CONTENTS_PROPERTY = "tagListRowsByContents"   # 行の高さを中身（複数行の文など）から決める表
STANDARD_ROW_HEIGHT = 30                             # 表の行の高さ（標準の大きさでは、これまでと同じ）
ROW_PADDING = 14                                     # 文字の高さに足す、表のセルの余白（QSS の padding 6px × 2 と枠）

_tag_list_px = TAG_LIST_FONT_SIZE_DEFAULT


def _clamp_tag_list_size(size) -> int:
    try:
        size = int(size)
    except (TypeError, ValueError):
        return TAG_LIST_FONT_SIZE_DEFAULT
    return min(TAG_LIST_FONT_SIZE_MAX, max(TAG_LIST_FONT_SIZE_MIN, size))


def build_style(tag_list_px: int = TAG_LIST_FONT_SIZE_DEFAULT) -> str:
    """アプリ全体のスタイル。タグの一覧（目印 tagList のある一覧）の文字の大きさだけを指定できる。"""
    px = _clamp_tag_list_size(tag_list_px)
    return DARK_STYLE + (
        "\n/* タグの一覧（mark_tag_list で目印を付けたもの）の文字の大きさ */\n"
        f'QAbstractItemView[{TAG_LIST_PROPERTY}="true"] {{\n    font-size: {px}px;\n}}\n'
    )


def tag_list_font_size() -> int:
    """今のタグの一覧の文字の大きさ（px）。"""
    return _tag_list_px


def tag_list_row_height(table) -> int:
    """タグの一覧の表の、1 行の高さ。標準の大きさでは、これまでと同じ 30 px。"""
    table.ensurePolished()      # スタイル（目印の規則）を当ててから、文字の高さを測る
    return max(STANDARD_ROW_HEIGHT, QFontMetrics(table.font()).height() + ROW_PADDING)


def _fit_table_rows(table: QTableView) -> None:
    """表の行の高さを、今の文字の大きさに合わせる（表の行の高さは、文字が変わっても自動では変わらない）。"""
    if table.property(ROWS_BY_CONTENTS_PROPERTY) is True:
        table.resizeRowsToContents()            # 行ごとに高さが違う（複数行のセルがある）表は、測り直す
    else:
        table.verticalHeader().setDefaultSectionSize(tag_list_row_height(table))


def mark_tag_list(view, rows_by_contents: bool = False) -> None:
    """view を「タグを 1 行に 1 つずつ並べる一覧」にする（文字の大きさの設定が効くようになる）。

    表（QTableView）は、行の高さも今の大きさに合わせる。行の高さを中身から決める表は rows_by_contents=True。
    """
    view.setProperty(TAG_LIST_PROPERTY, True)
    if rows_by_contents:
        view.setProperty(ROWS_BY_CONTENTS_PROPERTY, True)
    _repolish(view)
    if isinstance(view, QTableView):
        _fit_table_rows(view)


def apply_tag_list_font_size(size) -> int:
    """タグの一覧の文字の大きさを変える（アプリ全体のスタイルを作り直し、表の行の高さを合わせる）。決めた大きさを返す。"""
    global _tag_list_px
    _tag_list_px = _clamp_tag_list_size(size)
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(build_style(_tag_list_px))
        for widget in app.allWidgets():
            if isinstance(widget, QTableView) and widget.property(TAG_LIST_PROPERTY) is True:
                _fit_table_rows(widget)
    return _tag_list_px


# ---- ラベルの役割・状態（DARK_STYLE の QLabel[role=...] / [status=...] に対応） ----
LABEL_HINT = "hint"                  # 補足説明（灰色・小さめ）
LABEL_MUTED = "muted"                # 控えめな本文（灰色）
LABEL_SECTION_TITLE = "sectionTitle"  # 区画の見出し（青・太字・大きめ）
LABEL_SUBTITLE = "subTitle"          # 小見出し（太字）

STATUS_INFO = ""          # 役割どおりの色
STATUS_OK = "ok"          # 緑
STATUS_WARNING = "warning"  # 黄
STATUS_ERROR = "error"    # 赤


def _repolish(widget) -> None:
    """動的プロパティ変更をスタイルシートへ反映させる。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_label_role(label, role: str) -> None:
    label.setProperty("role", role)
    _repolish(label)


def set_label_status(label, status: str) -> None:
    """LABEL_HINT のラベルの文字色を状態に応じて切り替える。"""
    label.setProperty("status", status)
    _repolish(label)
