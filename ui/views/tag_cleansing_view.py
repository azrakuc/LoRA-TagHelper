"""Dataset-wide tag quality review and batch editing view."""

from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTabWidget, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QListWidget, QListWidgetItem, QLineEdit,
    QComboBox, QMessageBox, QHeaderView, QAbstractItemView,
)

from core.tag_quality_checker import (
    ISSUE_CONTRADICTION,
    ISSUE_CSV_UNKNOWN,
    ISSUE_SPACING_VARIANT,
    TagQualityChecker,
    parse_dictionary_category_map,
)
from core.tag_dictionary import build_category_labels, normalize_tag, tag_sort_key
from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.tag_sorter import TagSorter
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from ui.thumbnails import ThumbnailIconCache, is_grayscale16
from ui.dataset_events import Change
from ui.widgets.thumbnail_grid import ThumbnailGrid
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.views.image_detail_view import ImageDetailDialog
from ui.views.ai_assist_view import AITagAssistView
from core.tag_parser import parse_tags
from core.tag_edit_service import add_tags, remove_tags, replace_tag, tags_on_every_item, unique_tags


# --- 確認項目（findings）の理由ラベル -------------------------------------------
# core の TagIssue.issue（ISSUE_*）に加え、この画面で付与する理由
REASON_ISOLATED = "孤立タグ（1〜2枚）"
REASON_OUTSIDE_DICTIONARY_CSV_KNOWN = "辞書外タグ（CSV既知）"
REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN = "辞書外タグ（CSV未知）"
REASON_NO_CAPTION = "キャプションなし"
REASON_NO_TAGS = "タグなし画像"
REASON_FEW_TAGS = "タグ数が少ない画像"
REASON_FREQUENCY_ONLY = "タグ頻度"
REASON_GRAYSCALE16 = "16ビットのグレースケール画像"

# 画像の確認項目のうち「タグ数が少ない画像」に入る理由
REASONS_SPARSE_IMAGE = frozenset({REASON_NO_CAPTION, REASON_NO_TAGS, REASON_FEW_TAGS})
# 詳細欄に出す補足
REASON_ADVICE = {
    REASON_GRAYSCALE16: ("Pillow で読み込む学習スクリプトやAIへの送信では、ほぼ真っ白な画像になることがあります。"
                         "8ビット（通常のグレースケールやRGB）に変換しておくと安全です。"),
}

REASONS_OUTSIDE_DICTIONARY = frozenset({
    REASON_OUTSIDE_DICTIONARY_CSV_KNOWN, REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN,
})

# 一覧の「種別」列に出す短縮名
REASON_SHORT_LABELS = {
    ISSUE_SPACING_VARIANT: "表記ゆれ",
    ISSUE_CONTRADICTION: "矛盾",
    ISSUE_CSV_UNKNOWN: "CSV未登録",
    REASON_OUTSIDE_DICTIONARY_CSV_KNOWN: "辞書外・CSV既知",
    REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN: "辞書外・CSV未知",
    REASON_ISOLATED: "孤立タグ",
    REASON_NO_CAPTION: "txtなし",
    REASON_NO_TAGS: "タグなし",
    REASON_FEW_TAGS: "タグ数少",
    REASON_FREQUENCY_ONLY: "頻度",
    REASON_GRAYSCALE16: "16bitグレー",
}

# 一覧の並び順（小さいほど上）。項目内で最も優先度の高い理由で並べる
REASON_SORT_PRIORITY = {
    REASON_GRAYSCALE16: 0,  # 学習データとして壊れて見えるため最優先
    ISSUE_CONTRADICTION: 0,
    ISSUE_SPACING_VARIANT: 1,
    ISSUE_CSV_UNKNOWN: 2,
    REASON_OUTSIDE_DICTIONARY_CSV_KNOWN: 3,
    REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN: 3,
    REASON_ISOLATED: 4,
    REASON_NO_TAGS: 5,
    REASON_NO_CAPTION: 6,
    REASON_FEW_TAGS: 7,
    REASON_FREQUENCY_ONLY: 8,
}

# 「確認項目」コンボボックス（キー, 表示名）。表示順はこの並び
FINDING_FILTERS = (
    ("needs_review", "確認が必要な項目"),
    ("all_tags", "すべてのタグ"),
    ("isolated", "孤立タグ"),
    ("sparse_images", "タグ数が少ない画像"),
    ("image_format", "画像形式の注意"),
    ("spacing_variant", "表記ゆれ"),
    ("contradiction", "矛盾タグ"),
    ("csv_unknown", "CSV未登録タグ"),
    ("outside_dictionary", "辞書外タグ"),
)

