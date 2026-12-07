"""タグクレンジング（タブ6）の「📊 集計・確認」サブタブ（Issue #4 で tag_cleansing_view から分離）。

データセット全体の問題（孤立タグ、表記ゆれ、矛盾、CSV未登録、辞書外タグ、タグの少ない画像、
16ビットのグレースケール画像）を1つの一覧にまとめ、その場でタグの置換・削除と辞書での分類ができる。
"""

from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton,
    QTableWidgetItem, QListWidget, QListWidgetItem, QComboBox, QMessageBox, QHeaderView,
)

from core.tag_dictionary import normalize_tag, tag_sort_key
from core.tag_edit_service import _KeyMemo, remove_tags, replace_tag, tags_on_every_item
from core.tag_quality_checker import (
    ISSUE_CONTRADICTION,
    ISSUE_CSV_UNKNOWN,
    ISSUE_SPACING_VARIANT,
    TagQualityChecker,
    parse_dictionary_category_map,
)
from ui.thumbnails import ThumbnailIconCache, is_grayscale16
from ui.views.tag_cleansing_common import category_classifier, category_labels, make_table, open_image_detail
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from ui.widgets.dictionary_warning import warn_unreadable_dictionary
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from core.i18n import N_, tr


# --- 確認項目（findings）の理由ラベル -------------------------------------------
# core の TagIssue.issue（ISSUE_*）に加え、この画面で付与する理由
REASON_ISOLATED = N_("孤立タグ（1〜2枚）")
REASON_OUTSIDE_DICTIONARY_CSV_KNOWN = N_("辞書外タグ（CSV既知）")
REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN = N_("辞書外タグ（CSV未知）")
REASON_NO_CAPTION = N_("キャプションなし")
REASON_NO_TAGS = N_("タグなし画像")
REASON_FEW_TAGS = N_("タグ数が少ない画像")
REASON_FREQUENCY_ONLY = N_("タグ頻度")
REASON_GRAYSCALE16 = N_("16ビットのグレースケール画像")

# 画像の確認項目のうち「タグ数が少ない画像」に入る理由
REASONS_SPARSE_IMAGE = frozenset({REASON_NO_CAPTION, REASON_NO_TAGS, REASON_FEW_TAGS})
# 詳細欄に出す補足
REASON_ADVICE = {
    REASON_GRAYSCALE16: N_("Pillow で読み込む学習スクリプトやAIへの送信では、ほぼ真っ白な画像になることがあります。"
                           "8ビット（通常のグレースケールやRGB）に変換しておくと安全です。"),
}

REASONS_OUTSIDE_DICTIONARY = frozenset({
    REASON_OUTSIDE_DICTIONARY_CSV_KNOWN, REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN,
})

