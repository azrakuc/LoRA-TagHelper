"""Edit dictionary categories for tags in the currently selected caption."""

from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QProgressBar
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core.dictionary_io import backup_dictionary_file, save_dictionary_atomic
from core.tag_dictionary import MANUAL_SUBCATEGORY_ID, build_custom_tag_dict, load_tag_dictionary, normalize_tag
from core.tag_translation import DictionaryTranslations, add_machine_translations, apply_translations
from core.i18n import tr
from ui.style import mark_tag_list
from ui.widgets.translation_ui import get_translator, make_translate_button, translate_missing, translation_item


class DictionaryEditorDialog(QDialog):
    dictionary_saved = Signal()

    def __init__(self, dictionary_path: str, tags: List[str], parent=None):
        super().__init__(parent)
        self.dictionary_path = Path(dictionary_path)
        self.dictionary = load_tag_dictionary(self.dictionary_path)
        self.categories: Dict[str, dict] = self.dictionary.get("categories", {})
        self.tag_rows: List[str] = []
        self.setWindowTitle(tr("選択画像のタグ分類を編集"))
        self.resize(620, 520)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("選択画像のタグごとに正しい大分類を選び、保存してください。")
        ))
        layout.addWidget(QLabel(tr("「訳」はダブルクリックで直せます。直した訳は、保存すると JSON辞書に入ります。")))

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
        filter_row.addWidget(QLabel(tr("現在の分類で絞り込み:")))
        self.category_filter = QComboBox()
        self.category_filter.addItem(tr("すべてのカテゴリ"), None)
        for category in self.category_ids:
            self.category_filter.addItem(
                self.category_labels.get(category, category), category
            )
        self.category_filter.currentIndexChanged.connect(self._apply_category_filter)
        filter_row.addWidget(self.category_filter, 1)
        self.translate_button = make_translate_button(self)
        self.translate_button.clicked.connect(self._auto_translate)
        filter_row.addWidget(self.translate_button)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 3)
        mark_tag_list(self.table)
        self.table.setHorizontalHeaderLabels([tr("タグ"), tr("訳"), tr("分類先")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 240)
        self.table.setColumnWidth(1, 180)
        self.table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # ドラッグ選択中に端へ近づくと Qt が勝手にスクロールするため止める。
        # 表を動かすのはスクロールバーとホイールだけにする（誤操作の防止）。
        self.table.setAutoScroll(False)
        layout.addWidget(self.table)

        self.save_progress_label = QLabel(tr("辞書を保存しています…"))
        self.save_progress_label.setStyleSheet("QLabel { color: #8ab4f8; font-weight: bold; }")
        self.save_progress_label.hide()
        layout.addWidget(self.save_progress_label)
        self.save_progress = QProgressBar()
        self.save_progress.setRange(0, 0)
        self.save_progress.setTextVisible(False)
        self.save_progress.hide()
        layout.addWidget(self.save_progress)

        normalized_seen = set()
        self.row_source_categories: List[str] = []
        self.row_original_translations: List[str] = []  # 表示した時点の訳（変わった行だけ保存する）
        self._machine_translations_added = False  # 自動翻訳で、辞書データに訳を足した
        self._dictionary_translations = self._own_translations()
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
            translation = translation_item(tag, self._dictionary_translations)
            self.row_original_translations.append(translation.text())
            self.table.setItem(row, 1, translation)
            selector = QComboBox()
            for category in self.category_ids:
                selector.addItem(self.category_labels.get(category, category), category)
            current = custom_dict.get(normalized, "other")
            index = selector.findData(current)
            source_category = current if index >= 0 else "other"
            self.row_source_categories.append(source_category)
            selector.setCurrentIndex(index if index >= 0 else selector.findData("other"))
            self.table.setCellWidget(row, 2, selector)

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

    def _own_translations(self):
        """編集中の辞書ファイルの訳（設定中の辞書と別のファイルを開いた場合もこちらを使う）。"""
        return DictionaryTranslations.from_dictionary(self.dictionary)

    def _edited_translations(self):
        edits = {}
        for row, tag in enumerate(self.tag_rows):
            cell = self.table.item(row, 1)
            if cell is not None and cell.text().strip() != self.row_original_translations[row].strip():
                edits[tag] = cell.text()
        return edits

    def _auto_translate(self):
        """訳のないタグを自動翻訳で訳し、まだ手で直していない行の訳を入れ直す。

        訳は設定中の JSON辞書にすぐ書かれる。このダイアログが持つ辞書データにも入れておき、
        保存したときに消さないようにする（別の辞書ファイルを開いている場合は、保存でそのファイルに入る）。
        """
        if not translate_missing(self, self.tag_rows):
            return
        translator = get_translator()
        if translator is not None and add_machine_translations(self.dictionary, translator.store.cache):
            self._machine_translations_added = True
        self._dictionary_translations = self._own_translations()
        for row, tag in enumerate(self.tag_rows):
            cell = self.table.item(row, 1)
            if cell is None or cell.text() != self.row_original_translations[row]:
                continue  # 手で直した行は残す
            refreshed = translation_item(tag, self._dictionary_translations)
            self.row_original_translations[row] = refreshed.text()
            self.table.setItem(row, 1, refreshed)

    def _save(self):
        moves = []
        current_categories = build_custom_tag_dict(self.dictionary)
        for row, tag in enumerate(self.tag_rows):
            selector = self.table.cellWidget(row, 2)
            target = selector.currentData()
            source = current_categories.get(normalize_tag(tag), "other")
            if target and target != source:
                moves.append((tag, target))
        edits = self._edited_translations()
        translations_changed = apply_translations(self.dictionary, edits) or self._machine_translations_added
        if not moves and not translations_changed:
            self.accept()
            return
        self._keep_machine_translations_from_file(edits)
        translator = get_translator()
        if translator is not None:
            # 空にした訳がキャッシュから戻ってこないようにする
            translator.forget_cached(tag for tag, text in edits.items() if not str(text).strip())

        self.save_progress_label.show()
        self.save_progress.show()
        self.table.setEnabled(False)
        self.dialog_buttons.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            self._move_tags(moves)

            backup_dictionary_file(self.dictionary_path)
            save_dictionary_atomic(self.dictionary_path, self.dictionary)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(self, tr("辞書保存エラー"), tr("辞書を保存できませんでした:\n{error}", error=error))
            return
        finally:
            self.save_progress.hide()
            self.save_progress_label.hide()
            self.table.setEnabled(True)
            self.dialog_buttons.setEnabled(True)
            QApplication.restoreOverrideCursor()

        self.dictionary_saved.emit()
        self.accept()

    def _keep_machine_translations_from_file(self, edits):
        """開いている間にファイルへ書かれた自動翻訳の訳（ほかの画面で訳した分など）を、保存で消さない。

        このダイアログで手で直した・空にしたタグは除く（直した内容を優先する）。
        """
        try:
            on_disk = DictionaryTranslations.from_dictionary(load_tag_dictionary(self.dictionary_path)).machine
        except (OSError, ValueError):
            return
        edited = {normalize_tag(tag) for tag in edits}
        add_machine_translations(self.dictionary, {k: v for k, v in on_disk.items() if k not in edited})

    def _move_tag(self, tag: str, target_category: str):
        # アプリからは使わない。テストで「1件ずつ順に動かした結果」を作り、_move_tags と比べるために残す
        self._move_tags([(tag, target_category)])

    def _move_tags(self, moves):
        """タグをまとめて移動する。結果は _move_tag を1件ずつ順に呼んだ場合と同じ。

        1件ごとに辞書全体を作り直すと、処理時間が「総タグ数 × 移動数」に比例し、
        数千タグの辞書で数十秒かかっていた（#14 のマージと同じ問題）。
        削除は1回の走査でまとめ、移動先の並べ直しはカテゴリごとに1回だけ行う。
        """
        if not moves:
            return
        keys = {normalize_tag(tag) for tag, _target in moves}
        categories = self.dictionary.get("categories", {})
        for category_data in categories.values():
            if not isinstance(category_data, dict):
                continue
            category_data["tags"] = [
                existing for existing in category_data.get("tags", [])
                if normalize_tag(existing) not in keys
            ]
            for subcategory in category_data.get("subcategories", {}).values():
                if isinstance(subcategory, dict):
                    subcategory["tags"] = [
                        existing for existing in subcategory.get("tags", [])
                        if normalize_tag(existing) not in keys
                    ]

        regrouped = []
        for tag, target_category in moves:
            target = categories[target_category]
            subcategories = target.get("subcategories")
            if isinstance(subcategories, dict):
                manual = subcategories.setdefault(MANUAL_SUBCATEGORY_ID, {"label": "手動追加", "tags": []})
                manual.setdefault("tags", []).append(tag)
                if target_category not in regrouped:
                    regrouped.append(target_category)
            else:
                target.setdefault("tags", []).append(tag)

        # サブカテゴリを持つ移動先は、サブカテゴリのタグを順に並べ、
        # どのサブカテゴリにも属さないタグを後ろに残す。
        for target_category in regrouped:
            target = categories[target_category]
            flattened = []
            for subcategory in target["subcategories"].values():
                if isinstance(subcategory, dict):
                    flattened.extend(subcategory.get("tags", []))
            flattened_keys = {normalize_tag(t) for t in flattened}
            unattached = [entry for entry in target.get("tags", [])
                          if normalize_tag(entry) not in flattened_keys]
            target["tags"] = flattened + unattached

        aliases = self.dictionary.get("aliases", {})
        for alias in list(aliases):
            if normalize_tag(alias) in keys:
                del aliases[alias]