_FILTER_REQUIRED_REASONS = {
    "isolated": {REASON_ISOLATED},
    "spacing_variant": {ISSUE_SPACING_VARIANT},
    "contradiction": {ISSUE_CONTRADICTION},
    "csv_unknown": {ISSUE_CSV_UNKNOWN},
    "outside_dictionary": REASONS_OUTSIDE_DICTIONARY,
    "sparse_images": REASONS_SPARSE_IMAGE,
    "image_format": {REASON_GRAYSCALE16},
}


def _finding_matches_filter(entry, filter_key) -> bool:
    reasons = entry["reasons"]
    if filter_key == "needs_review":
        return reasons != [REASON_FREQUENCY_ONLY]
    if filter_key == "all_tags":
        return entry["kind"] == "tag"
    required = _FILTER_REQUIRED_REASONS.get(filter_key)
    if required is not None:
        return any(reason in required for reason in reasons)
    return True


class TagCleansingView(QWidget):
    data_changed = Signal()
    dictionary_saved = Signal()
    save_requested = Signal()

    def __init__(self, dataset, undo_stack, config_mgr, suggester=None, parent=None, ai_service=None):
        super().__init__(parent)
        self.ai_service = ai_service
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self.suggester = suggester
        self.checker = TagQualityChecker()
        self.csv_tags = self._load_csv_tags()
        self._image_icon_cache = ThumbnailIconCache(box=80, limit=256)
        self._compare_grid_loaded = False
        self._compare_selected_paths = set()
        self._compare_page = 0
        self._compare_page_size = 80
        self._findings_dirty = True
        # 画像パス → ((更新時刻, サイズ), 16ビットのグレースケールか)。ファイルが変われば調べ直す
        self._grayscale16_cache = {}
        self._init_ui()

    def _category_classifier(self):
        """タグ → カテゴリID（タブ3・4の整列と同じ判定。カテゴリ順にないものは other）。"""
        if self.config_mgr:
            return self.config_mgr.get_sort_category_classifier()
        classify_group = TagSorter.build_group_classifier()

        def classify(tag):
            group = classify_group(tag)
            return group if group in DEFAULT_GROUP_ORDER else "other"
        return classify

    def _category_labels(self):
        # タブ3・4と同じ表示名（Task013）。label のない辞書カテゴリは ID のまま表示する
        return self.config_mgr.get_category_labels() if self.config_mgr else build_category_labels(None)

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
        self.subtabs.addTab(self.compare_tab, "🖼️ 画像比較")
        self.subtabs.addTab(self.stats_tab, "📊 集計・確認")
        self.ai_view = None
        if self.ai_service is not None:
            self.ai_view = AITagAssistView(self.dataset, self.undo_stack, self.ai_service)
            self.ai_view.data_changed.connect(self.data_changed.emit)
            self.ai_view.save_requested.connect(self.save_requested.emit)
            self.subtabs.addTab(self.ai_view, "🤖 AIタグ補完")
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
        # タブ3・4と同じ判定と表示名（JSON辞書のラベル優先、なければ組み込みグループ名）
        self._classify_category = self._category_classifier()
        labels = self._category_labels()
        self.compare_category.blockSignals(True)
        self.compare_category.clear()
        self.compare_category.addItem("全カテゴリ", "__all__")
        try:
            order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else list(DEFAULT_GROUP_ORDER)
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
        # 表示の更新は、辞書変更の通知（apply_dataset_change）でこの画面を含めて行う
        self.dictionary_saved.emit()

    def _open_image_detail(self, item):
        dialog = ImageDetailDialog(item, all_items=self.dataset.items, parent=self)
        # 開いている間の変更をまとめて1回の Undo にする（見ただけなら積まない）
        with self.undo_stack.record(self.dataset) as record:
            dialog.exec()
        if record.changed:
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
        if self._stats_tab_active() and self._findings_dirty:
            self.refresh_findings()
        if self._ai_tab_active():
            self.ai_view.activate()
        self._refresh_compare_grid()

    def _stats_tab_active(self) -> bool:
        return self.subtabs.currentWidget() is self.stats_tab

    def _ai_tab_active(self) -> bool:
        return self.ai_view is not None and self.subtabs.currentWidget() is self.ai_view

    def _on_subtab_changed(self, index):
        if self.subtabs.widget(index) is self.stats_tab and self._findings_dirty:
            self.refresh_findings()
        elif self.ai_view is not None and self.subtabs.widget(index) is self.ai_view:
            self.ai_view.activate()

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
        tags = unique_tags(parse_tags(self.compare_add_tag.text()))
        if not targets:
            QMessageBox.information(self, "画像未選択", "タグを追加する画像を選択してください。")
            return
        if not tags:
            QMessageBox.information(self, "タグ未入力", "追加するタグを入力してください。")
            return
        with self.undo_stack.record(self.dataset):
            changed_items = add_tags(targets, tags)
        if not changed_items:
            self.compare_hint.setText(f"選択した {len(targets)} 枚には入力したタグがすべて付いています。")
            return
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
        # 全画像を選んで、全画像に付いているタグ（トリガーワードなど）を消そうとした場合は止める
        deleting_global_common = (
            {str(item.image_path) for item in targets} == all_paths
            and bool(tags_on_every_item(self.dataset.items, keys))
        )
        if deleting_global_common:
            QMessageBox.information(
                self, "全画像共通タグ", "データセット全体に付いている共通タグは、このタブから削除できません。"
            )
            return
        with self.undo_stack.record(self.dataset):
            changed_items = remove_tags(targets, keys)
        if not changed_items:
            return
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
        for key, label in FINDING_FILTERS:
            self.finding_filter.addItem(label, key)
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
        classify_category = self._category_classifier()
        category_labels = self._category_labels()

        def category_label(tag):
            category = classify_category(tag)
            return category_labels.get(category, category)

        normalized_items = defaultdict(set)
        normalized_variants = defaultdict(set)
        for image in self.dataset.items:
            for tag in set(image.current_tags):
                key = normalize_tag(tag)
                if key:
                    normalized_items[key].add(str(image.image_path))
                    normalized_variants[key].add(tag)
        isolated_count = sum(1 for paths in normalized_items.values() if len(paths) <= 2)
        grayscale16_items = [item for item in self.dataset.items if self._is_grayscale16(item)]
        self.stats_summary.setText(
            f"画像 {stats.image_count} 枚　|　ユニークタグ {len(normalized_items)} 種　|　"
            f"孤立タグ {isolated_count} 種　|　タグ数5以下 {len(stats.sparse_images)} 枚　|　"
            f"タグなし {len(stats.empty_images)} 枚"
            + (f"　|　16bitグレー {len(grayscale16_items)} 枚" if grayscale16_items else "")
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
                "tag": sorted(normalized_variants.get(key, {tag}), key=tag_sort_key)[0],
                "display_tag": " / ".join(sorted(normalized_variants.get(key, {tag}), key=tag_sort_key)),
                "category": category_label(key),
                "count": len(normalized_items.get(key, ())),
                "reasons": [], "candidates": [],
            })
            return entry

        for tag, count in stats.frequency:
            tag_entry(tag, count)
        for key, entry in tag_findings.items():
            if entry["count"] <= 2 and REASON_ISOLATED not in entry["reasons"]:
                entry["reasons"].append(REASON_ISOLATED)
        for issue in self.checker.find_issues(
            self.dataset, self.csv_tags if self.csv_tags else None
        ):
            entry = tag_entry(issue.tag, issue.image_count)
            if entry:
                if issue.issue not in entry["reasons"]:
                    entry["reasons"].append(issue.issue)
                if issue.issue == ISSUE_SPACING_VARIANT:
                    entry["candidates"].extend(
                        value for value in issue.candidates if value not in entry["candidates"]
                    )
        dictionary_available = bool(self.config_mgr and self.config_mgr.tag_dictionary_available)
        if dictionary_available:
            for unknown in self.checker.find_unknown_tags(self.dataset, dictionary, self.csv_tags):
                entry = tag_entry(unknown.tag, unknown.image_count)
                label = REASON_OUTSIDE_DICTIONARY_CSV_KNOWN if unknown.csv_known else REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN
                if entry and label not in entry["reasons"]:
                    entry["reasons"].append(label)

        findings = []
        for entry in tag_findings.values():
            entry["reasons"].sort()
            if not entry["reasons"]:
                entry["reasons"] = [REASON_FREQUENCY_ONLY]
            findings.append(entry)
        image_findings = {}

        def image_entry(item):
            key = str(item.image_path)
            if key not in image_findings:
                image_findings[key] = {"kind": "image", "image": item, "tag": item.filename, "category": "画像",
                                       "count": 1, "tag_count": len(item.current_tags), "reasons": [],
                                       "candidates": []}
            return image_findings[key]

        for item, tag_count in stats.sparse_images:
            reason = (REASON_NO_CAPTION if not item.has_txt
                      else (REASON_NO_TAGS if tag_count == 0 else REASON_FEW_TAGS))
            image_entry(item)["reasons"].append(reason)
        for item in grayscale16_items:
            image_entry(item)["reasons"].append(REASON_GRAYSCALE16)
        findings.extend(image_findings.values())

        filter_key = self.finding_filter.currentData()
        visible = [entry for entry in findings if _finding_matches_filter(entry, filter_key)]
        unknown_priority = len(REASON_SORT_PRIORITY)
        visible.sort(key=lambda entry: (
            min((REASON_SORT_PRIORITY.get(reason, unknown_priority) for reason in entry["reasons"]),
                default=unknown_priority),
            entry["count"], entry["tag"].casefold(),
        ))
        self._visible_findings = visible
        self.findings_table.blockSignals(True)
        self.findings_table.setRowCount(len(visible))
        for row, entry in enumerate(visible):
            candidate_text = ", ".join(entry["candidates"])
            if entry["kind"] == "image":
                candidate_text = f"タグ数: {entry['tag_count']}"
            elif not candidate_text:
                candidate_text = f"出現率 {entry['count'] / max(1, stats.image_count):.1%}"
            category = entry.get("category", "その他")
            values = [" / ".join(REASON_SHORT_LABELS.get(reason, reason) for reason in entry["reasons"]), entry.get("display_tag", entry["tag"]),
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

    def _is_grayscale16(self, item):
        """16ビットのグレースケール画像か（ヘッダーだけを読む。結果はファイルが変わるまで使い回す）。"""
        path = item.image_path
        try:
            stat = path.stat()
        except OSError:
            return False
        signature = (stat.st_mtime_ns, stat.st_size)
        cached = self._grayscale16_cache.get(str(path))
        if cached is None or cached[0] != signature:
            cached = (signature, is_grayscale16(path))
            self._grayscale16_cache[str(path)] = cached
        return cached[1]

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
            advice = [REASON_ADVICE[reason] for reason in entry["reasons"] if reason in REASON_ADVICE]
            self.finding_detail.setText(
                f"{entry['tag']}\n{'、'.join(entry['reasons'])}\nタグ数: {entry['tag_count']}"
                + "".join(f"\n{text}" for text in advice)
            )
            tag_action = False
        else:
            items = [item for item in self.dataset.items
                     if any(normalize_tag(tag) == entry["key"] for tag in item.current_tags)]
            category = entry.get("category", "その他")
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
            tag_action and any(reason in REASONS_OUTSIDE_DICTIONARY for reason in entry["reasons"])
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
        with self.undo_stack.record(self.dataset):
            changed_items = replace_tag(targets, entry["key"], replacement)
        if not changed_items:
            return
        self._finish_finding_edit(len(changed_items), "タグを置換")

    def _remove_finding_tag(self):
        entry, targets = self._finding_targets()
        if not entry or not targets:
            return
        if tags_on_every_item(self.dataset.items, [entry["key"]]):
            QMessageBox.information(self, "全画像共通タグ", "全画像に付いているタグは、このタブから削除できません。")
            return
        with self.undo_stack.record(self.dataset):
            changed_items = remove_tags(targets, [entry["key"]])
        self._finish_finding_edit(len(changed_items), "タグを削除")

    def _edit_finding_dictionary(self):
        entry, _targets = self._finding_targets()
        if not entry or not self.config_mgr.tag_dictionary_available:
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, [entry["tag"]], self)
        dialog.dictionary_saved.connect(self._on_comparison_dictionary_saved)
        dialog.exec()

    def _finish_finding_edit(self, count, action):
        self.data_changed.emit()
        QMessageBox.information(
            self, "処理完了", f"{action}しました。変更画像数: {count} 枚\nCtrl+Zで元に戻せます。"
        )

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows); table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers); table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return table

    def _fill_images(self, widget, items):
        widget.clear()
        widget.setIconSize(QSize(80, 80))
        for item in items:
            entry = QListWidgetItem(item.filename)
            entry.setData(Qt.UserRole, item)
            entry.setIcon(self._image_icon_cache.icon(item.image_path))
            widget.addItem(entry)

    def apply_dataset_change(self, change):
        """データセットの変更を表示に反映する（ui.dataset_events から呼ばれる）。"""
        if change.has(Change.DICTIONARY):
            # AIタグ補完のカテゴリ（辞書・カテゴリ順・問答無用タグ）を作り直す
            if self.ai_view is not None:
                self.ai_view.settings_changed()
            elif self.ai_service is not None:
                self.ai_service.refresh_categories()
        self.refresh()

    def refresh(self):
        self._findings_dirty = True
        current_category = self.compare_category.currentData()
        self._populate_compare_categories()
        index = self.compare_category.findData(current_category)
        if index >= 0:
            self.compare_category.setCurrentIndex(index)
        self._refresh_compare_grid()
        if self._stats_tab_active():
            self.refresh_findings()
        if self.ai_view is not None:
            self.ai_view.refresh()
