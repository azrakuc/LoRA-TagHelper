"""タグの一覧を編集する部品（設定画面で使う。Issue #4 で settings_view から分離）。"""

from pathlib import Path
from typing import List

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QVBoxLayout,
)

from ui.style import LABEL_HINT, mark_tag_list, set_label_role
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from core.i18n import tr


class TagListEditor(QGroupBox):
    tags_changed = Signal()

    def __init__(self, title: str, description: str, parent=None):
        super().__init__(title, parent)
        self.description = description
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        lbl_desc = QLabel(self.description)
        set_label_role(lbl_desc, LABEL_HINT)
        lbl_desc.setWordWrap(True)
        layout.addWidget(lbl_desc)

        # 追加用入力欄
        add_layout = QHBoxLayout()
        self.txt_new_tag = TagAutocompleteLineEdit()
        self.txt_new_tag.setPlaceholderText(tr("タグ名を入力 (カンマ区切りで複数可)..."))
        self.txt_new_tag.returnPressed.connect(self._add_tag)
        add_layout.addWidget(self.txt_new_tag)

        btn_add = QPushButton(tr("➕ 追加"))
        btn_add.setObjectName("primaryBtn")
        btn_add.clicked.connect(self._add_tag)
        add_layout.addWidget(btn_add)
        layout.addLayout(add_layout)

        # タグリスト
        self.list_tags = QListWidget()
        mark_tag_list(self.list_tags)
        self.list_tags.itemDoubleClicked.connect(self._edit_tag)
        layout.addWidget(self.list_tags)

        # 操作ボタン行
        btn_layout = QHBoxLayout()

        btn_edit = QPushButton(tr("✏️ 編集"))
        btn_edit.clicked.connect(self._edit_selected_tag)
        btn_layout.addWidget(btn_edit)

        btn_remove = QPushButton(tr("🗑️ 削除"))
        btn_remove.setObjectName("dangerBtn")
        btn_remove.clicked.connect(self._remove_tag)
        btn_layout.addWidget(btn_remove)

        btn_clear = QPushButton(tr("全消去"))
        btn_clear.clicked.connect(self._clear_all)
        btn_layout.addWidget(btn_clear)

        layout.addLayout(btn_layout)

        # インポート/エクスポート
        io_layout = QHBoxLayout()
        btn_import = QPushButton(tr("📂 txtから読込"))
        btn_import.clicked.connect(self._import_from_txt)
        io_layout.addWidget(btn_import)

        btn_export = QPushButton(tr("💾 txtへ保存"))
        btn_export.clicked.connect(self._export_to_txt)
        io_layout.addWidget(btn_export)
        layout.addLayout(io_layout)

    def set_tags(self, tags: List[str]):
        self.list_tags.clear()
        for tag in tags:
            self.list_tags.addItem(tag)

    def set_suggester(self, suggester):
        self.txt_new_tag.set_suggester(suggester)

    def get_tags(self) -> List[str]:
        return [self.list_tags.item(i).text() for i in range(self.list_tags.count())]

    def _add_tag(self):
        text = self.txt_new_tag.text().strip()
        if not text:
            return

        new_tags = [t.strip() for t in text.split(",") if t.strip()]
        current = set(self.get_tags())

        added = False
        for tag in new_tags:
            if tag not in current:
                self.list_tags.addItem(tag)
                current.add(tag)
                added = True

        if added:
            self.txt_new_tag.clear()
            self.tags_changed.emit()

    def _edit_selected_tag(self):
        item = self.list_tags.currentItem()
        if item:
            self._edit_tag(item)

    def _edit_tag(self, item: QListWidgetItem):
        new_text, ok = QInputDialog.getText(self, tr("タグ編集"), tr("新しいタグ名:"), text=item.text())
        if ok and new_text.strip():
            item.setText(new_text.strip())
            self.tags_changed.emit()

    def _remove_tag(self):
        item = self.list_tags.currentItem()
        if item:
            self.list_tags.takeItem(self.list_tags.row(item))
            self.tags_changed.emit()

    def _clear_all(self):
        if self.list_tags.count() == 0:
            return
        if QMessageBox.question(self, tr("確認"), tr("すべてのタグを消去しますか？")) == QMessageBox.Yes:
            self.list_tags.clear()
            self.tags_changed.emit()

    def _import_from_txt(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("タグリストをインポート"), "", tr("テキストファイル (*.txt);;すべてのファイル (*.*)"))
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8")
            raw_tags = content.replace("\n", ",").split(",")
            current = set(self.get_tags())
            added_count = 0
            for t in raw_tags:
                tag = t.strip()
                if tag and tag not in current:
                    self.list_tags.addItem(tag)
                    current.add(tag)
                    added_count += 1
            if added_count > 0:
                self.tags_changed.emit()
            QMessageBox.information(self, tr("インポート完了"), tr("{added_count} 件のタグを追加しました。", added_count=added_count))
        except Exception as e:
            QMessageBox.critical(self, tr("エラー"), tr("ファイルの読み込みに失敗しました:\n{error}", error=e))

    def _export_to_txt(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("タグリストをエクスポート"), "tags.txt", tr("テキストファイル (*.txt)"))
        if not path:
            return
        try:
            tags = self.get_tags()
            Path(path).write_text("\n".join(tags), encoding="utf-8")
            QMessageBox.information(self, tr("エクスポート完了"), tr("{tags_count} 件のタグを保存しました。", tags_count=len(tags)))
        except Exception as e:
            QMessageBox.critical(self, tr("エラー"), tr("保存に失敗しました:\n{error}", error=e))


__all__ = ["TagListEditor"]
