"""タグセット作成の行（親・子と名前、タグ）と、行を縦に並べる一覧（v0.15）。"""

from collections import Counter
from typing import List, Optional, Sequence

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.i18n import tr
from core.tag_set import TagSetEntry
from ui.style import GROUP_BACKGROUND_COLOR, HIGHLIGHT_BORDER_COLOR, HIGHLIGHT_TEXT_COLOR
from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit

CHILD_INDENT = 24            # 子の行を右へ寄せる幅（px）
NAME_COLUMN_WIDTH = 280
TAGS_EDIT_HEIGHT = 76
GROUP_PADDING = 6            # まとまりの背景を、行より広げる幅（px）
GROUP_RADIUS = 6
ROW_SPACING = 20             # 行の間（まとまりの間は、ここから上下の GROUP_PADDING を引いた幅が空く）
DUPLICATE_NAME_STYLE = (f"QComboBox {{ border: 2px solid {HIGHLIGHT_BORDER_COLOR}; }} "
                        f"QComboBox QLineEdit {{ color: {HIGHLIGHT_TEXT_COLOR}; }}")


class _NameCombo(QComboBox):
    """セット名の欄: 自由に入力でき、登録した名前を選んで呼び出せる。"""

    def __init__(self, config_mgr, text: str, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setCompleter(None)                      # 入力の途中で、勝手に補わない
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._fill(text)

    def _fill(self, text: str) -> None:
        self.blockSignals(True)
        self.clear()
        if self.config_mgr is not None:
            self.addItems(self.config_mgr.tag_set_names)
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self.blockSignals(False)

    def showPopup(self):
        self._fill(self.currentText())               # 開くたびに、今の登録を出す
        super().showPopup()

    def wheelEvent(self, event):
        event.ignore()      # 一覧のスクロール中に、名前が変わらないように


class TagSetRow(QWidget):
    """タグセットの 1 行: 左に親・子と名前、右にタグ。"""

    changed = Signal()
    move_requested = Signal(object, int)     # (行, -1 で上へ・+1 で下へ)
    remove_requested = Signal(object)
    register_requested = Signal(str)
    rename_requested = Signal(object)        # (行) の名前の登録を直す
    unregister_requested = Signal(str)
    manage_requested = Signal()              # 登録した名前をまとめて編集する

    def __init__(self, entry: TagSetEntry, suggester=None, config_mgr=None, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        name_column = QWidget()
        name_column.setFixedWidth(NAME_COLUMN_WIDTH)
        name_column.setStyleSheet("QWidget#tagSetNameColumn { background: transparent; }")   # まとまりの背景を隠さない
        name_column.setObjectName("tagSetNameColumn")
        left = QVBoxLayout(name_column)
        left.setContentsMargins(0, 0, 0, 0)
        self.combo_kind = QComboBox()
        self.combo_kind.addItem(tr("親"), False)
        self.combo_kind.addItem(tr("子（上の親の派生）"), True)
        self.combo_kind.setCurrentIndex(1 if entry.is_child else 0)
        left.addWidget(self.combo_kind)
        name_row = QHBoxLayout()
        self.combo_name = _NameCombo(config_mgr, entry.name)
        self.edit_name = self.combo_name.lineEdit()
        self.edit_name.setCursorPosition(0)       # 長い名前は、先頭から見せる
        self.edit_name.setPlaceholderText(tr("例: トリガー (Trigger)"))
        name_row.addWidget(self.combo_name, stretch=1)
        self.btn_register = QPushButton("★")
        self.btn_register.setToolTip(tr("よく使うセット名の登録・修正・削除"))
        self.btn_register.setEnabled(config_mgr is not None)
        self._build_name_menu()
        name_row.addWidget(self.btn_register)
        left.addLayout(name_row)
        left.addStretch()
        layout.addWidget(name_column)
        self.edit_tags = TagAutocompleteTextEdit()
        self.edit_tags.setAcceptRichText(False)
        self.edit_tags.setTabChangesFocus(True)
        self.edit_tags.setPlaceholderText(tr("タグ（カンマ区切り）"))
        self.edit_tags.setFixedHeight(TAGS_EDIT_HEIGHT)
        self.edit_tags.set_suggester(suggester)
        self.edit_tags.setPlainText(entry.tags)
        layout.addWidget(self.edit_tags, stretch=1)
        buttons = QVBoxLayout()
        self.btn_up = QPushButton("↑")
        self.btn_up.setToolTip(tr("上へ移動"))
        self.btn_down = QPushButton("↓")
        self.btn_down.setToolTip(tr("下へ移動"))
        self.btn_remove = QPushButton("✕")
        self.btn_remove.setToolTip(tr("この行を削除"))
        for button in (self.btn_up, self.btn_down, self.btn_remove):
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._apply_indent()
        self.combo_kind.currentIndexChanged.connect(self._on_kind_changed)
        self.edit_name.textChanged.connect(self._on_edited)
        self.edit_tags.textChanged.connect(self._on_edited)
        self.btn_up.clicked.connect(self._request_up)
        self.btn_down.clicked.connect(self._request_down)
        self.btn_remove.clicked.connect(self._request_remove)

    def _build_name_menu(self) -> None:
        menu = QMenu(self.btn_register)
        self.action_register = menu.addAction("")
        self.action_register.triggered.connect(self._request_register)
        self.action_rename = menu.addAction("")
        self.action_rename.triggered.connect(self._request_rename)
        self.action_unregister = menu.addAction("")
        self.action_unregister.triggered.connect(self._request_unregister)
        menu.addSeparator()
        self.action_manage = menu.addAction(tr("登録した名前をまとめて編集..."))
        self.action_manage.triggered.connect(self._request_manage)
        menu.aboutToShow.connect(self.update_name_menu)
        self.btn_register.setMenu(menu)

    def update_name_menu(self) -> None:
        """今の名前に合わせて、★のメニューの文と、選べる項目を決める。"""
        name = self.edit_name.text().strip()
        registered = self.config_mgr is not None and name in self.config_mgr.tag_set_names
        shown = name.replace("&", "&&")     # 名前の & は、ショートカットの印にしない
        self.action_register.setText(tr("「{name}」を登録する", name=shown))
        self.action_register.setEnabled(bool(name) and not registered)
        self.action_rename.setText(tr("「{name}」の登録を修正...", name=shown))
        self.action_rename.setEnabled(registered)
        self.action_unregister.setText(tr("「{name}」を登録から削除", name=shown))
        self.action_unregister.setEnabled(registered)

    def set_duplicate(self, duplicate: bool) -> None:
        """同じ名前の行があれば、名前の欄に色を付ける。"""
        style = DUPLICATE_NAME_STYLE if duplicate else ""
        if style != self.combo_name.styleSheet():
            self.combo_name.setStyleSheet(style)
            self.combo_name.setToolTip(tr("同じ名前の行があります") if duplicate else "")

    def set_name(self, name: str) -> None:
        self.edit_name.setText(name)
        self.edit_name.setCursorPosition(0)

    def is_child(self) -> bool:
        return bool(self.combo_kind.currentData())

    def entry(self) -> TagSetEntry:
        return TagSetEntry(self.edit_name.text(), self.edit_tags.toPlainText(), bool(self.combo_kind.currentData()))

    def _apply_indent(self) -> None:
        indent = CHILD_INDENT if self.combo_kind.currentData() else 0
        self.layout().setContentsMargins(indent, 0, 0, 0)

    def _on_kind_changed(self, _index: int) -> None:
        self._apply_indent()
        self.changed.emit()

    def _on_edited(self, *_args) -> None:
        self.changed.emit()

    def _request_register(self) -> None:
        self.register_requested.emit(self.edit_name.text())

    def _request_rename(self) -> None:
        self.rename_requested.emit(self)

    def _request_unregister(self) -> None:
        self.unregister_requested.emit(self.edit_name.text())

    def _request_manage(self) -> None:
        self.manage_requested.emit()

    def _request_up(self) -> None:
        self.move_requested.emit(self, -1)

    def _request_down(self) -> None:
        self.move_requested.emit(self, 1)

    def _request_remove(self) -> None:
        self.remove_requested.emit(self)


class _RowsContainer(QWidget):
    """行を縦に並べる土台。親の行と、続く子の行を 1 つのまとまりとして、グレーの背景を描く。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(ROW_SPACING)
        layout.addStretch()

    def group_rects(self) -> List[QRect]:
        """まとまりごとの背景の範囲（上から順）。"""
        rects: List[QRect] = []
        for index in range(self.layout().count()):
            row = self.layout().itemAt(index).widget()
            if not isinstance(row, TagSetRow):      # 末尾の余白
                continue
            if rects and row.is_child():
                rects[-1] = rects[-1].united(row.geometry())
            else:
                rects.append(row.geometry())
        return [r.adjusted(-GROUP_PADDING, -GROUP_PADDING, GROUP_PADDING, GROUP_PADDING) for r in rects]

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(GROUP_BACKGROUND_COLOR))
        for rect in self.group_rects():
            painter.drawRoundedRect(rect, GROUP_RADIUS, GROUP_RADIUS)


class TagSetRowsEditor(QScrollArea):
    """行の一覧: 追加・移動・削除・並べ替えと、行の印（重なった名前の色、↑↓の有効・無効）。

    利用者の操作か、行の追加・移動で中身が変わると changed を出す（set_entries では出さない）。
    """

    changed = Signal()
    register_requested = Signal(str)     # 行の名前を「よく使うセット名」に登録する
    rename_requested = Signal(object)
    unregister_requested = Signal(str)
    manage_requested = Signal()

    def __init__(self, suggester=None, config_mgr=None, parent=None):
        super().__init__(parent)
        self.suggester = suggester
        self.config_mgr = config_mgr
        self.rows: List[TagSetRow] = []
        container = _RowsContainer()
        self._layout = container.layout()
        self.setWidgetResizable(True)
        self.setWidget(container)

    def set_suggester(self, suggester) -> None:
        self.suggester = suggester
        for row in self.rows:
            row.edit_tags.set_suggester(suggester)

    def entries(self) -> List[TagSetEntry]:
        return [row.entry() for row in self.rows]

    def set_entries(self, entries: Sequence[TagSetEntry]) -> None:
        for row in list(self.rows):
            self._drop_row(row)
        for entry in entries:
            self._insert_row(entry)

    def insert_entries(self, index: int, entries: Sequence[TagSetEntry]) -> None:
        for offset, entry in enumerate(entries):
            self._insert_row(entry, index + offset)
        self.changed.emit()

    def add_parent_row(self) -> None:
        self._add_row(TagSetEntry())

    def add_child_row(self) -> None:
        self._add_row(TagSetEntry(is_child=True))

    def _add_row(self, entry: TagSetEntry) -> None:
        self._insert_row(entry).edit_name.setFocus()
        self.changed.emit()

    def _insert_row(self, entry: TagSetEntry, index: Optional[int] = None) -> TagSetRow:
        index = len(self.rows) if index is None else index
        row = TagSetRow(entry, self.suggester, self.config_mgr)
        row.register_requested.connect(self.register_requested)
        row.rename_requested.connect(self.rename_requested)
        row.unregister_requested.connect(self.unregister_requested)
        row.manage_requested.connect(self.manage_requested)
        row.changed.connect(self.changed)
        row.move_requested.connect(self.move_row)
        row.remove_requested.connect(self.remove_row)
        self._layout.insertWidget(index, row)   # 末尾なら、余白の前
        self.rows.insert(index, row)
        return row

    def _drop_row(self, row: TagSetRow) -> None:
        self.rows.remove(row)
        self._layout.removeWidget(row)
        row.hide()
        row.deleteLater()    # 行のボタンの処理中に消すので、すぐには壊さない

    def move_row(self, row: TagSetRow, step: int) -> None:
        index = self.rows.index(row)
        target = index + step
        if not 0 <= target < len(self.rows):
            return
        self.rows.pop(index)
        self.rows.insert(target, row)
        self._layout.removeWidget(row)
        self._layout.insertWidget(target, row)
        self.changed.emit()

    def remove_row(self, row: TagSetRow) -> None:
        self._drop_row(row)
        self.changed.emit()

    def reorder(self, start: int, order: Sequence[int]) -> None:
        """start から len(order) 行を、order（今の位置を 0 とした番号）の順に並べ替える。changed は出さない。"""
        rows = [self.rows[start + i] for i in order]
        for index, row in enumerate(rows, start):
            self._layout.removeWidget(row)
            self._layout.insertWidget(index, row)
        self.rows[start:start + len(rows)] = rows

    def update_marks(self, entries: Sequence[TagSetEntry]) -> None:
        """entries（今の entries()）に合わせて、重なった名前の色と ↑↓ の有効・無効を付ける。"""
        self.widget().update()      # 親と子の入れ替えや移動で、まとまりが変わる
        names = Counter(entry.name.strip() for entry in entries)
        for index, (row, entry) in enumerate(zip(self.rows, entries)):
            name = entry.name.strip()
            row.set_duplicate(bool(name) and names[name] > 1)
            row.btn_up.setEnabled(index > 0)
            row.btn_down.setEnabled(index < len(self.rows) - 1)


__all__ = ["TagSetRow", "TagSetRowsEditor"]
