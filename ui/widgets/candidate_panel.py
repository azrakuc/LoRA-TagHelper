"""AIタグ補完の候補一覧（チェックで採用、カテゴリ別、信頼度の色分け）."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from core.ai_assist.categories import UNCATEGORIZED
from core.ai_assist.models import TagCandidate
from core.i18n import tr
from ui.style import mark_tag_list

CONF_LABEL = {"high": "High", "medium": "Med", "low": "Low"}
CONF_COLOR = {"high": "#34d399", "medium": "#fbbf24", "low": "#a1a1aa"}
ROLE_TAG = Qt.ItemDataRole.UserRole


class CandidatePanel(QTreeWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        mark_tag_list(self)
        self.setHeaderLabels([tr("タグ"), tr("訳語"), tr("信頼度"), tr("備考")])
        self.setColumnWidth(0, 190)
        self.setColumnWidth(1, 120)
        self.setColumnWidth(2, 50)
        self.setRootIsDecorated(True)
        self.setUniformRowHeights(True)
        self._items: list[QTreeWidgetItem] = []
        self.itemDoubleClicked.connect(self._toggle_item)

    def set_candidates(self, candidates: list[TagCandidate], group_by_category: bool = True) -> None:
        self.clear()
        self._items = []
        groups: dict[str, QTreeWidgetItem] = {}
        for c in candidates:
            item = QTreeWidgetItem([c.tag, c.translation, CONF_LABEL[c.confidence], c.note])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked if c.confidence == "high" else Qt.CheckState.Unchecked)
            item.setForeground(2, QBrush(QColor(CONF_COLOR[c.confidence])))
            item.setData(0, ROLE_TAG, c.tag)
            item.setToolTip(0, tr("{tag}\nカテゴリ: {categories}\n{note}", tag=c.tag, categories=', '.join(c.categories), note=c.note).strip())
            if group_by_category:
                category = c.categories[0] if c.categories else tr(UNCATEGORIZED)
                if category not in groups:
                    head = QTreeWidgetItem([category])
                    head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    font = head.font(0)
                    font.setBold(True)
                    head.setFont(0, font)
                    groups[category] = head
                    self.addTopLevelItem(head)
                groups[category].addChild(item)
            else:
                self.addTopLevelItem(item)
            self._items.append(item)
        self.expandAll()
        # 番号表示（Alt+数字で切り替え）
        for i, item in enumerate(self._items[:9], start=1):
            item.setText(0, f"{i}. {item.data(0, ROLE_TAG)}")

    def _toggle_item(self, item: QTreeWidgetItem) -> None:
        if item in self._items:
            checked = item.checkState(0) == Qt.CheckState.Checked
            item.setCheckState(0, Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)

    def toggle_index(self, index: int) -> None:
        if 0 <= index < len(self._items):
            self._toggle_item(self._items[index])

    def checked_tags(self) -> list[str]:
        return [i.data(0, ROLE_TAG) for i in self._items if i.checkState(0) == Qt.CheckState.Checked]

    def unchecked_tags(self) -> list[str]:
        return [i.data(0, ROLE_TAG) for i in self._items if i.checkState(0) != Qt.CheckState.Checked]

    def has_candidates(self) -> bool:
        return bool(self._items)

    def clear_candidates(self) -> None:
        self.clear()
        self._items = []


__all__ = ["CandidatePanel"]
