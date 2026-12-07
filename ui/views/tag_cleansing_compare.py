"""タグクレンジング（タブ6）の「🖼️ 画像比較」サブタブ（Issue #4 で tag_cleansing_view から分離）。

選んだ画像のタグを、カテゴリ別に共通・差分で比べ、選んだ画像へのタグの追加・削除と、辞書での分類ができる。
"""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton,
    QTableWidgetItem, QLineEdit, QComboBox, QMessageBox, QHeaderView, QAbstractItemView,
)

from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.tag_dictionary import normalize_tag, tag_sort_key
from core.tag_edit_service import add_tags, remove_tags, tags_on_every_item, unique_tags
from core.tag_parser import parse_tags
from ui.views.tag_cleansing_common import category_classifier, category_labels, make_table, open_image_detail
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from ui.widgets.dictionary_warning import warn_unreadable_dictionary
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.widgets.thumbnail_grid import ThumbnailGrid
from core.i18n import tr


class CompareTab(QWidget):
    data_changed = Signal()
    dictionary_saved = Signal()

    def __init__(self, dataset, undo_stack, config_mgr, suggester=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self.suggester = suggester
        self._compare_grid_loaded = False
        self._compare_selected_paths = set()
        self._compare_page = 0
        self._compare_page_size = 80
        self._build_ui()

    def set_suggester(self, suggester):
        self.suggester = suggester
        self.compare_add_tag.set_suggester(suggester)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.compare_selection_label = QLabel(tr("比較する画像を複数選択してください"))
        controls.addWidget(self.compare_selection_label)
        controls.addWidget(QLabel(tr("比較カテゴリ:")))
        self.compare_category = QComboBox()
        self.compare_category.currentIndexChanged.connect(self._update_comparison)
        controls.addWidget(self.compare_category)
        self.compare_filter = QLineEdit(); self.compare_filter.setPlaceholderText(tr("ファイル名で絞り込み"))
        self.compare_filter.textChanged.connect(self._on_compare_filter_changed)
        controls.addWidget(self.compare_filter, 1)
        select_all = QPushButton(tr("表示中を全選択"))
        select_all.clicked.connect(self._select_all_compare)
        clear = QPushButton(tr("選択をすべて解除"))
        clear.clicked.connect(self._clear_compare_selection)
        controls.addWidget(select_all); controls.addWidget(clear)
        layout.addLayout(controls)
        splitter = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel(tr("画像一覧（チェックした画像同士のタグを比較）")))
        self.compare_grid = ThumbnailGrid(thumb_size=100, show_confirm=False)
        self.compare_grid.item_double_clicked.connect(self._open_image_detail)
        self._compare_update_timer = QTimer(self); self._compare_update_timer.setSingleShot(True)
        self._compare_update_timer.setInterval(100); self._compare_update_timer.timeout.connect(self._update_comparison)
        self.compare_grid.action_selection_changed.connect(self._schedule_comparison)
        left_layout.addWidget(self.compare_grid)
        page_controls = QHBoxLayout()
        self.compare_prev = QPushButton(tr("← 前へ")); self.compare_prev.clicked.connect(self._previous_compare_page)
        self.compare_page_label = QLabel("0 / 0")
        self.compare_next = QPushButton(tr("次へ →")); self.compare_next.clicked.connect(self._next_compare_page)
        page_controls.addWidget(self.compare_prev); page_controls.addStretch(); page_controls.addWidget(self.compare_page_label); page_controls.addStretch(); page_controls.addWidget(self.compare_next)
        left_layout.addLayout(page_controls)
        right = QWidget(); right_layout = QVBoxLayout(right)
        self.compare_hint = QLabel(tr("複数画像を選ぶと、タグの共通・差分を表示します。"))
        self.compare_hint.setWordWrap(True); right_layout.addWidget(self.compare_hint)
        self.compare_table = make_table([tr("タグ"), tr("比較"), tr("付与画像")], rows_by_contents=True)   # 画像名が複数行
        self.compare_table.setWordWrap(True)
        self.compare_table.setColumnWidth(0, 150)
        self.compare_table.setColumnWidth(1, 72)
        self.compare_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.compare_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.compare_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.compare_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        right_layout.addWidget(self.compare_table)
        edit_row = QHBoxLayout()
        self.compare_add_tag = TagAutocompleteLineEdit()
        self.compare_add_tag.setPlaceholderText(tr("選択画像へ追加するタグ（カンマ区切り可）"))
        if self.suggester:
            self.compare_add_tag.set_suggester(self.suggester)
        self.compare_add_tag.returnPressed.connect(self._add_tags_to_compared_images)
        self.compare_add_button = QPushButton(tr("選択画像へ追加"))
        self.compare_add_button.clicked.connect(self._add_tags_to_compared_images)
        edit_row.addWidget(self.compare_add_tag, 1); edit_row.addWidget(self.compare_add_button)
        right_layout.addLayout(edit_row)
        compare_actions = QHBoxLayout()
        self.compare_remove_button = QPushButton(tr("選択タグを画像から削除"))
        self.compare_remove_button.clicked.connect(self._remove_compared_tags)
        self.compare_dictionary_button = QPushButton(tr("表示タグを辞書編集"))
        self.compare_dictionary_button.clicked.connect(self._edit_compared_tags_dictionary)
        compare_actions.addWidget(self.compare_remove_button)
        compare_actions.addWidget(self.compare_dictionary_button)
        right_layout.addLayout(compare_actions)
        splitter.addWidget(left); splitter.addWidget(right); splitter.setSizes([700, 450])
        layout.addWidget(splitter)
        self._populate_compare_categories()

    # ---------------------------------------------------------------- 更新
    def refresh(self):
        """カテゴリ（選択中のものは保つ）と画像一覧・比較表を作り直す。"""
        current_category = self.compare_category.currentData()
        self._populate_compare_categories()
        index = self.compare_category.findData(current_category)
        if index >= 0:
            self.compare_category.setCurrentIndex(index)
        self._refresh_compare_grid()

    def activate(self):
        """表示されたときに、サムネイル一覧を読み込む（それまでは読み込まない）。"""
        self._compare_grid_loaded = True
        self._refresh_compare_grid()

    def _populate_compare_categories(self):
        # タブ3・4と同じ判定と表示名（JSON辞書のラベル優先、なければ組み込みグループ名）
        self._classify_category = category_classifier(self.config_mgr)
        labels = category_labels(self.config_mgr)
        self.compare_category.blockSignals(True)
        self.compare_category.clear()
        self.compare_category.addItem(tr("全カテゴリ"), "__all__")
        order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else list(DEFAULT_GROUP_ORDER)
        # Match tab 3: show only its configured top-level ordering, never the
        # dictionary's nested/subcategory entries.
        for category in order:
            self.compare_category.addItem(labels.get(category, category), category)
        self.compare_category.setCurrentIndex(0)
        self.compare_category.blockSignals(False)

    def _refresh_compare_grid(self):
        if not self._compare_grid_loaded:
            return
        self._sync_compare_selection()
        query = self.compare_filter.text().strip().casefold()
        filtered = [item for item in self.dataset.items if not query or query in item.filename.casefold()]
        page_count = (len(filtered) + self._compare_page_size - 1) // self._compare_page_size
        self._compare_page = min(self._compare_page, max(0, page_count - 1))
        start = self._compare_page * self._compare_page_size
        visible = filtered[start:start + self._compare_page_size]
        self.compare_grid.set_items(visible)
        for card in self.compare_grid.cards:
            card.chk_select.blockSignals(True)
            card.set_action_selected(str(card.item.image_path) in self._compare_selected_paths)
            card.chk_select.blockSignals(False)
        self.compare_page_label.setText(tr("{page} / {page_count}　({filtered_count} 枚)", page=self._compare_page + 1 if page_count else 0, page_count=page_count, filtered_count=len(filtered)))
        self.compare_prev.setEnabled(self._compare_page > 0)
        self.compare_next.setEnabled(self._compare_page + 1 < page_count)
        self._update_comparison()

    # ---------------------------------------------------------------- 選択
    def _sync_compare_selection(self):
        visible_paths = {str(card.item.image_path) for card in self.compare_grid.cards}
        self._compare_selected_paths.difference_update(visible_paths)
        self._compare_selected_paths.update(
            str(card.item.image_path) for card in self.compare_grid.cards if card.is_action_selected
        )

    def _on_compare_filter_changed(self):
        self._sync_compare_selection()
        self._compare_page = 0
        self._refresh_compare_grid()

    def _change_compare_page(self, delta):
        self._sync_compare_selection()
        self._compare_page = max(0, self._compare_page + delta)
        self._refresh_compare_grid()

    def _schedule_comparison(self):
        self._sync_compare_selection()
        self._compare_update_timer.start()

    def _select_all_compare(self):
        self._set_all_compare_selection(True)

    def _clear_compare_selection(self):
        self._set_all_compare_selection(False)

    def _previous_compare_page(self):
        self._change_compare_page(-1)

    def _next_compare_page(self):
        self._change_compare_page(1)

    def _set_all_compare_selection(self, selected):
        for card in self.compare_grid.cards:
            card.chk_select.blockSignals(True)
            card.set_action_selected(selected)
            card.chk_select.blockSignals(False)
        self._sync_compare_selection()
        if not selected:
            self._compare_selected_paths.clear()
        self._update_comparison()

    def _selected_compare_images(self):
        return [item for item in self.dataset.items if str(item.image_path) in self._compare_selected_paths]

    # ---------------------------------------------------------------- 比較表
    def _update_comparison(self):
        selected = [item for item in self.dataset.items if str(item.image_path) in self._compare_selected_paths]
        count = len(selected)
        self.compare_selection_label.setText(
            tr("選択中: {count} 枚　|　", count=count) + (tr("選択画像のタグ一覧") if count == 1 else tr("タグ差分を画像間で比較"))
        )
        if count == 0:
            self.compare_hint.setText(tr("画像を選択すると、その画像のタグを表示します。複数選択すると共通タグと差分を比較します。"))
            self.compare_table.setRowCount(0)
            return
        per_image = []
        names_by_tag = {}
        images_by_tag = {}
        category = self.compare_category.currentData()
        for image in selected:
            present = {}
            for tag in image.current_tags:
                key = normalize_tag(tag)
                if key and (category == "__all__" or self._classify_category(tag) == category):
                    present[key] = tag
                    names_by_tag.setdefault(key, set()).add(tag)
            per_image.append(set(present))
            for key in present:
                images_by_tag.setdefault(key, []).append(image.filename)
        frequencies = {}
        for tags in per_image:
            for key in tags:
                frequencies[key] = frequencies.get(key, 0) + 1
        ordered = sorted(frequencies, key=lambda key: (frequencies[key] == count, frequencies[key], key))
        self.compare_table.setRowCount(len(ordered))
        for row, key in enumerate(ordered):
            present_count = frequencies[key]
            variants = sorted(names_by_tag[key], key=tag_sort_key)
            tag_label = " / ".join(variants)
            status = tr("この画像") if count == 1 else (tr("共通") if present_count == count else tr("差分"))
            attached_images = images_by_tag.get(key, [])
            visible_names = attached_images[:4]
            if len(attached_images) > len(visible_names):
                visible_names.append(tr("ほか {count} 枚", count=len(attached_images) - len(visible_names)))
            image_names = "\n".join(visible_names)
            values = [tag_label, status, image_names]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.UserRole, key)
                    cell.setData(Qt.UserRole + 1, sorted(names_by_tag[key], key=tag_sort_key))
                if col == 1:
                    cell.setForeground(Qt.green if present_count == count else Qt.yellow)
                if col == 2:
                    cell.setToolTip("\n".join(attached_images))
                self.compare_table.setItem(row, col, cell)
        self.compare_table.resizeRowsToContents()
        common = sum(1 for value in frequencies.values() if value == count)
        diff = len(frequencies) - common
        if count == 1:
            self.compare_hint.setText(
                tr("{filename} のタグ {frequencies_count} 種\nカテゴリ: {category}\n削除するタグ行を選んで下の削除ボタンを押してください。", filename=selected[0].filename, frequencies_count=len(frequencies), category=self.compare_category.currentText())
            )
        else:
            self.compare_hint.setText(
                tr("選択した {count} 枚を比較中\n共通タグ: {common} 種　|　差分タグ: {diff} 種\nカテゴリ: {category}\n表記ゆれ（空白/アンダースコア）は同一タグとして比較します。", count=count, common=common, diff=diff, category=self.compare_category.currentText())
            )

    # ---------------------------------------------------------------- 編集
    def _open_image_detail(self, item):
        if open_image_detail(self, self.dataset, self.undo_stack, item):
            self.data_changed.emit()

    def _edit_compared_tags_dictionary(self):
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            QMessageBox.information(
                self, tr("JSON辞書が利用できません"),
                tr("タブ3と同様に、設定画面でJSON辞書を作成または選択してから編集してください。"),
            )
            return
        if warn_unreadable_dictionary(self, self.config_mgr):
            return
        selected_rows = self.compare_table.selectionModel().selectedRows()
        rows = sorted(index.row() for index in selected_rows)
        if not rows:
            rows = list(range(self.compare_table.rowCount()))
        tags = []
        for row in rows:
            cell = self.compare_table.item(row, 0)
            if cell:
                tags.extend(cell.data(Qt.UserRole + 1) or [cell.text()])
        if not tags:
            QMessageBox.information(self, tr("タグなし"), tr("画像を選択して比較表にタグを表示してください。"))
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, tags, self)
        # 表示の更新は、辞書変更の通知（apply_dataset_change）で各タブが行う
        dialog.dictionary_saved.connect(self.dictionary_saved.emit)
        dialog.exec()

    def _add_tags_to_compared_images(self):
        targets = self._selected_compare_images()
        tags = unique_tags(parse_tags(self.compare_add_tag.text()))
        if not targets:
            QMessageBox.information(self, tr("画像未選択"), tr("タグを追加する画像を選択してください。"))
            return
        if not tags:
            QMessageBox.information(self, tr("タグ未入力"), tr("追加するタグを入力してください。"))
            return
        with self.undo_stack.record(self.dataset):
            changed_items = add_tags(targets, tags)
        if not changed_items:
            self.compare_hint.setText(tr("選択した {targets_count} 枚には入力したタグがすべて付いています。", targets_count=len(targets)))
            return
        self.compare_add_tag.clear()
        self._after_compare_edit(len(changed_items), tr("選択画像へタグを追加"))

    def _remove_compared_tags(self):
        targets = self._selected_compare_images()
        selected_rows = self.compare_table.selectionModel().selectedRows()
        keys = {
            self.compare_table.item(index.row(), 0).data(Qt.UserRole)
            for index in selected_rows
            if self.compare_table.item(index.row(), 0)
        }
        keys.discard(None)
        if not targets:
            QMessageBox.information(self, tr("画像未選択"), tr("タグを削除する画像を選択してください。"))
            return
        if not keys:
            QMessageBox.information(self, tr("タグ未選択"), tr("比較表から削除するタグを1つ以上選択してください。"))
            return
        all_paths = {str(item.image_path) for item in self.dataset.items}
        # 全画像を選んで、全画像に付いているタグ（トリガーワードなど）を消そうとした場合は止める
        deleting_global_common = (
            {str(item.image_path) for item in targets} == all_paths
            and bool(tags_on_every_item(self.dataset.items, keys))
        )
        if deleting_global_common:
            QMessageBox.information(
                self, tr("全画像共通タグ"), tr("データセット全体に付いている共通タグは、このタブから削除できません。")
            )
            return
        with self.undo_stack.record(self.dataset):
            changed_items = remove_tags(targets, keys)
        if not changed_items:
            return
        self._after_compare_edit(len(changed_items), tr("選択画像から比較タグを削除"))

    def _after_compare_edit(self, image_count, action):
        self.data_changed.emit()
        QMessageBox.information(
            self, tr("処理完了"), tr("{action}しました。変更画像数: {image_count} 枚\nCtrl+Zで元に戻せます。", action=action, image_count=image_count)
        )


__all__ = ["CompareTab"]