# 一覧の「種別」列に出す短縮名
REASON_SHORT_LABELS = {
    ISSUE_SPACING_VARIANT: N_("表記ゆれ"),
    ISSUE_CONTRADICTION: N_("矛盾"),
    ISSUE_CSV_UNKNOWN: N_("CSV未登録"),
    REASON_OUTSIDE_DICTIONARY_CSV_KNOWN: N_("辞書外・CSV既知"),
    REASON_OUTSIDE_DICTIONARY_CSV_UNKNOWN: N_("辞書外・CSV未知"),
    REASON_ISOLATED: N_("孤立タグ"),
    REASON_NO_CAPTION: N_("txtなし"),
    REASON_NO_TAGS: N_("タグなし"),
    REASON_FEW_TAGS: N_("タグ数少"),
    REASON_FREQUENCY_ONLY: N_("頻度"),
    REASON_GRAYSCALE16: N_("16bitグレー"),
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
    ("needs_review", N_("確認が必要な項目")),
    ("all_tags", N_("すべてのタグ")),
    ("isolated", N_("孤立タグ")),
    ("sparse_images", N_("タグ数が少ない画像")),
    ("image_format", N_("画像形式の注意")),
    ("spacing_variant", N_("表記ゆれ")),
    ("contradiction", N_("矛盾タグ")),
    ("csv_unknown", N_("CSV未登録タグ")),
    ("outside_dictionary", N_("辞書外タグ")),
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


class FindingsTab(QWidget):
    data_changed = Signal()
    dictionary_saved = Signal()
    refresh_requested = Signal()  # ［更新］ボタン。タブ6全体（画像比較・AIタグ補完を含む）を更新する

    def __init__(self, dataset, undo_stack, config_mgr, suggester=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self.suggester = suggester
        self.checker = TagQualityChecker()
        self.csv_tags = self._load_csv_tags()
        self._image_icon_cache = ThumbnailIconCache(box=80, limit=256)
        self._findings_dirty = True
        # 画像パス → ((更新時刻, サイズ), 16ビットのグレースケールか)。ファイルが変われば調べ直す
        self._grayscale16_cache = {}
        self._build_ui()

    @property
    def findings_dirty(self) -> bool:
        return self._findings_dirty

    def invalidate(self):
        """データが変わったので、次に一覧を表示するときに作り直す。"""
        self._findings_dirty = True

    def _load_csv_tags(self):
        path = getattr(self.suggester, "csv_path", None)
        if not path or not Path(path).is_file():
            return set()
        # TagSuggester already loaded the CSV at application startup.
        return {entry.tag for entry in getattr(self.suggester, "entries", [])}

    def set_suggester(self, suggester):
        self.suggester = suggester
        self.csv_tags = self._load_csv_tags()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        top_widget = QWidget()
        top_widget.setFixedHeight(30)
        top = QHBoxLayout(top_widget)
        top.setContentsMargins(0, 0, 0, 0)
        self.stats_summary = QLabel(tr("データセットを読み込んでください"))
        top.addWidget(self.stats_summary, 1)
        refresh = QPushButton(tr("更新")); refresh.clicked.connect(self.refresh_requested.emit); top.addWidget(refresh)
        layout.addWidget(top_widget)
        filter_widget = QWidget()
        filter_widget.setFixedHeight(30)
        filter_row = QHBoxLayout(filter_widget)
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.addWidget(QLabel(tr("確認項目:")))
        self.finding_filter = QComboBox()
        for key, label in FINDING_FILTERS:
            self.finding_filter.addItem(tr(label), key)
        self.finding_filter.currentIndexChanged.connect(self.refresh_findings)
        filter_row.addWidget(self.finding_filter, 1)
        self.finding_count = QLabel()
        filter_row.addWidget(self.finding_count)
        layout.addWidget(filter_widget)
        split = QSplitter(Qt.Horizontal)
        left = QWidget(); left_layout = QVBoxLayout(left)
        self.findings_table = make_table([tr("種別"), tr("タグ / 画像"), tr("カテゴリ"), tr("枚数"), tr("候補・内容")])
        self.findings_table.setWordWrap(False)
        header = self.findings_table.horizontalHeader()
        for column, width in ((0, 105), (1, 150), (2, 78), (3, 58)):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
            self.findings_table.setColumnWidth(column, width)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.findings_table.itemSelectionChanged.connect(self._show_finding_details)
        left_layout.addWidget(self.findings_table)
        right = QWidget(); right_layout = QVBoxLayout(right)
        self.finding_detail = QLabel(tr("一覧から確認項目を選択してください"))
        self.finding_detail.setWordWrap(True); right_layout.addWidget(self.finding_detail)
        self.finding_images = QListWidget(); self.finding_images.setIconSize(QSize(80, 80))
        self.finding_images.itemDoubleClicked.connect(self._open_finding_image)
        right_layout.addWidget(self.finding_images, 1)
        self.finding_replacement = TagAutocompleteLineEdit(); self.finding_replacement.setPlaceholderText(tr("置換先タグ"))
        if self.suggester: self.finding_replacement.set_suggester(self.suggester)
        right_layout.addWidget(self.finding_replacement)
        actions = QHBoxLayout()
        self.btn_finding_replace = QPushButton(tr("タグを置換")); self.btn_finding_replace.clicked.connect(self._replace_finding_tag)
        self.btn_finding_remove = QPushButton(tr("タグを削除")); self.btn_finding_remove.clicked.connect(self._remove_finding_tag)
        actions.addWidget(self.btn_finding_replace); actions.addWidget(self.btn_finding_remove)
        right_layout.addLayout(actions)
        actions = QHBoxLayout()
        self.btn_finding_dictionary = QPushButton(tr("辞書エディタで分類"))
        self.btn_finding_dictionary.clicked.connect(self._edit_finding_dictionary)
        self.btn_finding_open_image = QPushButton(tr("選択画像を開く"))
        self.btn_finding_open_image.clicked.connect(self._open_finding_image)
        actions.addWidget(self.btn_finding_dictionary); actions.addWidget(self.btn_finding_open_image)
        right_layout.addLayout(actions)
        split.addWidget(left); split.addWidget(right); split.setSizes([760, 440]); layout.addWidget(split, 1)
        split.setStretchFactor(0, 7); split.setStretchFactor(1, 4)

    # ---------------------------------------------------------------- 一覧
    def refresh_findings(self):
        if not hasattr(self, "findings_table"):
            return
        dictionary = self.config_mgr.tag_dictionary_for_display() if self.config_mgr else {}
        stats = self.checker.get_statistics(self.dataset, parse_dictionary_category_map(dictionary))
        classify_category = category_classifier(self.config_mgr)
        labels = category_labels(self.config_mgr)

        def category_label(tag):
            category = classify_category(tag)
            return labels.get(category, category)

        normalized_items = defaultdict(set)
        normalized_variants = defaultdict(set)
        key_of = _KeyMemo(normalize_tag)    # 同じ表記のキーは 1 回だけ求める（1 万枚で 30 万回の呼び出しを減らす）
        for image in self.dataset.items:
            image_path = str(image.image_path)
            for tag in set(image.current_tags):
                key = key_of[tag]
                if key:
                    normalized_items[key].add(image_path)
                    normalized_variants[key].add(tag)
        isolated_count = sum(1 for paths in normalized_items.values() if len(paths) <= 2)
        grayscale16_items = [item for item in self.dataset.items if self._is_grayscale16(item)]
        self.stats_summary.setText(
            tr("画像 {image_count} 枚　|　ユニークタグ {normalized_items_count} 種　|　孤立タグ {isolated_count} 種　|　タグ数5以下 {sparse_images_count} 枚　|　タグなし {empty_images_count} 枚", image_count=stats.image_count, normalized_items_count=len(normalized_items), isolated_count=isolated_count, sparse_images_count=len(stats.sparse_images), empty_images_count=len(stats.empty_images))
            + (tr("　|　16bitグレー {grayscale16_items_count} 枚", grayscale16_items_count=len(grayscale16_items)) if grayscale16_items else "")
            + (tr("　|　JSON辞書なし（辞書外タグは未判定）")
               if not (self.config_mgr and self.config_mgr.tag_dictionary_available) else "")
        )
        tag_findings = {}

        def tag_entry(tag, count):
            key = key_of[tag]
            if not key:
                return None
            existing = tag_findings.get(key)
            if existing is not None:    # 作り直さない（並べ替え 2 回とカテゴリの判定が、同じタグで何度も走っていた）
                return existing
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
                image_findings[key] = {"kind": "image", "image": item, "tag": item.filename, "category": tr("画像"),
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
                candidate_text = tr("タグ数: {tag_count}", tag_count=entry['tag_count'])
            elif not candidate_text:
                candidate_text = tr("出現率 {ratio:.1%}", ratio=entry['count'] / max(1, stats.image_count))
            category = entry.get("category", tr("その他"))
            values = [" / ".join(tr(REASON_SHORT_LABELS.get(reason, reason)) for reason in entry["reasons"]), entry.get("display_tag", entry["tag"]),
                      category, str(entry["count"]), candidate_text]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.UserRole, row)
                    cell.setToolTip("\n".join(tr(reason) for reason in entry["reasons"]))
                elif column == 4:
                    cell.setToolTip(candidate_text)
                self.findings_table.setItem(row, column, cell)
        self.findings_table.blockSignals(False)
        self.finding_count.setText(tr("{visible_count} 件", visible_count=len(visible)))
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

    # ---------------------------------------------------------------- 詳細
    def _current_finding(self):
        row = self.findings_table.currentRow()
        return self._visible_findings[row] if 0 <= row < len(getattr(self, "_visible_findings", [])) else None

    def _clear_finding_details(self):
        self.finding_detail.setText(tr("一覧から確認項目を選択してください"))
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
            advice = [tr(REASON_ADVICE[reason]) for reason in entry["reasons"] if reason in REASON_ADVICE]
            self.finding_detail.setText(
                tr("{tag}\n{reasons}\nタグ数: {tag_count}", tag=entry['tag'], reasons=tr('、').join(tr(reason) for reason in entry['reasons']), tag_count=entry['tag_count'])
                + "".join(f"\n{text}" for text in advice)
            )
            tag_action = False
        else:
            items = [item for item in self.dataset.items
                     if any(normalize_tag(tag) == entry["key"] for tag in item.current_tags)]
            category = entry.get("category", tr("その他"))
            self.finding_detail.setText(
                tr("タグ: {display_tag}\nカテゴリ: {category}\n問題: {reasons}\n該当画像: {items_count} 枚\n候補: {candidates}", display_tag=entry.get('display_tag', entry['tag']), category=category, reasons=tr('、').join(tr(reason) for reason in entry['reasons']), items_count=len(items), candidates=', '.join(entry['candidates']) or tr('なし'))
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

    def _fill_images(self, widget, items):
        widget.clear()
        widget.setIconSize(QSize(80, 80))
        for item in items:
            entry = QListWidgetItem(item.filename)
            entry.setData(Qt.UserRole, item)
            entry.setIcon(self._image_icon_cache.icon(item.image_path))
            widget.addItem(entry)

    # ---------------------------------------------------------------- 編集
    def _open_image_detail(self, item):
        if open_image_detail(self, self.dataset, self.undo_stack, item):
            self.data_changed.emit()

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
        self._finish_finding_edit(len(changed_items), tr("タグを置換"))

    def _remove_finding_tag(self):
        entry, targets = self._finding_targets()
        if not entry or not targets:
            return
        if tags_on_every_item(self.dataset.items, [entry["key"]]):
            QMessageBox.information(self, tr("全画像共通タグ"), tr("全画像に付いているタグは、このタブから削除できません。"))
            return
        with self.undo_stack.record(self.dataset):
            changed_items = remove_tags(targets, [entry["key"]])
        self._finish_finding_edit(len(changed_items), tr("タグを削除"))

    def _edit_finding_dictionary(self):
        entry, _targets = self._finding_targets()
        if not entry or not self.config_mgr.tag_dictionary_available:
            return
        if warn_unreadable_dictionary(self, self.config_mgr):
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, [entry["tag"]], self)
        # 表示の更新は、辞書変更の通知（apply_dataset_change）で各タブが行う
        dialog.dictionary_saved.connect(self.dictionary_saved.emit)
        dialog.exec()

    def _finish_finding_edit(self, count, action):
        self.data_changed.emit()
        QMessageBox.information(
            self, tr("処理完了"), tr("{action}しました。変更画像数: {count} 枚\nCtrl+Zで元に戻せます。", action=action, count=count)
        )


__all__ = ["FINDING_FILTERS", "FindingsTab", "REASON_GRAYSCALE16"]
