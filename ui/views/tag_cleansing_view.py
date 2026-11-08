"""Dataset-wide tag quality review and batch editing view."""

from collections import OrderedDict, defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QObject, QThread, QSize, QTimer
from PySide6.QtGui import QPixmap, QIcon, QImageReader
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTabWidget, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QListWidget, QListWidgetItem, QLineEdit,
    QComboBox, QMessageBox, QHeaderView, QAbstractItemView,
    QPlainTextEdit, QProgressBar,
)

from core.tag_quality_checker import TagQualityChecker, parse_dictionary_category_map
from core.tag_dictionary import normalize_tag
from core.default_tag_dict import BUILTIN_TAG_DICT, DEFAULT_TAG_GROUPS
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from core.ai_tag_advisor import AITagAdvisor
from ui.widgets.thumbnail_grid import ThumbnailGrid
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.views.image_detail_view import ImageDetailDialog
from core.tag_parser import parse_tags


class _AIWorker(QObject):
    finished = Signal(str, str)

    def __init__(self, advisor, tags):
        super().__init__(); self.advisor = advisor; self.tags = tags

    def run(self):
        try: self.finished.emit(self.advisor.check_tags_text(self.tags), "")
        except Exception as error: self.finished.emit("", str(error))


class TagCleansingView(QWidget):
    data_changed = Signal()
    dictionary_saved = Signal()

    def __init__(self, dataset, backup_mgr, config_mgr, suggester=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.config_mgr = config_mgr
        self.suggester = suggester
        self.checker = TagQualityChecker()
        self.csv_tags = self._load_csv_tags()
        self._image_icon_cache = OrderedDict()
        self._image_icon_cache_limit = 256
        self._compare_grid_loaded = False
        self._compare_selected_paths = set()
        self._compare_page = 0
        self._compare_page_size = 80
        self._findings_dirty = True
        self._init_ui()

    def _load_csv_tags(self):
        path = getattr(self.suggester, "csv_path", None)
        if not path or not Path(path).is_file():
            return set()
        # TagSuggester already loaded the CSV at application startup.
        return {entry.tag for entry in getattr(self.suggester, "entries", [])}

    def set_suggester(self, suggester):
        self.suggester = suggester
        self.csv_tags = self._load_csv_tags()
        self.compare_add_tag.set_suggester(suggester)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        self.subtabs = QTabWidget()
        self.compare_tab = QWidget(); self._build_compare_tab()
        self.stats_tab = QWidget(); self._build_stats_tab()
        self.ai_tab = QWidget(); self._build_ai_tab()
        self.subtabs.addTab(self.compare_tab, "🖼️ 画像比較")
        self.subtabs.addTab(self.stats_tab, "📊 集計・確認")
        self.subtabs.addTab(self.ai_tab, "🧪 AIチェック")
        self.subtabs.currentChanged.connect(self._on_subtab_changed)
        layout.addWidget(self.subtabs)
        self.refresh()

    def _build_compare_tab(self):
        layout = QVBoxLayout(self.compare_tab)
        controls = QHBoxLayout()
        self.compare_selection_label = QLabel("比較する画像を複数選択してください")
        controls.addWidget(self.compare_selection_label)
        controls.addWidget(QLabel("比較カテゴリ:"))
        self.compare_category = QComboBox()
        self.compare_category.currentIndexChanged.connect(self._update_comparison)
        controls.addWidget(self.compare_category)
        self.compare_filter = QLineEdit(); self.compare_filter.setPlaceholderText("ファイル名で絞り込み")
        self.compare_filter.textChanged.connect(self._on_compare_filter_changed)
        controls.addWidget(self.compare_filter, 1)
        select_all = QPushButton("表示中を全選択")
        select_all.clicked.connect(lambda: self._set_all_compare_selection(True))
        clear = QPushButton("選択をすべて解除")
        clear.clicked.connect(lambda: self._set_all_compare_selection(False))
        controls.addWidget(select_all); controls.addWidget(clear)
        layout.addLayout(controls)
        splitter = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("画像一覧（チェックした画像同士のタグを比較）"))
        self.compare_grid = ThumbnailGrid(thumb_size=100, show_confirm=False)
        self.compare_grid.item_double_clicked.connect(self._open_image_detail)
        self._compare_update_timer = QTimer(self); self._compare_update_timer.setSingleShot(True)
        self._compare_update_timer.setInterval(100); self._compare_update_timer.timeout.connect(self._update_comparison)
        self.compare_grid.action_selection_changed.connect(self._schedule_comparison)
        left_layout.addWidget(self.compare_grid)
        page_controls = QHBoxLayout()
        self.compare_prev = QPushButton("← 前へ"); self.compare_prev.clicked.connect(lambda: self._change_compare_page(-1))
        self.compare_page_label = QLabel("0 / 0")
        self.compare_next = QPushButton("次へ →"); self.compare_next.clicked.connect(lambda: self._change_compare_page(1))
        page_controls.addWidget(self.compare_prev); page_controls.addStretch(); page_controls.addWidget(self.compare_page_label); page_controls.addStretch(); page_controls.addWidget(self.compare_next)
        left_layout.addLayout(page_controls)
        right = QWidget(); right_layout = QVBoxLayout(right)
        self.compare_hint = QLabel("複数画像を選ぶと、タグの共通・差分を表示します。")
        self.compare_hint.setWordWrap(True); right_layout.addWidget(self.compare_hint)
        self.compare_table = self._table(["タグ", "比較", "付与画像"])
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
        self.compare_add_tag.setPlaceholderText("選択画像へ追加するタグ（カンマ区切り可）")
        if self.suggester:
            self.compare_add_tag.set_suggester(self.suggester)
        self.compare_add_tag.returnPressed.connect(self._add_tags_to_compared_images)
        self.compare_add_button = QPushButton("選択画像へ追加")
        self.compare_add_button.clicked.connect(self._add_tags_to_compared_images)
        edit_row.addWidget(self.compare_add_tag, 1); edit_row.addWidget(self.compare_add_button)
        right_layout.addLayout(edit_row)
        compare_actions = QHBoxLayout()
        self.compare_remove_button = QPushButton("選択タグを画像から削除")
        self.compare_remove_button.clicked.connect(self._remove_compared_tags)
        self.compare_dictionary_button = QPushButton("表示タグを辞書編集")
        self.compare_dictionary_button.clicked.connect(self._edit_compared_tags_dictionary)
        compare_actions.addWidget(self.compare_remove_button)
        compare_actions.addWidget(self.compare_dictionary_button)
        right_layout.addLayout(compare_actions)
        splitter.addWidget(left); splitter.addWidget(right); splitter.setSizes([700, 450])
        layout.addWidget(splitter)
        self._populate_compare_categories()

    def _populate_compare_categories(self):
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        categories = dictionary.get("categories", {}) if isinstance(dictionary, dict) else {}
        self._compare_tag_categories = parse_dictionary_category_map(dictionary)
        # Fill uncategorized JSON tags from the app's regular user/built-in mapping.
        try:
            configured = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else {}
            for tag, category in configured.items():
                self._compare_tag_categories.setdefault(normalize_tag(tag), category)
        except Exception:
            pass
        for tag, category in BUILTIN_TAG_DICT.items():
            self._compare_tag_categories.setdefault(normalize_tag(tag), category)

        labels = {category_id: str(data.get("label", category_id))
                  for category_id, data in categories.items() if isinstance(data, dict)}
        labels.update({group_id: label for group_id, label, _description in DEFAULT_TAG_GROUPS})
        self.compare_category.blockSignals(True)
        self.compare_category.clear()
        self.compare_category.addItem("全カテゴリ", "__all__")
        try:
            order = self.config_mgr.get_tag_dictionary_group_order()
        except Exception:
            order = []
        # Match tab 3: show only its configured top-level ordering, never the
        # dictionary's nested/subcategory entries.
        for category in order:
            self.compare_category.addItem(labels.get(category, category), category)
        self.compare_category.setCurrentIndex(0)
        self.compare_category.blockSignals(False)

    def _edit_compared_tags_dictionary(self):
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            QMessageBox.information(
                self, "JSON辞書が利用できません",
                "タブ3と同様に、設定画面でJSON辞書を作成または選択してから編集してください。",
            )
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
            QMessageBox.information(self, "タグなし", "画像を選択して比較表にタグを表示してください。")
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, tags, self)
        dialog.dictionary_saved.connect(self._on_comparison_dictionary_saved)
        dialog.exec()

    def _on_comparison_dictionary_saved(self):
        self.refresh()
        self.dictionary_saved.emit()

    def _open_image_detail(self, item):
        before = self.dataset.create_snapshot()
        self.backup_mgr.push_undo_state(self.dataset)
        dialog = ImageDetailDialog(item, all_items=self.dataset.items, parent=self)
        dialog.exec()
        if self.dataset.create_snapshot() == before:
            # A read-only inspection should not leave an empty Undo entry behind.
            self.backup_mgr.undo(self.dataset)
            return
        self.data_changed.emit()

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
        self.compare_page_label.setText(f"{self._compare_page + 1 if page_count else 0} / {page_count}　({len(filtered)} 枚)")
        self.compare_prev.setEnabled(self._compare_page > 0)
        self.compare_next.setEnabled(self._compare_page + 1 < page_count)
        self._update_comparison()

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

    def _set_all_compare_selection(self, selected):
        for card in self.compare_grid.cards:
            card.chk_select.blockSignals(True)
            card.set_action_selected(selected)
            card.chk_select.blockSignals(False)
        self._sync_compare_selection()
        if not selected:
            self._compare_selected_paths.clear()
        self._update_comparison()

    def activate(self):
        """Load comparison thumbnails when needed; defer statistics until opened."""
        self._compare_grid_loaded = True
        self._refresh_ai_status()
        if self.subtabs.currentIndex() == 1 and self._findings_dirty:
            self.refresh_findings()
        self._refresh_compare_grid()

    def _on_subtab_changed(self, index):
        if index == 1 and self._findings_dirty:
            self.refresh_findings()

    def _update_comparison(self):
        selected = [item for item in self.dataset.items if str(item.image_path) in self._compare_selected_paths]
        count = len(selected)
        self.compare_selection_label.setText(
            f"選択中: {count} 枚　|　" + ("選択画像のタグ一覧" if count == 1 else "タグ差分を画像間で比較")
        )
        if count == 0:
            self.compare_hint.setText("画像を選択すると、その画像のタグを表示します。複数選択すると共通タグと差分を比較します。")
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
                if key and (category == "__all__" or self._compare_tag_categories.get(key, "other") == category):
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
            variants = sorted(names_by_tag[key], key=str.casefold)
            tag_label = " / ".join(variants)
            status = "この画像" if count == 1 else ("共通" if present_count == count else "差分")
            attached_images = images_by_tag.get(key, [])
            visible_names = attached_images[:4]
            if len(attached_images) > len(visible_names):
                visible_names.append(f"ほか {len(attached_images) - len(visible_names)} 枚")
            image_names = "\n".join(visible_names)
            values = [tag_label, status, image_names]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.UserRole, key)
                    cell.setData(Qt.UserRole + 1, sorted(names_by_tag[key], key=str.casefold))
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
                f"{selected[0].filename} のタグ {len(frequencies)} 種\nカテゴリ: {self.compare_category.currentText()}\n"
                "削除するタグ行を選んで下の削除ボタンを押してください。"
            )
        else:
            self.compare_hint.setText(
                f"選択した {count} 枚を比較中\n共通タグ: {common} 種　|　差分タグ: {diff} 種\n"
                f"カテゴリ: {self.compare_category.currentText()}\n"
                "表記ゆれ（空白/アンダースコア）は同一タグとして比較します。"
            )

    def _selected_compare_images(self):
        return [item for item in self.dataset.items if str(item.image_path) in self._compare_selected_paths]

    def _add_tags_to_compared_images(self):
        targets = self._selected_compare_images()
        tags = []
        seen_tags = set()
        for tag in parse_tags(self.compare_add_tag.text()):
            key = normalize_tag(tag)
            if key and key not in seen_tags:
                seen_tags.add(key); tags.append(tag)
        if not targets:
            QMessageBox.information(self, "画像未選択", "タグを追加する画像を選択してください。")
            return
        if not tags:
            QMessageBox.information(self, "タグ未入力", "追加するタグを入力してください。")
            return
        planned = [
            (item, [tag for tag in tags
                    if normalize_tag(tag) not in {normalize_tag(current) for current in item.current_tags}])
            for item in targets
        ]
        changed_items = [(item, additions) for item, additions in planned if additions]
        if not changed_items:
            self.compare_hint.setText(f"選択した {len(targets)} 枚には入力したタグがすべて付いています。")
            return
        self.backup_mgr.push_undo_state(self.dataset)
        for item, additions in changed_items:
            item.current_tags.extend(additions)
        self.compare_add_tag.clear()
        self._after_compare_edit(len(changed_items), "選択画像へタグを追加")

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
            QMessageBox.information(self, "画像未選択", "タグを削除する画像を選択してください。")
            return
        if not keys:
            QMessageBox.information(self, "タグ未選択", "比較表から削除するタグを1つ以上選択してください。")
            return
        all_paths = {str(item.image_path) for item in self.dataset.items}
        deleting_global_common = any(
            len(targets) == len(self.dataset.items)
            and {str(item.image_path) for item in targets} == all_paths
            and all(any(normalize_tag(tag) == key for tag in item.current_tags) for item in self.dataset.items)
            for key in keys
        )
        if deleting_global_common:
            QMessageBox.information(
                self, "全画像共通タグ", "データセット全体に付いている共通タグは、このタブから削除できません。"
            )
            return
        changed_items = [
            item for item in targets
            if any(normalize_tag(tag) in keys for tag in item.current_tags)
        ]
        if not changed_items:
            return
        self.backup_mgr.push_undo_state(self.dataset)
        for item in changed_items:
            item.current_tags = [tag for tag in item.current_tags if normalize_tag(tag) not in keys]
        self._after_compare_edit(len(changed_items), "選択画像から比較タグを削除")

    def _after_compare_edit(self, image_count, action):
        self.data_changed.emit()
        QMessageBox.information(
            self, "処理完了", f"{action}しました。変更画像数: {image_count} 枚\nCtrl+Zで元に戻せます。"
        )

    def _build_stats_tab(self):
        layout = QVBoxLayout(self.stats_tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        top_widget = QWidget()
        top_widget.setFixedHeight(30)
        top = QHBoxLayout(top_widget)
        top.setContentsMargins(0, 0, 0, 0)
        self.stats_summary = QLabel("データセットを読み込んでください")
        top.addWidget(self.stats_summary, 1)
        refresh = QPushButton("更新"); refresh.clicked.connect(self.refresh); top.addWidget(refresh)
        layout.addWidget(top_widget)
        filter_widget = QWidget()
        filter_widget.setFixedHeight(30)
        filter_row = QHBoxLayout(filter_widget)
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.addWidget(QLabel("確認項目:"))
        self.finding_filter = QComboBox()
        self.finding_filter.addItems([
            "確認が必要な項目", "すべてのタグ", "孤立タグ", "タグ数が少ない画像",
            "表記ゆれ", "矛盾タグ", "CSV未登録タグ", "辞書外タグ",
        ])
        self.finding_filter.currentIndexChanged.connect(self.refresh_findings)
        filter_row.addWidget(self.finding_filter, 1)
        self.finding_count = QLabel()
        filter_row.addWidget(self.finding_count)
        layout.addWidget(filter_widget)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left)
        self.findings_table = self._table(["種別", "タグ / 画像", "カテゴリ", "枚数", "候補・内容"])
        self.findings_table.setWordWrap(False)
        header = self.findings_table.horizontalHeader()
        for column, width in ((0, 105), (1, 150), (2, 78), (3, 48)):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
            self.findings_table.setColumnWidth(column, width)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.findings_table.itemSelectionChanged.connect(self._show_finding_details)
        left_layout.addWidget(self.findings_table)
        right = QWidget(); right_layout = QVBoxLayout(right)
        self.finding_detail = QLabel("一覧から確認項目を選択してください")
        self.finding_detail.setWordWrap(True); right_layout.addWidget(self.finding_detail)
        self.finding_images = QListWidget(); self.finding_images.setIconSize(QSize(80, 80))
        self.finding_images.itemDoubleClicked.connect(self._open_finding_image)
        right_layout.addWidget(self.finding_images, 1)
        self.finding_replacement = TagAutocompleteLineEdit(); self.finding_replacement.setPlaceholderText("置換先タグ")
        if self.suggester: self.finding_replacement.set_suggester(self.suggester)
        right_layout.addWidget(self.finding_replacement)
        actions = QHBoxLayout()
        self.btn_finding_replace = QPushButton("タグを置換"); self.btn_finding_replace.clicked.connect(self._replace_finding_tag)
        self.btn_finding_remove = QPushButton("タグを削除"); self.btn_finding_remove.clicked.connect(self._remove_finding_tag)
        actions.addWidget(self.btn_finding_replace); actions.addWidget(self.btn_finding_remove)
        right_layout.addLayout(actions)
        actions = QHBoxLayout()
        self.btn_finding_dictionary = QPushButton("辞書エディタで分類")
        self.btn_finding_dictionary.clicked.connect(self._edit_finding_dictionary)
        self.btn_finding_open_image = QPushButton("選択画像を開く")
        self.btn_finding_open_image.clicked.connect(self._open_finding_image)
        actions.addWidget(self.btn_finding_dictionary); actions.addWidget(self.btn_finding_open_image)
        right_layout.addLayout(actions)
        split.addWidget(left); split.addWidget(right); split.setSizes([760, 440]); layout.addWidget(split, 1)
        split.setStretchFactor(0, 7); split.setStretchFactor(1, 4)

    def refresh_findings(self):
        if not hasattr(self, "findings_table"):
            return
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        stats = self.checker.get_statistics(self.dataset, parse_dictionary_category_map(dictionary))
        category_map = parse_dictionary_category_map(dictionary)
        normalized_items = defaultdict(set)
        normalized_variants = defaultdict(set)
        for image in self.dataset.items:
            for tag in set(image.current_tags):
                key = normalize_tag(tag)
                if key:
                    normalized_items[key].add(str(image.image_path))
                    normalized_variants[key].add(tag)
        isolated_count = sum(1 for paths in normalized_items.values() if len(paths) <= 2)
        self.stats_summary.setText(
            f"画像 {stats.image_count} 枚　|　ユニークタグ {len(normalized_items)} 種　|　"
            f"孤立タグ {isolated_count} 種　|　タグ数5以下 {len(stats.sparse_images)} 枚　|　"
            f"タグなし {len(stats.empty_images)} 枚"
            + ("　|　JSON辞書なし（辞書外タグは未判定）"
               if not (self.config_mgr and self.config_mgr.tag_dictionary_available) else "")
        )
        tag_findings = {}

        def tag_entry(tag, count):
            key = normalize_tag(tag)
            if not key:
                return None
            entry = tag_findings.setdefault(key, {
                "kind": "tag", "key": key,
                "tag": sorted(normalized_variants.get(key, {tag}), key=str.casefold)[0],
                "display_tag": " / ".join(sorted(normalized_variants.get(key, {tag}), key=str.casefold)),
                "category": category_map.get(key, "other"),
                "count": len(normalized_items.get(key, ())),
                "reasons": [], "candidates": [],
            })
            return entry

        for tag, count in stats.frequency:
            tag_entry(tag, count)
        for key, entry in tag_findings.items():
            if entry["count"] <= 2 and "孤立タグ（1〜2枚）" not in entry["reasons"]:
                entry["reasons"].append("孤立タグ（1〜2枚）")
        for issue in self.checker.find_issues(
            self.dataset, self.csv_tags if self.csv_tags else None
        ):
            entry = tag_entry(issue.tag, issue.image_count)
            if entry:
                if issue.issue not in entry["reasons"]:
                    entry["reasons"].append(issue.issue)
                if issue.issue == "アンダースコア/スペース表記ゆれ":
                    entry["candidates"].extend(
                        value for value in issue.candidates if value not in entry["candidates"]
                    )
        dictionary_available = bool(self.config_mgr and self.config_mgr.tag_dictionary_available)
        if dictionary_available:
            for unknown in self.checker.find_unknown_tags(self.dataset, dictionary, self.csv_tags):
                entry = tag_entry(unknown.tag, unknown.image_count)
                label = "辞書外タグ（CSV既知）" if unknown.csv_known else "辞書外タグ（CSV未知）"
                if entry and label not in entry["reasons"]:
                    entry["reasons"].append(label)

        findings = []
        for entry in tag_findings.values():
            entry["reasons"].sort()
            if not entry["reasons"]:
                entry["reasons"] = ["タグ頻度"]
            findings.append(entry)
        for item, tag_count in stats.sparse_images:
            reason = "キャプションなし" if not item.has_txt else ("タグなし画像" if tag_count == 0 else "タグ数が少ない画像")
            findings.append({"kind": "image", "image": item, "tag": item.filename, "category": "画像",
                             "count": 1, "tag_count": tag_count, "reasons": [reason], "candidates": []})

        filter_index = self.finding_filter.currentIndex()
        reason_by_filter = {
            2: "孤立タグ", 4: "表記ゆれ", 5: "矛盾するタグ", 6: "Danbooru CSV未登録", 7: "辞書外タグ",
        }
        visible = []
        for entry in findings:
            reasons = entry["reasons"]
            if filter_index == 0 and reasons == ["タグ頻度"]:
                continue
            if filter_index == 1 and entry["kind"] != "tag":
                continue
            if filter_index == 2 and not any("孤立タグ" in reason for reason in reasons):
                continue
            if filter_index == 3 and entry["kind"] != "image":
                continue
            if filter_index in reason_by_filter and not any(reason_by_filter[filter_index] in reason for reason in reasons):
                continue
            visible.append(entry)
        priority = ("矛盾", "表記ゆれ", "CSV未登録", "辞書外", "孤立タグ", "タグなし", "キャプションなし", "タグ数が少ない", "タグ頻度")
        visible.sort(key=lambda entry: (
            min((next((i for i, marker in enumerate(priority) if marker in reason), len(priority))
                 for reason in entry["reasons"]), default=len(priority)),
            entry["count"], entry["tag"].casefold(),
        ))
        self._visible_findings = visible
        short_reason = {
            "アンダースコア/スペース表記ゆれ": "表記ゆれ",
            "矛盾するタグの併存": "矛盾",
            "Danbooru CSV未登録": "CSV未登録",
            "辞書外タグ（CSV既知）": "辞書外・CSV既知",
            "辞書外タグ（CSV未知）": "辞書外・CSV未知",
            "孤立タグ（1〜2枚）": "孤立タグ",
            "キャプションなし": "txtなし",
            "タグなし画像": "タグなし",
            "タグ数が少ない画像": "タグ数少",
            "タグ頻度": "頻度",
        }
        short_category = {
            "subject": "主題", "appearance": "外見", "attire": "衣装",
            "sexual_attire": "NSFW", "clothing": "衣装", "face_hair": "顔・髪",
            "expression": "表情", "action": "動作", "pose_action": "動作",
            "scene": "背景", "background_scene": "背景", "other": "その他",
        }
        self.findings_table.blockSignals(True)
        self.findings_table.setRowCount(len(visible))
        for row, entry in enumerate(visible):
            candidate_text = ", ".join(entry["candidates"])
            if entry["kind"] == "image":
                candidate_text = f"タグ数: {entry['tag_count']}"
            elif not candidate_text:
                candidate_text = f"出現率 {entry['count'] / max(1, stats.image_count):.1%}"
            category = entry.get("category", "その他")
            category = short_category.get(category, category)
            values = [" / ".join(short_reason.get(reason, reason) for reason in entry["reasons"]), entry.get("display_tag", entry["tag"]),
                      category, str(entry["count"]), candidate_text]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.UserRole, row)
                    cell.setToolTip("\n".join(entry["reasons"]))
                elif column == 4:
                    cell.setToolTip(candidate_text)
                self.findings_table.setItem(row, column, cell)
        self.findings_table.blockSignals(False)
        self.finding_count.setText(f"{len(visible)} 件")
        self._clear_finding_details()
        self._findings_dirty = False

    def _current_finding(self):
        row = self.findings_table.currentRow()
        return self._visible_findings[row] if 0 <= row < len(getattr(self, "_visible_findings", [])) else None

    def _clear_finding_details(self):
        self.finding_detail.setText("一覧から確認項目を選択してください")
        self.finding_images.clear()
        self.finding_replacement.clear()
        for button in (self.btn_finding_replace, self.btn_finding_remove,
                       self.btn_finding_dictionary, self.btn_finding_open_image):
            button.setEnabled(False)

    def _show_finding_details(self):
        entry = self._current_finding()
        self.finding_images.clear()
        self.finding_replacement.clear()
        if not entry:
            self._clear_finding_details(); return
        if entry["kind"] == "image":
            items = [entry["image"]]
            self.finding_detail.setText(
                f"{entry['tag']}\n{entry['reasons'][0]}\nタグ数: {entry['tag_count']}"
            )
            tag_action = False
        else:
            items = [item for item in self.dataset.items
                     if any(normalize_tag(tag) == entry["key"] for tag in item.current_tags)]
            category = entry.get("category", "other")
            if category == "other": category = "その他"
            self.finding_detail.setText(
                f"タグ: {entry.get('display_tag', entry['tag'])}\nカテゴリ: {category}\n"
                f"問題: {'、'.join(entry['reasons'])}\n"
                f"該当画像: {len(items)} 枚\n候補: {', '.join(entry['candidates']) or 'なし'}"
            )
            if entry["candidates"]:
                self.finding_replacement.setText(entry["candidates"][0])
            tag_action = True
        self._fill_images(self.finding_images, items)
        self.btn_finding_replace.setEnabled(tag_action)
        self.btn_finding_remove.setEnabled(tag_action)
        self.btn_finding_dictionary.setEnabled(
            tag_action and any("辞書外タグ" in reason for reason in entry["reasons"])
            and bool(self.config_mgr and self.config_mgr.tag_dictionary_available)
        )
        self.btn_finding_open_image.setEnabled(bool(items))

    def _open_finding_image(self, item=None):
        if not isinstance(item, QListWidgetItem):
            item = self.finding_images.currentItem()
        image = item.data(Qt.UserRole) if item else None
        if image:
            self._open_image_detail(image)

    def _finding_targets(self):
        entry = self._current_finding()
        if not entry or entry["kind"] != "tag":
            return entry, []
        targets = [item for item in self.dataset.items
                   if any(normalize_tag(tag) == entry["key"] for tag in item.current_tags)]
        return entry, targets

    def _replace_finding_tag(self):
        entry, targets = self._finding_targets()
        replacement = self.finding_replacement.text().strip()
        if not targets or not replacement:
            return
        if not any(
            tag != replacement and normalize_tag(tag) == entry["key"]
            for item in targets for tag in item.current_tags
        ):
            return
        self.backup_mgr.push_undo_state(self.dataset)
        for item in targets:
            replacement_key = normalize_tag(replacement)
            already_has_replacement = any(
                normalize_tag(tag) == replacement_key and normalize_tag(tag) != entry["key"]
                for tag in item.current_tags
            )
            replaced = []
            replacement_inserted = already_has_replacement
            for tag in item.current_tags:
                if normalize_tag(tag) == entry["key"]:
                    if not replacement_inserted:
                        replaced.append(replacement); replacement_inserted = True
                else:
                    replaced.append(tag)
            item.current_tags = replaced
        self._finish_finding_edit(len(targets), "タグを置換")

    def _remove_finding_tag(self):
        entry, targets = self._finding_targets()
        if not entry or not targets:
            return
        if len(targets) == len(self.dataset.items) and all(
            any(normalize_tag(tag) == entry["key"] for tag in item.current_tags)
            for item in self.dataset.items
        ):
            QMessageBox.information(self, "全画像共通タグ", "全画像に付いているタグは、このタブから削除できません。")
            return
        self.backup_mgr.push_undo_state(self.dataset)
        for item in targets:
            item.current_tags = [tag for tag in item.current_tags if normalize_tag(tag) != entry["key"]]
        self._finish_finding_edit(len(targets), "タグを削除")

    def _edit_finding_dictionary(self):
        entry, _targets = self._finding_targets()
        if not entry or not self.config_mgr.tag_dictionary_available:
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, [entry["tag"]], self)
        dialog.dictionary_saved.connect(self.refresh)
        dialog.exec()

    def _finish_finding_edit(self, count, action):
        self.data_changed.emit()
        QMessageBox.information(
            self, "処理完了", f"{action}しました。変更画像数: {count} 枚\nCtrl+Zで元に戻せます。"
        )

    def _build_ai_tab(self):
        layout = QVBoxLayout(self.ai_tab)
        self.ai_status = QLabel(); self.ai_status.setWordWrap(True); layout.addWidget(self.ai_status)
        self.ai_run = QPushButton("ユニークタグをAIチェック")
        self.ai_run.clicked.connect(self._run_ai_check); layout.addWidget(self.ai_run, 0, Qt.AlignLeft)
        self.ai_progress = QProgressBar(); self.ai_progress.setRange(0, 0); self.ai_progress.hide(); layout.addWidget(self.ai_progress)
        self.ai_result = QPlainTextEdit(); self.ai_result.setReadOnly(True); self.ai_result.setPlaceholderText("AIチェック結果がここに表示されます。画像は送信されず、タグ名のみを送信します。"); layout.addWidget(self.ai_result, 1)
        self._ai_thread = None; self._ai_worker = None
        self._refresh_ai_status()

    def _refresh_ai_status(self):
        base_url = self.config_mgr.ai_base_url if self.config_mgr else ""
        model = self.config_mgr.ai_model if self.config_mgr else ""
        is_local = base_url.lower().startswith(("http://localhost", "http://127.0.0.1", "http://[::1]"))
        has_credentials = bool(self.config_mgr and self.config_mgr.ai_api_key)
        enabled = bool(base_url and model and (has_credentials or is_local))
        self.ai_run.setEnabled(enabled and self._ai_thread is None)
        self.ai_status.setText(
            (f"接続先: {base_url}　モデル: {model}\nタグ名のテキストのみを送信します。画像データは送信しません。"
             if enabled else "AI機能は無効です。設定タブで接続先・モデルを指定してください。外部APIではAPIキーが必要です（ローカルLLMを除く）。")
        )

    def _run_ai_check(self):
        self._refresh_ai_status()
        if not self.ai_run.isEnabled(): return
        tags = sorted({tag for item in self.dataset.items for tag in item.current_tags}, key=str.casefold)
        if not tags:
            QMessageBox.information(self, "タグなし", "チェック対象のタグがありません。"); return
        if not self.config_mgr.ai_base_url.lower().startswith(("http://localhost", "http://127.0.0.1", "http://[::1]")):
            answer = QMessageBox.warning(
                self, "タグデータの送信確認",
                f"ユニークタグ {len(tags)} 件を次のサーバーへ送信します。画像は送信しません。\n\n"
                f"送信先: {self.config_mgr.ai_base_url}\nタグ名にも学習データの情報が含まれる場合があります。実行しますか？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes: return
        self.ai_run.setEnabled(False); self.ai_progress.show(); self.ai_result.setPlainText("AIチェック中…")
        thread = QThread(self); worker = _AIWorker(
            AITagAdvisor(self.config_mgr.ai_api_key, self.config_mgr.ai_model, self.config_mgr.ai_base_url), tags
        )
        worker.moveToThread(thread); thread.started.connect(worker.run); worker.finished.connect(self._finish_ai_check)
        worker.finished.connect(thread.quit); worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater); thread.finished.connect(self._clear_ai_thread)
        self._ai_thread = thread; self._ai_worker = worker; thread.start()

    def _finish_ai_check(self, result, error):
        self.ai_result.setPlainText("AIチェックに失敗しました:\n" + error if error else result)
        self.ai_progress.hide()

    def _clear_ai_thread(self):
        self._ai_thread = None; self._ai_worker = None; self._refresh_ai_status()

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows); table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers); table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return table

    def _items_for(self, tag):
        return [item for item in self.dataset.items if tag in item.current_tags]

    def _fill_images(self, widget, items):
        widget.clear()
        widget.setIconSize(QSize(80, 80))
        for item in items:
            entry = QListWidgetItem(item.filename)
            entry.setData(Qt.UserRole, item)
            try:
                stat = item.image_path.stat()
                key = (str(item.image_path), stat.st_mtime_ns, stat.st_size, 80)
                icon = self._image_icon_cache.get(key)
                if icon is None:
                    reader = QImageReader(str(item.image_path)); reader.setAutoTransform(True)
                    size = reader.size()
                    if size.isValid() and size.width() and size.height():
                        scale = min(80 / size.width(), 80 / size.height())
                        reader.setScaledSize(QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))))
                    image = reader.read()
                    icon = QIcon(QPixmap.fromImage(image)) if not image.isNull() else QIcon()
                    self._image_icon_cache[key] = icon
                    while len(self._image_icon_cache) > self._image_icon_cache_limit:
                        self._image_icon_cache.popitem(last=False)
                else:
                    self._image_icon_cache.move_to_end(key)
                entry.setIcon(icon)
            except OSError:
                pass
            widget.addItem(entry)

    def refresh(self):
        self._refresh_ai_status()
        self._findings_dirty = True
        current_category = self.compare_category.currentData()
        self._populate_compare_categories()
        index = self.compare_category.findData(current_category)
        if index >= 0:
            self.compare_category.setCurrentIndex(index)
        self._refresh_compare_grid()
        if self.subtabs.currentIndex() == 1:
            self.refresh_findings()
