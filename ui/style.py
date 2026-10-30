"""
モダンなダークテーマスタイルシート (QSS)
"""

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

/* ステータスバー */
QStatusBar {
    background-color: #121215;
    border-top: 1px solid #27272a;
    color: #a1a1aa;
}
"""
