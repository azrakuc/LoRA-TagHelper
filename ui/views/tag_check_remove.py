"""タグ整理（タブ2）の「🧽 不要タグ削除」サブタブ。

作業メモ用のタグ（例: zxzx）の消し忘れなど、要らないタグをデータセット全体からまとめて消す。
辞書にないタグ（「その他」）の整理は、要チェックタグの確認と同じ流れで行うのでタブ2に置く。
一覧はタブ3・4と同じカテゴリ分けで、最初は「その他」（辞書で分類されないタグ）を表示する。
ほかのカテゴリのタグや、一覧に出ていないタグも、カテゴリの切り替えや直接入力で対象にできる。

- 一致判定はタブ6の削除と同じ（大文字・小文字、アンダースコアと空白の違いを無視）。
- 1回の削除は Ctrl+Z 1回で戻せる。ファイルへの書き込みはタブ3・4の保存で行う。
- 消したタグは削除履歴（タブ5）に記録する。
- 全画像に付いているタグも消せる（タブ6の削除とは違い、強い警告を出したうえで許す）。
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.i18n import tr
from core.tag_dictionary import normalize_tag
from core.tag_edit_service import remove_tags_with_history, tag_usage, tags_on_every_item
from core.tag_parser import parse_tags
from ui.style import mark_tag_list
from ui.views.tag_cleansing_common import category_classifier, category_labels, make_table, open_image_detail
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.widgets.thumbnail_grid import ThumbnailGrid
from ui.widgets.translation_ui import (
    TRANSLATION_ROLE, dictionary_translations, make_translate_button, save_translation,
    translate_missing, translation_item, update_translate_button,
)

ALL_CATEGORIES = "__all__"
DEFAULT_CATEGORY = "other"
# 対象画像のサムネイルは多すぎると重いので、この枚数までにする
MAX_PREVIEW_IMAGES = 120


class RemoveTagsTab(QWidget):
    data_changed = Signal()
    # 「次回からも自動で消す」: 問答無用の削除タグに足す表記（完全一致なので、見つかった表記をすべて渡す）
    always_delete_requested = Signal(list)
    dictionary_changed = Signal()  # 「訳」を手で直して JSON辞書に保存した

    def __init__(self, dataset, undo_stack, config_mgr, suggester=None, history_mgr=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self.history_mgr = history_mgr
        self._usage = {}       # key → TagUsage（データセット全体）
        self._targets = []     # 削除対象のキー（選んだ順）
        self._labels = {}
        self._build_ui()
        if suggester:
            self.set_suggester(suggester)

    def set_suggester(self, suggester):
        self.direct_input.set_suggester(suggester)

    # ---------------------------------------------------------------- 画面
    def _build_ui(self):
        layout = QVBoxLayout(self)
        intro = QLabel(tr("要らないタグ（作業メモ用のタグの消し忘れなど）を、データセット全体からまとめて削除します。"
                          "最初は「その他」（辞書で分類されないタグ）を表示します。"))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr("カテゴリ:")))
        self.category_combo = QComboBox()
        self.category_combo.currentIndexChanged.connect(self._populate_table)
        controls.addWidget(self.category_combo)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(tr("タグで絞り込み"))
        self.filter_edit.textChanged.connect(self._populate_table)
        controls.addWidget(self.filter_edit, 1)
        self.translate_button = make_translate_button()
        self.translate_button.clicked.connect(self._auto_translate)
        controls.addWidget(self.translate_button)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Horizontal)

        # 左: タグの一覧（チェックで削除対象に入れる）
        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.table_label = QLabel()
        left_layout.addWidget(self.table_label)
        self.table = make_table([tr("タグ"), tr("訳"), tr("カテゴリ"), tr("付与画像")])
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._on_table_item_changed)
        left_layout.addWidget(self.table)
        direct_row = QHBoxLayout()
        self.direct_input = TagAutocompleteLineEdit()
        self.direct_input.setPlaceholderText(tr("タグを直接入力（カンマ区切り可。どのカテゴリのタグでも可）"))
        self.direct_input.returnPressed.connect(self._add_direct_input)
        direct_button = QPushButton(tr("削除対象に追加"))
        direct_button.clicked.connect(self._add_direct_input)
        direct_row.addWidget(self.direct_input, 1)
        direct_row.addWidget(direct_button)
        left_layout.addLayout(direct_row)

        # 右: 削除対象と、対象の画像
        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.target_label = QLabel()
        right_layout.addWidget(self.target_label)
        self.target_list = QListWidget()
        mark_tag_list(self.target_list)
        self.target_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.target_list.setMaximumHeight(150)
        right_layout.addWidget(self.target_list)
        target_buttons = QHBoxLayout()
        remove_target = QPushButton(tr("選んだタグを対象から外す"))
        remove_target.clicked.connect(self._remove_selected_targets)
        clear_targets = QPushButton(tr("対象をすべて外す"))
        clear_targets.clicked.connect(self._clear_targets)
        target_buttons.addWidget(remove_target)
        target_buttons.addWidget(clear_targets)
        target_buttons.addStretch()
        right_layout.addLayout(target_buttons)
        self.images_label = QLabel()
        right_layout.addWidget(self.images_label)
        self.grid = ThumbnailGrid(thumb_size=90, show_confirm=False)
        self.grid.item_double_clicked.connect(self._open_image_detail)
        right_layout.addWidget(self.grid, 1)
        self.always_check = QCheckBox(tr("次回からも自動で消す（問答無用の削除タグに登録）"))
        self.always_check.setToolTip(tr("フォルダを読み込んだときに、確認なしで自動削除されるようになります。\n"
                                        "登録は完全一致なので、見つかった表記をすべて登録します。タブ7で外せます。"))
        right_layout.addWidget(self.always_check)
        self.delete_button = QPushButton(tr("🗑 選んだタグを全データから削除"))
        self.delete_button.setObjectName("dangerBtn")
        self.delete_button.clicked.connect(self._delete_targets)
        right_layout.addWidget(self.delete_button)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([550, 550])
        layout.addWidget(splitter, 1)
        self._populate_categories()
        self._update_targets_view()

    # ---------------------------------------------------------------- 更新
    def refresh(self):
        """集計をやり直す（カテゴリの選択と、まだ残っている削除対象は保つ）。"""
        current = self.category_combo.currentData()
        self._populate_categories()
        index = self.category_combo.findData(current) if current else -1
        if index >= 0:
            self.category_combo.blockSignals(True)
            self.category_combo.setCurrentIndex(index)
            self.category_combo.blockSignals(False)
        self._usage = {u.key: u for u in tag_usage(self.dataset.items, self._classify)}
        self._targets = [key for key in self._targets if key in self._usage]
        self._populate_table()
        self._update_targets_view()

    def reset(self):
        """別のデータセットを読み込んだ: 削除対象と「次回からも自動で消す」を初期状態に戻す。"""
        self._targets = []
        self.always_check.setChecked(False)
        self.direct_input.clear()

    def _populate_categories(self):
        # タブ3・4・画像比較と同じ判定と表示名
        self._classify = category_classifier(self.config_mgr)
        self._labels = category_labels(self.config_mgr)
        try:
            order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else list(DEFAULT_GROUP_ORDER)
        except Exception:
            order = list(DEFAULT_GROUP_ORDER)
        if DEFAULT_CATEGORY not in order:
            order = list(order) + [DEFAULT_CATEGORY]
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem(tr("全カテゴリ"), ALL_CATEGORIES)
        for category in order:
            self.category_combo.addItem(self._category_label(category), category)
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(DEFAULT_CATEGORY)))
        self.category_combo.blockSignals(False)

    def _category_label(self, category):
        return self._labels.get(category, category)

    def _visible_usages(self):
        category = self.category_combo.currentData()
        query = normalize_tag(self.filter_edit.text())
        return [u for u in self._usage.values()
                if (category in (None, ALL_CATEGORIES) or u.category == category)
                and (not query or query in u.key)]

    def _populate_table(self):
        usages = self._visible_usages()
        translations = dictionary_translations()
        read_only = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        self.table.blockSignals(True)
        self.table.setRowCount(len(usages))
        for row, usage in enumerate(usages):
            tag_cell = QTableWidgetItem(usage.label)
            tag_cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            tag_cell.setCheckState(Qt.Checked if usage.key in self._targets else Qt.Unchecked)
            tag_cell.setData(Qt.UserRole, usage.key)
            names = [item.filename for item in usage.items[:20]]
            if usage.count > 20:
                names.append(tr("ほか {count} 枚", count=usage.count - 20))
            tag_cell.setToolTip("\n".join(names))
            count_cell = QTableWidgetItem()
            count_cell.setData(Qt.DisplayRole, usage.count)
            count_cell.setTextAlignment(Qt.AlignCenter)
            count_cell.setFlags(read_only)
            category_cell = QTableWidgetItem(self._category_label(usage.category))
            category_cell.setFlags(read_only)
            self.table.setItem(row, 0, tag_cell)
            self.table.setItem(row, 1, translation_item(usage.variants[0], translations))
            self.table.setItem(row, 2, category_cell)
            self.table.setItem(row, 3, count_cell)
        self.table.blockSignals(False)
        update_translate_button(self.translate_button)
        self.table_label.setText(tr("{count} 種のタグ（付与画像の少ない順。チェックしたタグが削除対象になります）",
                                    count=len(usages)))

    # ---------------------------------------------------------------- 削除対象
    def _on_table_item_changed(self, cell):
        if cell.column() == 1:
            # 「訳」を手で直した: JSON辞書に保存する（確定直後に表を作り直さないよう、後で更新する）
            saved = save_translation(self, cell.data(TRANSLATION_ROLE), cell.text())
            QTimer.singleShot(0, self._populate_table)
            if saved:
                self.dictionary_changed.emit()
            return
        if cell.column() != 0:
            return
        key = cell.data(Qt.UserRole)
        if cell.checkState() == Qt.Checked and key not in self._targets:
            self._targets.append(key)
        elif cell.checkState() != Qt.Checked and key in self._targets:
            self._targets.remove(key)
        self._update_targets_view()

    def _auto_translate(self):
        """表示中のタグのうち、訳のないものを自動翻訳で訳す。"""
        if translate_missing(self, [usage.key for usage in self._visible_usages()]):
            self._populate_table()

    def _add_direct_input(self):
        keys = [normalize_tag(tag) for tag in parse_tags(self.direct_input.text())]
        keys = [key for key in dict.fromkeys(keys) if key]
        if not keys:
            return
        missing = [key for key in keys if key not in self._usage]
        for key in keys:
            if key in self._usage and key not in self._targets:
                self._targets.append(key)
        self.direct_input.clear()
        self._populate_table()
        self._update_targets_view()
        if missing:
            QMessageBox.information(self, tr("タグが見つかりません"),
                                    tr("データセットに次のタグはありません:\n{tags}", tags=", ".join(missing)))

    def _remove_selected_targets(self):
        keys = {item.data(Qt.UserRole) for item in self.target_list.selectedItems()}
        if not keys:
            return
        self._targets = [key for key in self._targets if key not in keys]
        self._populate_table()
        self._update_targets_view()

    def _clear_targets(self):
        self._targets = []
        self._populate_table()
        self._update_targets_view()

    def _affected_items(self):
        keys = set(self._targets)
        return [item for item in self.dataset.items
                if any(normalize_tag(tag) in keys for tag in item.current_tags)]

    def _update_targets_view(self):
        self.target_list.clear()
        for key in self._targets:
            usage = self._usage[key]
            entry = QListWidgetItem(tr("{tag}（{category}）: {count} 枚", tag=usage.label,
                                       category=self._category_label(usage.category), count=usage.count))
            entry.setData(Qt.UserRole, key)
            self.target_list.addItem(entry)
        affected = self._affected_items() if self._targets else []
        self.target_label.setText(tr("削除対象: {tags} タグ / {images} 枚", tags=len(self._targets), images=len(affected)))
        shown = affected[:MAX_PREVIEW_IMAGES]
        # 対象のタグを強調表示する。画像の「選択」はこのサブタブでは使わないので隠す（拡大ボタンは残す）
        self.grid.set_items(shown, target_tag=self._usage[self._targets[0]].variants[0] if self._targets else "")
        for card in self.grid.cards:
            card.chk_select.hide()
        if len(affected) > len(shown):
            self.images_label.setText(tr("対象の画像（先頭 {shown} 枚を表示。ほか {rest} 枚）。ダブルクリックで詳細を開きます",
                                         shown=len(shown), rest=len(affected) - len(shown)))
        else:
            self.images_label.setText(tr("対象の画像。ダブルクリックで詳細を開きます"))
        self.delete_button.setEnabled(bool(self._targets))

    # ---------------------------------------------------------------- 削除
    def _delete_targets(self):
        if not self._targets:
            return
        usages = [self._usage[key] for key in self._targets]
        affected = self._affected_items()
        lines = "\n".join(tr("・{tag}: {count} 枚", tag=u.label, count=u.count) for u in usages[:15])
        if len(usages) > 15:
            lines += "\n" + tr("…ほか {count} タグ", count=len(usages) - 15)
        message = tr("次のタグを、{images} 枚の画像から削除します。\n\n{lines}", images=len(affected), lines=lines)
        on_every = tags_on_every_item(self.dataset.items, self._targets)
        icon = QMessageBox.Question
        if on_every:
            labels = ", ".join(self._usage[key].label for key in self._targets if key in on_every)
            message += "\n\n" + tr("⚠ 次のタグは全部の画像に付いています。トリガーワードではありませんか？\n{tags}", tags=labels)
            icon = QMessageBox.Warning
        message += "\n\n" + tr("保存するまでファイルは変わりません。Ctrl+Z で元に戻せます。")
        box = QMessageBox(icon, tr("不要タグの削除"), message, QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No if on_every else QMessageBox.Yes)
        if box.exec() != QMessageBox.Yes:
            return

        with self.undo_stack.record(self.dataset):
            records = remove_tags_with_history(affected, self._targets)
        if records and self.history_mgr and self.dataset.folder_path:
            self.history_mgr.add_records(str(self.dataset.folder_path), records)
        registered = []
        if self.always_check.isChecked():
            registered = sorted({variant for u in usages for variant in u.variants})
            self.always_delete_requested.emit(registered)
        changed = len({record["filename"] for record in records})
        self._targets = []
        self.always_check.setChecked(False)
        self.data_changed.emit()
        message = tr("{tags} 種のタグを削除しました。変更画像数: {count} 枚\nCtrl+Zで元に戻せます。",
                     tags=len(usages), count=changed)
        if registered:
            message += "\n" + tr("問答無用の削除タグに登録しました: {tags}", tags=", ".join(registered))
        QMessageBox.information(self, tr("処理完了"), message)

    def _open_image_detail(self, item):
        if open_image_detail(self, self.dataset, self.undo_stack, item):
            self.data_changed.emit()


__all__ = ["RemoveTagsTab"]
