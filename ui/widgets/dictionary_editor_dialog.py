"""Edit dictionary categories for tags in the currently selected caption."""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QProgressBar
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core.tag_dictionary import build_custom_tag_dict, load_tag_dictionary, normalize_tag


class DictionaryEditorDialog(QDialog):
    dictionary_saved = Signal()

    def __init__(self, dictionary_path: str, tags: List[str], parent=None):
        super().__init__(parent)
        self.dictionary_path = Path(dictionary_path)
        self.dictionary = load_tag_dictionary(self.dictionary_path)
        self.categories: Dict[str, dict] = self.dictionary.get("categories", {})
        self.tag_rows: List[str] = []
        self.setWindowTitle("選択画像のタグ分類を編集")
        self.resize(620, 520)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "選択画像のタグごとに正しい大分類を選び、保存してください。"
        ))

        custom_dict = build_custom_tag_dict(self.dictionary)
        order = self.dictionary.get("category_order", list(self.categories))
        self.category_ids = [category for category in order if category in self.categories]
        for category in self.categories:
            if category not in self.category_ids:
                self.category_ids.append(category)
        self.category_labels = {
            category: data.get("label", category)
            for category, data in self.categories.items()
            if isinstance(data, dict)
        }

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("現在の分類で絞り込み:"))
        self.category_filter = QComboBox()
        self.category_filter.addItem("すべてのカテゴリ", None)
        for category in self.category_ids:
            self.category_filter.addItem(
                self.category_labels.get(category, category), category
            )
        self.category_filter.currentIndexChanged.connect(self._apply_category_filter)
        filter_row.addWidget(self.category_filter, 1)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["タグ", "分類先"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 320)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table)

        self.save_progress_label = QLabel("辞書を保存しています…")
        self.save_progress_label.setStyleSheet("color: #8ab4f8; font-weight: bold;")
        self.save_progress_label.hide()
        layout.addWidget(self.save_progress_label)
        self.save_progress = QProgressBar()
        self.save_progress.setRange(0, 0)
        self.save_progress.setTextVisible(False)
        self.save_progress.hide()
        layout.addWidget(self.save_progress)

        normalized_seen = set()
        self.row_source_categories: List[str] = []
        for tag in tags:
            normalized = normalize_tag(tag)
            if not normalized or normalized in normalized_seen:
                continue
            normalized_seen.add(normalized)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.tag_rows.append(tag)
            tag_item = QTableWidgetItem(tag)
            tag_item.setFlags(tag_item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 0, tag_item)
            selector = QComboBox()
            for category in self.category_ids:
                selector.addItem(self.category_labels.get(category, category), category)
            current = custom_dict.get(normalized, "other")
            index = selector.findData(current)
            source_category = current if index >= 0 else "other"
            self.row_source_categories.append(source_category)
            selector.setCurrentIndex(index if index >= 0 else selector.findData("other"))
            self.table.setCellWidget(row, 1, selector)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.dialog_buttons = buttons
        layout.addWidget(buttons)

    def _apply_category_filter(self, *_args):
        selected = self.category_filter.currentData()
        for row in range(self.table.rowCount()):
            source_category = self.row_source_categories[row]
            matches = selected is None or source_category == selected
            self.table.setRowHidden(row, not matches)

    def _save(self):
        moves = []
        current_categories = build_custom_tag_dict(self.dictionary)
        for row, tag in enumerate(self.tag_rows):
            selector = self.table.cellWidget(row, 1)
            target = selector.currentData()
            source = current_categories.get(normalize_tag(tag), "other")
            if target and target != source:
                moves.append((tag, target))
        if not moves:
            self.accept()
            return

        self.save_progress_label.show()
        self.save_progress.show()
        self.table.setEnabled(False)
        self.dialog_buttons.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            for tag, target in moves:
                self._move_tag(tag, target)

            backup_dir = self.dictionary_path.parent / ".lora_taghelper_backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup = backup_dir / (
                f"{self.dictionary_path.name}.{datetime.now():%Y%m%d-%H%M%S}.bak"
            )
            shutil.copy2(self.dictionary_path, backup)
            temp_path = self.dictionary_path.with_name(self.dictionary_path.name + ".tmp")
            with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(self.dictionary, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            temp_path.replace(self.dictionary_path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(self, "辞書保存エラー", f"辞書を保存できませんでした:\n{error}")
            return
        finally:
            self.save_progress.hide()
            self.save_progress_label.hide()
            self.table.setEnabled(True)
            self.dialog_buttons.setEnabled(True)
            QApplication.restoreOverrideCursor()

        self.dictionary_saved.emit()
        self.accept()

    def _move_tag(self, tag: str, target_category: str):
        normalized = normalize_tag(tag)
        categories = self.dictionary.get("categories", {})
        for category_data in categories.values():
            if not isinstance(category_data, dict):
                continue
            category_data["tags"] = [
                existing for existing in category_data.get("tags", [])
                if normalize_tag(existing) != normalized
            ]
            for subcategory in category_data.get("subcategories", {}).values():
                if isinstance(subcategory, dict):
                    subcategory["tags"] = [
                        existing for existing in subcategory.get("tags", [])
                        if normalize_tag(existing) != normalized
                    ]

        target = categories[target_category]
        subcategories = target.get("subcategories")
        if isinstance(subcategories, dict):
            manual = subcategories.setdefault("manual", {"label": "手動追加", "tags": []})
            manual.setdefault("tags", []).append(tag)
            flattened = []
            for subcategory in subcategories.values():
                if isinstance(subcategory, dict):
                    flattened.extend(subcategory.get("tags", []))
            unattached = [entry for entry in target.get("tags", [])
                          if all(normalize_tag(entry) != normalize_tag(t) for t in flattened)]
            target["tags"] = flattened + unattached
        else:
            target.setdefault("tags", []).append(tag)

        aliases = self.dictionary.get("aliases", {})
        for alias in list(aliases):
            if normalize_tag(alias) == normalized:
                del aliases[alias]
