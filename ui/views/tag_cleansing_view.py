"""Dataset-wide tag quality review and batch editing view."""

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QObject, QThread, QSize, QTimer
from PySide6.QtGui import QPixmap, QIcon, QImageReader
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTabWidget, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QListWidget, QListWidgetItem, QLineEdit,
    QComboBox, QSpinBox, QMessageBox, QHeaderView, QAbstractItemView, QFormLayout,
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
        self._init_ui()

    def _load_csv_tags(self):
        path = getattr(self.suggester, "csv_path", None)
        if not path or not Path(path).is_file():
            return set()
        # TagSuggester already loaded the CSV at application startup.
        return {entry.tag for entry in getattr(self.suggester, "entries", [])}

    def _init_ui(self):
        layout = QVBoxLayout(self)
        self.subtabs = QTabWidget()
        self.compare_tab = QWidget(); self._build_compare_tab()
        self.stats_tab = QWidget(); self._build_stats_tab()
        self.issues_tab = QWidget(); self._build_issues_tab()
        self.bulk_tab = QWidget(); self._build_bulk_tab()
        self.unknown_tab = QWidget(); self._build_unknown_tab()
        self.ai_tab = QWidget(); self._build_ai_tab()
        self.subtabs.addTab(self.compare_tab, "🖼️ 画像比較")
        self.subtabs.addTab(self.stats_tab, "📊 集計")
        self.subtabs.addTab(self.issues_tab, "🔎 タイポ・矛盾")
        self.subtabs.addTab(self.bulk_tab, "🧹 一括操作")
        self.subtabs.addTab(self.unknown_tab, "📖 辞書外タグ")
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
        self.compare_table = self._table(["タグ", "含む画像", "不足画像", "比較結果"])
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
        self.compare_remove_button = QPushButton("比較表で選択したタグを選択画像から削除")
        self.compare_remove_button.clicked.connect(self._remove_compared_tags)
        right_layout.addWidget(self.compare_remove_button)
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
        available = set(self._compare_tag_categories.values()) | set(categories)
        ordered = [category for category in order if category in available]
        ordered.extend(sorted(category for category in available if category not in ordered))
        for category in ordered:
            self.compare_category.addItem(labels.get(category, category), category)
        self.compare_category.setCurrentIndex(0)
        self.compare_category.blockSignals(False)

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
        """Load image thumbnails the first time this tab is opened."""
        self._compare_grid_loaded = True
        self.refresh()

    def _on_subtab_changed(self, index):
        if index == 1:
            stats = getattr(self, "_current_stats", None)
            if stats:
                self._fill_images(self.stats_images, [item for item, _ in stats.sparse_images])

    def _update_comparison(self):
        selected = [item for item in self.dataset.items if str(item.image_path) in self._compare_selected_paths]
        count = len(selected)
        self.compare_selection_label.setText(f"選択中: {count} 枚　|　タグ差分を画像間で比較")
        if count < 2:
            self.compare_hint.setText("画像を2枚以上選ぶと、共通タグと画像ごとの差分を表示します。")
            self.compare_table.setRowCount(0)
            return
        per_image = []
        names_by_tag = {}
        category = self.compare_category.currentData()
        for image in selected:
            present = {}
            for tag in image.current_tags:
                key = normalize_tag(tag)
                if key and (category == "__all__" or self._compare_tag_categories.get(key, "other") == category):
                    present[key] = tag
                    names_by_tag.setdefault(key, set()).add(tag)
            per_image.append(set(present))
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
            values = [tag_label, str(present_count), str(count - present_count),
                      "全画像共通" if present_count == count else "差分あり"]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.UserRole, key)
                if col == 3:
                    cell.setForeground(Qt.green if present_count == count else Qt.yellow)
                self.compare_table.setItem(row, col, cell)
        common = sum(1 for value in frequencies.values() if value == count)
        diff = len(frequencies) - common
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
        self.refresh()
        self.data_changed.emit()
        QMessageBox.information(
            self, "処理完了", f"{action}しました。変更画像数: {image_count} 枚\nCtrl+Zで元に戻せます。"
        )

    def _build_stats_tab(self):
        layout = QVBoxLayout(self.stats_tab)
        top = QHBoxLayout()
        self.stats_summary = QLabel("データセットを読み込んでください")
        top.addWidget(self.stats_summary, 1)
        refresh = QPushButton("更新"); refresh.clicked.connect(self.refresh); top.addWidget(refresh)
        layout.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left); left_layout.addWidget(QLabel("タグ出現頻度（共通タグは情報表示のみ）"))
        self.frequency_table = self._table(["タグ", "画像数", "出現率", "カテゴリ"])
        self.frequency_table.itemSelectionChanged.connect(self._show_frequency_images)
        left_layout.addWidget(self.frequency_table)
        right = QWidget(); right_layout = QVBoxLayout(right); right_layout.addWidget(QLabel("該当画像"))
        self.stats_images = QListWidget(); self.stats_images.setIconSize(QSize(72, 72)); right_layout.addWidget(self.stats_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([600, 400]); layout.addWidget(split)
        self.frequency_table.itemSelectionChanged.connect(self._show_frequency_images)

    def _build_issues_tab(self):
        layout = QVBoxLayout(self.issues_tab)
        row = QHBoxLayout(); row.addWidget(QLabel("表記ゆれ・矛盾タグ・Danbooru CSV未登録タグを検出します。"), 1)
        button = QPushButton("検出開始"); button.clicked.connect(self.refresh_issues); row.addWidget(button); layout.addLayout(row)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left)
        self.issues_table = self._table(["タグ", "問題", "画像数", "修正候補"])
        self.issues_table.itemSelectionChanged.connect(self._show_issue_images)
        ll.addWidget(self.issues_table)
        actions = QHBoxLayout(); self.issue_replacement = QLineEdit(); self.issue_replacement.setPlaceholderText("置換先タグ（空欄で削除）")
        self.btn_replace_issue = QPushButton("選択タグを一括修正"); self.btn_replace_issue.clicked.connect(self._apply_issue)
        actions.addWidget(self.issue_replacement, 1); actions.addWidget(self.btn_replace_issue); ll.addLayout(actions)
        right = QWidget(); rl = QVBoxLayout(right); rl.addWidget(QLabel("該当画像")); self.issue_images = QListWidget(); rl.addWidget(self.issue_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([700, 350]); layout.addWidget(split)

    def _build_bulk_tab(self):
        layout = QVBoxLayout(self.bulk_tab)
        form = QFormLayout()
        self.bulk_tag = QLineEdit(); self.bulk_tag.setPlaceholderText("操作するタグ")
        if self.suggester and hasattr(self.bulk_tag, "set_suggester"): self.bulk_tag.set_suggester(self.suggester)
        self.filter_mode = QComboBox(); self.filter_mode.addItems(["全画像", "指定タグを含む", "指定タグを含まない", "タグ数レンジ"])
        self.filter_tag = QLineEdit(); self.filter_tag.setPlaceholderText("絞り込みタグ")
        range_row = QWidget(); rh = QHBoxLayout(range_row); rh.setContentsMargins(0,0,0,0)
        self.min_tags = QSpinBox(); self.min_tags.setRange(0, 9999); self.min_tags.setPrefix("最小 ")
        self.max_tags = QSpinBox(); self.max_tags.setRange(0, 9999); self.max_tags.setValue(5); self.max_tags.setPrefix("最大 ")
        rh.addWidget(self.min_tags); rh.addWidget(self.max_tags)
        form.addRow("対象タグ", self.bulk_tag); form.addRow("対象画像条件", self.filter_mode); form.addRow("条件タグ", self.filter_tag); form.addRow("タグ数", range_row)
        layout.addLayout(form)
        actions = QHBoxLayout(); add = QPushButton("条件に一致する画像へ追加"); add.clicked.connect(lambda: self._run_bulk("add"))
        remove = QPushButton("条件に一致する画像から除去"); remove.clicked.connect(lambda: self._run_bulk("remove"))
        actions.addWidget(add); actions.addWidget(remove); layout.addLayout(actions)
        self.bulk_summary = QLabel("データセットを読み込んでください"); layout.addWidget(self.bulk_summary)
        self.bulk_images = QListWidget(); layout.addWidget(self.bulk_images, 1)
        self.filter_mode.currentIndexChanged.connect(self._update_filter_controls); self._update_filter_controls()

    def _build_unknown_tab(self):
        layout = QVBoxLayout(self.unknown_tab)
        row = QHBoxLayout(); self.unknown_hint = QLabel("現在のJSON辞書に登録されていないタグ"); row.addWidget(self.unknown_hint, 1)
        detect = QPushButton("再検出"); detect.clicked.connect(self.refresh_unknown); row.addWidget(detect); layout.addLayout(row)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left)
        self.unknown_table = self._table(["タグ", "画像数", "Danbooru CSV"]); self.unknown_table.itemSelectionChanged.connect(self._show_unknown_images); ll.addWidget(self.unknown_table)
        actions = QHBoxLayout(); self.btn_dictionary_edit = QPushButton("辞書エディタで開く"); self.btn_dictionary_edit.clicked.connect(self._open_dictionary_editor)
        self.btn_unknown_remove = QPushButton("データセットから一括削除"); self.btn_unknown_remove.clicked.connect(self._remove_unknown)
        actions.addWidget(self.btn_dictionary_edit); actions.addWidget(self.btn_unknown_remove); ll.addLayout(actions)
        right = QWidget(); rl = QVBoxLayout(right); rl.addWidget(QLabel("該当画像")); self.unknown_images = QListWidget(); rl.addWidget(self.unknown_images)
        split.addWidget(left); split.addWidget(right); split.setSizes([700, 350]); layout.addWidget(split)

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
        current_category = self.compare_category.currentData()
        self._populate_compare_categories()
        index = self.compare_category.findData(current_category)
        if index >= 0:
            self.compare_category.setCurrentIndex(index)
        self._refresh_compare_grid()
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        stats = self.checker.get_statistics(self.dataset, parse_dictionary_category_map(dictionary))
        self.stats_summary.setText(
            f"画像 {stats.image_count} 枚　|　ユニークタグ {stats.unique_tag_count} 種　|　"
            f"孤立タグ（1〜2枚） {stats.isolated_tag_count} 種　|　タグ数5以下 {len(stats.sparse_images)} 枚　|　"
            f"タグなし画像 {len(stats.empty_images)} 枚"
        )
        self.frequency_table.blockSignals(True)
        self.frequency_table.setRowCount(len(stats.frequency))
        category_map = parse_dictionary_category_map(dictionary)
        for row, (tag, count) in enumerate(stats.frequency):
            values = [tag, str(count), f"{count / stats.image_count:.1%}" if stats.image_count else "0%",
                      category_map.get(normalize_tag(tag), "その他")]
            for col, value in enumerate(values): self.frequency_table.setItem(row, col, QTableWidgetItem(value))
        self.frequency_table.blockSignals(False)
        self._current_stats = stats
        self.refresh_issues(); self.refresh_unknown()

    def _show_frequency_images(self):
        row = self.frequency_table.currentRow()
        self._fill_images(self.stats_images, self._items_for(self.frequency_table.item(row, 0).text()) if row >= 0 else [])

    def refresh_issues(self):
        issues = self.checker.find_issues(self.dataset, self.csv_tags if self.csv_tags else None)
        self.issues_table.setRowCount(len(issues)); self._issues = issues
        for row, issue in enumerate(issues):
            values = [issue.tag, issue.issue, str(issue.image_count), ", ".join(issue.candidates)]
            for col, value in enumerate(values): self.issues_table.setItem(row, col, QTableWidgetItem(value))

    def _selected_issue(self):
        row = self.issues_table.currentRow()
        return self._issues[row] if 0 <= row < len(getattr(self, "_issues", [])) else None

    def _show_issue_images(self):
        issue = self._selected_issue()
        self._fill_images(self.issue_images, self._items_for(issue.tag) if issue else [])
        if issue and issue.candidates: self.issue_replacement.setText(issue.candidates[0])

    def _apply_issue(self):
        issue = self._selected_issue(); replacement = self.issue_replacement.text().strip()
        if not issue: return
        if replacement == issue.tag: return
        targets = self._items_for(issue.tag)
        if not targets: return
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_replace_tag(self.dataset, issue.tag, replacement, targets)
        self._after_mutation(changed, "タグを修正")

    def _update_filter_controls(self):
        mode = self.filter_mode.currentIndex()
        self.filter_tag.setEnabled(mode in (1, 2)); self.min_tags.setEnabled(mode == 3); self.max_tags.setEnabled(mode == 3)

    def _bulk_targets(self):
        mode = self.filter_mode.currentIndex(); condition = normalize_tag(self.filter_tag.text())
        if mode in (1, 2) and not condition: return []
        result = []
        for item in self.dataset.items:
            normalized = {normalize_tag(tag) for tag in item.current_tags}
            if mode == 1 and condition not in normalized: continue
            if mode == 2 and condition in normalized: continue
            if mode == 3 and not self.min_tags.value() <= len(item.current_tags) <= self.max_tags.value(): continue
            result.append(item)
        return result

    def _run_bulk(self, operation):
        tag = self.bulk_tag.text().strip()
        if not tag:
            QMessageBox.information(self, "タグ未入力", "対象タグを入力してください。"); return
        targets = self._bulk_targets()
        if self.filter_mode.currentIndex() in (1, 2) and not self.filter_tag.text().strip():
            QMessageBox.information(self, "条件タグ未入力", "絞り込みに使うタグを入力してください。"); return
        matching = [item for item in targets if (not any(normalize_tag(t) == normalize_tag(tag) for t in item.current_tags) if operation == "add" else tag in item.current_tags)]
        if operation == "remove" and matching and all(sum(tag in item.current_tags for item in self.dataset.items) == len(self.dataset.items) for _ in (0,)):
            QMessageBox.information(self, "全画像共通タグ", "全画像に付いているタグは、このタブから削除できません。"); return
        if not matching: self.bulk_summary.setText(f"条件一致 {len(targets)} 枚 / 変更対象 0 枚"); return
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_add_tag(self.dataset, tag, targets) if operation == "add" else sum(self.checker.bulk_remove_tag(self.dataset, tag, [item]) for item in targets)
        self.bulk_summary.setText(f"条件一致 {len(targets)} 枚 / 変更 {changed} 枚")
        self._fill_images(self.bulk_images, targets)
        self._after_mutation(changed, "タグを追加" if operation == "add" else "タグを除去")

    def refresh_unknown(self):
        dictionary = self.config_mgr.load_tag_dictionary_data() if self.config_mgr else {}
        available = bool(self.config_mgr and self.config_mgr.tag_dictionary_available)
        self.unknown_hint.setText(
            "現在のJSON辞書に登録されていないタグ" if available
            else "JSON辞書が未設定または見つからないため、辞書外タグを判定できません。"
        )
        unknown = self.checker.find_unknown_tags(self.dataset, dictionary, self.csv_tags) if available else []
        self._unknown = unknown; self.unknown_table.setRowCount(len(unknown))
        for row, entry in enumerate(unknown):
            for col, value in enumerate((entry.tag, str(entry.image_count), "既知" if entry.csv_known else "未知")):
                self.unknown_table.setItem(row, col, QTableWidgetItem(value))

    def _selected_unknown(self):
        row = self.unknown_table.currentRow()
        return self._unknown[row] if 0 <= row < len(getattr(self, "_unknown", [])) else None

    def _show_unknown_images(self):
        entry = self._selected_unknown(); self._fill_images(self.unknown_images, self._items_for(entry.tag) if entry else [])

    def _open_dictionary_editor(self):
        entry = self._selected_unknown()
        if not entry: return
        if not self.config_mgr.tag_dictionary_available:
            QMessageBox.information(self, "JSON辞書が未設定", "設定でJSON辞書を作成・選択してください。"); return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, [entry.tag], self)
        dialog.dictionary_saved.connect(self.refresh)
        dialog.exec()

    def _remove_unknown(self):
        entry = self._selected_unknown()
        if not entry: return
        if len(self._items_for(entry.tag)) == len(self.dataset.items):
            QMessageBox.information(self, "全画像共通タグ", "全画像共通タグはここから削除できません。"); return
        targets = self._items_for(entry.tag)
        self.backup_mgr.push_undo_state(self.dataset)
        changed = self.checker.bulk_remove_tag(self.dataset, entry.tag, targets)
        self._after_mutation(changed, "辞書外タグを削除")

    def _after_mutation(self, changed, action):
        if not changed:
            return
        self.refresh(); self.data_changed.emit()
        QMessageBox.information(self, "処理完了", f"{action}しました。変更画像数: {changed} 枚\nCtrl+Zで元に戻せます。")
