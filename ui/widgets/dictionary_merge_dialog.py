"""Review tag classification conflicts before merging another JSON dictionary."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core.dictionary_merger import find_dictionary_conflicts
from core.i18n import tr
from ui.style import mark_tag_list


class DictionaryMergeDialog(QDialog):
    def __init__(self, existing, incoming, parent=None):
        super().__init__(parent)
        self.existing = existing
        self.incoming = incoming
        self.conflicts = find_dictionary_conflicts(existing, incoming)
        self.choice_widgets = {}
        self.setWindowTitle(tr("JSON辞書の更新をマージ"))
        self.resize(940, 600)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("競合するタグ分類・別名: {conflicts_count} 件。初期値はすべて取り込み側です。各行で採用する情報を選べます。", conflicts_count=len(self.conflicts))
        ))
        shortcuts = QHBoxLayout()
        self.btn_prefer_incoming = QPushButton(tr("すべて取り込み側を優先"))
        self.btn_prefer_existing = QPushButton(tr("すべて現在の辞書を優先"))
        self.btn_prefer_incoming.clicked.connect(self._prefer_incoming)
        self.btn_prefer_existing.clicked.connect(self._prefer_existing)
        shortcuts.addWidget(self.btn_prefer_incoming)
        shortcuts.addWidget(self.btn_prefer_existing)
        shortcuts.addStretch(1)
        layout.addLayout(shortcuts)

        self.table = QTableWidget(len(self.conflicts), 5)
        mark_tag_list(self.table)
        self.table.setHorizontalHeaderLabels([tr("種類"), tr("タグ / 別名"), tr("現在の辞書"), tr("取り込み側"), tr("採用")])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        # ドラッグ選択中に端へ近づくと Qt が勝手にスクロールするため止める。
        # 表を動かすのはスクロールバーとホイールだけにする（誤操作の防止）。
        self.table.setAutoScroll(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 90)
        self.table.setColumnWidth(1, 230)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 190)
        for row, conflict in enumerate(self.conflicts):
            kind = tr("タグ分類") if conflict["kind"] == "tag" else tr("別名")
            if conflict["kind"] == "tag":
                current_text = self._tag_location_label(self.existing, conflict["current"])
                incoming_text = self._tag_location_label(self.incoming, conflict["incoming"])
            else:
                current_text = f"→ {conflict['current']['target']}"
                incoming_text = f"→ {conflict['incoming']['target']}"
            for column, value in enumerate((kind, conflict["name"], current_text, incoming_text)):
                cell = QTableWidgetItem(value)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, column, cell)
            selector = QComboBox()
            selector.addItem(tr("取り込み側"), "incoming")
            selector.addItem(tr("現在の辞書"), "existing")
            selector.setToolTip(tr("競合した情報のどちらをマージ結果に残すか選択します"))
            self.table.setCellWidget(row, 4, selector)
            self.choice_widgets[(conflict["kind"], conflict["key"])] = selector
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox()
        self.merge_button = buttons.addButton(tr("マージを実行"), QDialogButtonBox.AcceptRole)
        self.merge_button.clicked.connect(self.accept)
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _tag_location_label(self, dictionary, location):
        category = dictionary["categories"].get(location["category"], {})
        category_label = category.get("label", location["category"])
        subcategory_id = location.get("subcategory")
        if subcategory_id is None:
            return str(category_label)
        subcategory = category.get("subcategories", {}).get(subcategory_id, {})
        return f"{category_label} > {subcategory.get('label', subcategory_id)}"

    def _prefer_incoming(self):
        self._set_all("incoming")

    def _prefer_existing(self):
        self._set_all("existing")

    def _set_all(self, source):
        for selector in self.choice_widgets.values():
            selector.setCurrentIndex(selector.findData(source))

    def selected_choices(self):
        return {key: selector.currentData() for key, selector in self.choice_widgets.items()}
