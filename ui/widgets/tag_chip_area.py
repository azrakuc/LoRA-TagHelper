"""タグを小さなボタン（チップ）にして、折り返して並べる部品。押されたタグを知らせる。"""

from typing import List, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import QLayout, QPushButton, QScrollArea, QWidget

from ui.style import HIGHLIGHT_BORDER_COLOR, HIGHLIGHT_TEXT_COLOR

CHIP_SPACING = 6
HIGHLIGHT_STYLE = f"QPushButton {{ border: 1px solid {HIGHLIGHT_BORDER_COLOR}; color: {HIGHLIGHT_TEXT_COLOR}; }}"

Chip = Tuple[str, str, bool]    # (タグ, ボタンの文字, 目立たせるか)


class _FlowLayout(QLayout):
    """左から並べて、幅が足りなければ次の行に折り返すレイアウト。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setSpacing(CHIP_SPACING)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _arrange(self, rect: QRect, apply: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, row_height = area.x(), area.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x > area.x() and x + size.width() > area.right() + 1:
                x, y, row_height = area.x(), y + row_height + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + self.spacing()
            row_height = max(row_height, size.height())
        return y + row_height - rect.y() + margins.bottom()


class _ChipButton(QPushButton):
    picked = Signal(str)

    def __init__(self, tag: str, text: str, highlighted: bool, parent=None):
        super().__init__(text.replace("&", "&&"), parent)   # タグの & は、ショートカットの印にしない
        self.tag = tag
        self.setAutoDefault(False)      # ダイアログの Enter で、チップが押されないように
        if highlighted:
            self.setStyleSheet(HIGHLIGHT_STYLE)
        self.clicked.connect(self._pick)

    def _pick(self, _checked: bool = False) -> None:
        self.picked.emit(self.tag)


class TagChipArea(QScrollArea):
    chip_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        container = QWidget()
        self._layout = _FlowLayout(container)
        self.setWidget(container)
        self.buttons: List[_ChipButton] = []

    def set_chips(self, chips: Sequence[Chip]) -> None:
        """チップを作り直す。スクロールの位置は変えない。"""
        position = self.verticalScrollBar().value()
        # フォーカスのあるチップを消すと、次のチップへ移って、そこまでスクロールするので、先に外す
        if any(button.hasFocus() for button in self.buttons):
            self.setFocus()
        for button in self.buttons:
            self._layout.removeWidget(button)
            button.hide()
            button.deleteLater()    # 押された処理の中で呼ばれるので、すぐには壊さない
        self.buttons = []
        for tag, text, highlighted in chips:
            button = _ChipButton(tag, text, highlighted)
            button.picked.connect(self.chip_clicked)
            self._layout.addWidget(button)
            button.show()
            self.buttons.append(button)
        self.verticalScrollBar().setValue(position)


__all__ = ["TagChipArea"]
