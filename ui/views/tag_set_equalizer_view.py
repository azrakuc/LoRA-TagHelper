"""Copy a tag set from one image to multiple images in the active dataset."""

from typing import List, Optional

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView,
)

from core.undo_stack import UndoStack
from ui.dataset_events import Change
from core.config_manager import ConfigManager
from core.dataset import DatasetModel, ImageItem
from core.default_tag_dict import DEFAULT_TAG_GROUPS
from core.tag_dictionary import build_category_labels, normalize_tag
from core.tag_parser import parse_tags
from core.tag_edit_service import add_tags
from core.tag_sorter import TagSorter
from ui.thumbnails import ThumbnailIconCache
from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit
from ui.style import LABEL_MUTED, set_label_role
from core.i18n import tr


class TagSetEqualizerView(QWidget):
    data_changed = Signal(int, int)  # changed count, skipped-without-caption count
    save_requested = Signal()
    reload_requested = Signal()
    external_editor_requested = Signal()

    def __init__(self, dataset: DatasetModel, undo_stack: UndoStack,
                 config_mgr: Optional[ConfigManager] = None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        self._copied_tags: Optional[List[str]] = None
        self._copied_from_path: Optional[str] = None
        # 表の両側（コピー元・適用先）で全画像を表示するため上限なしで保持する
        self._thumbnail_cache = ThumbnailIconCache(box=64, limit=None, fit_to_box=True)
        self._populated_paths = {}
        self._items_by_path = {}
        self._pasted_target_paths = set()
        self._reload_dictionary_categories()
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        intro = QLabel(
            tr("コピー元1枚から選んだカテゴリのタグを複数画像に追加します。"
            "コピー前に対象タグを編集できます。適用先の既存タグは残り、重複タグは追加されません。\n"
            "緑色の行と ✓ は今回タグを追加した画像です。txt保存後に表示が解除されます。")
        )
        intro.setWordWrap(True)
        set_label_role(intro, LABEL_MUTED)
        layout.addWidget(intro)

        external_controls = QHBoxLayout()
        self.btn_open_external_editor = QPushButton(tr("外部エディタでフォルダを開く"))
        self.btn_open_external_editor.clicked.connect(self.external_editor_requested.emit)
        external_controls.addWidget(self.btn_open_external_editor)
        self.btn_reload_from_disk = QPushButton(tr("ディスクから再読み込み"))
        self.btn_reload_from_disk.setToolTip(
            tr("外部エディタで保存したキャプションをアプリに読み込みます。")
        )
        self.btn_reload_from_disk.clicked.connect(self.reload_requested.emit)
        external_controls.addWidget(self.btn_reload_from_disk)
        self.btn_save_txt = QPushButton(tr("💾 変更をtxtへ保存"))
        self.btn_save_txt.setObjectName("successBtn")
        self.btn_save_txt.setToolTip(tr("3と同じ手順でバックアップ後、変更をtxtへ保存します"))
        self.btn_save_txt.clicked.connect(self.save_requested.emit)
        external_controls.addWidget(self.btn_save_txt)
        external_controls.addStretch(1)
        layout.addLayout(external_controls)

        columns = QHBoxLayout()
        source_box = QGroupBox(tr("コピー元 (1枚)"))
        source_layout = QVBoxLayout(source_box)
        self.table_source = QTableWidget(0, 2)
        self._configure_image_table(self.table_source)
        self.table_source.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_source.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_source.itemSelectionChanged.connect(self._on_source_selected)
        source_layout.addWidget(self.table_source, stretch=2)
        source_layout.addWidget(QLabel(tr("コピーするカテゴリ (カテゴリ内のタグ数):")))
        self.list_categories = QListWidget()
        self.list_categories.setMaximumHeight(150)
        self.list_categories.itemChanged.connect(self._update_copy_preview)
        source_layout.addWidget(self.list_categories)
        category_buttons = QHBoxLayout()
        self.btn_select_all_categories = QPushButton(tr("すべて選択"))
        self.btn_select_all_categories.clicked.connect(self._check_all_categories)
        category_buttons.addWidget(self.btn_select_all_categories)
        self.btn_clear_categories = QPushButton(tr("すべて解除"))
        self.btn_clear_categories.clicked.connect(self._uncheck_all_categories)
        category_buttons.addWidget(self.btn_clear_categories)
        source_layout.addLayout(category_buttons)
        source_layout.addWidget(QLabel(tr("コピー対象タグ（カンマ区切り、追加・削除できます）:")))
        self.txt_copy_preview = TagAutocompleteTextEdit()
        self.txt_copy_preview.setMaximumHeight(90)
        self.txt_copy_preview.textChanged.connect(self._on_copy_preview_edited)
        source_layout.addWidget(self.txt_copy_preview)
        self.btn_copy = QPushButton(tr("編集したタグをコピー"))
        self.btn_copy.setObjectName("primaryBtn")
        self.btn_copy.clicked.connect(self._copy_source_tags)
        source_layout.addWidget(self.btn_copy)
        columns.addWidget(source_box, 1)

        target_box = QGroupBox(tr("適用先 (複数選択)"))
        target_layout = QVBoxLayout(target_box)
        self.table_targets = QTableWidget(0, 2)
        self._configure_image_table(self.table_targets)
        self.table_targets.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_targets.setSelectionMode(QAbstractItemView.ExtendedSelection)
        target_layout.addWidget(self.table_targets)
        self.btn_paste = QPushButton(tr("選択画像へタグを追加"))
        self.btn_paste.setObjectName("successBtn")
        self.btn_paste.clicked.connect(self._paste_to_targets)
        target_layout.addWidget(self.btn_paste)
        columns.addWidget(target_box, 1)
        layout.addLayout(columns, stretch=1)

        self.lbl_status = QLabel(tr("データセットを読み込んでください。"))
        set_label_role(self.lbl_status, LABEL_MUTED)
        layout.addWidget(self.lbl_status)
        self.refresh_items()

    def refresh_items(self, clear_copy: bool = True):
        self._reload_dictionary_categories()
        self._items_by_path = {str(item.image_path): item for item in self.dataset.items}
        if clear_copy:
            self._pasted_target_paths.clear()
            self._copied_tags = None
            self._copied_from_path = None
            self.lbl_status.setText(tr("コピー元を選び、タグセットをコピーしてください。"))
            self.list_categories.clear()
            self.txt_copy_preview.clear()
            self.table_source.clearSelection()
            self.table_targets.clearSelection()
        self._populate_table(self.table_source)
        self._populate_table(self.table_targets)
        if not clear_copy:
            self._update_copy_preview()
        else:
            self.btn_copy.setEnabled(False)
        self.btn_paste.setEnabled(bool(self._copied_tags))

    def set_suggester(self, suggester):
        self.txt_copy_preview.set_suggester(suggester)

    def _populate_table(self, table: QTableWidget):
        paths = [str(image.image_path) for image in self.dataset.items]
        table_key = id(table)
        if self._populated_paths.get(table_key) == paths:
            table.blockSignals(True)
            for row, image in enumerate(self.dataset.items):
                name = table.item(row, 1)
                tag_count = table.item(row, 2)
                if name:
                    suffix = tr(" (txtなし)") if not image.has_txt else ""
                    name.setData(Qt.UserRole + 1, image.filename + suffix)
                    name.setData(Qt.UserRole, str(image.image_path))
                    name.setForeground(Qt.gray if not image.has_txt else Qt.white)
                if tag_count:
                    tag_count.setText(str(len(image.current_tags)))
                    tag_count.setForeground(Qt.gray if not image.has_txt else Qt.white)
            table.blockSignals(False)
            self._apply_pasted_markers(table)
            return

        table.blockSignals(True)
        table.clearContents()
        table.setRowCount(len(self.dataset.items))
        for row, image in enumerate(self.dataset.items):
            suffix = tr(" (txtなし)") if not image.has_txt else ""
            name = QTableWidgetItem(image.filename + suffix)
            name.setData(Qt.UserRole, str(image.image_path))
            name.setData(Qt.UserRole + 1, image.filename + suffix)
            tag_count = QTableWidgetItem(str(len(image.current_tags)))
            tag_count.setTextAlignment(Qt.AlignCenter)
            thumbnail = QTableWidgetItem()
            thumbnail.setFlags(thumbnail.flags() & ~Qt.ItemIsEditable)
            thumbnail.setIcon(self._thumbnail_cache.icon(image.image_path))
            thumbnail.setTextAlignment(Qt.AlignCenter)
            if not image.has_txt:
                name.setForeground(Qt.gray)
                tag_count.setForeground(Qt.gray)
            table.setItem(row, 0, thumbnail)
            table.setItem(row, 1, name)
            table.setItem(row, 2, tag_count)
            table.setRowHeight(row, 72)
        table.blockSignals(False)
        self._populated_paths[table_key] = paths
        self._apply_pasted_markers(table)

    def _apply_pasted_markers(self, table: QTableWidget):
        marker_color = QColor("#285c45")
        for row in range(table.rowCount()):
            name = table.item(row, 1)
            path = name.data(Qt.UserRole) if name else None
            marked = path in self._pasted_target_paths
            for column in range(table.columnCount()):
                cell = table.item(row, column)
                if cell:
                    cell.setBackground(QBrush(marker_color) if marked else QBrush())
            if name:
                base_name = name.data(Qt.UserRole + 1) or name.text()
                name.setText(("✓ " if marked else "") + base_name)
                name.setToolTip(
                    tr("タグ追加済み。txt保存後にこの表示は解除されます。")
                    if marked else str(path or "")
                )

    def apply_dataset_change(self, change):
        """データセットの変更を表示に反映する（ui.dataset_events から呼ばれる）。

        読み込み・保存・Undo などのあとは、コピー中のタグセットと貼り付け印を解除する。
        ただし、保存に失敗した画像があるときは、貼り付け印を残す（どこに貼ったか分かるように）。
        """
        if change.only_tags_from(self):
            return  # 自分の貼り付けは、その場で表示を更新済み（貼り付け印などを保つ）
        clear_copy = change.clear_copy or change.has(Change.LOADED) or change.has(Change.SAVED)
        keep_markers = change.has(Change.SAVED) and not change.all_saved and not change.has(Change.LOADED)
        markers = set(self._pasted_target_paths) if keep_markers else set()
        self.refresh_items(clear_copy=clear_copy)
        if markers:
            self._pasted_target_paths.update(markers & set(self._items_by_path))
            self._apply_pasted_markers(self.table_targets)


    @staticmethod
    def _configure_image_table(table: QTableWidget):
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels([tr("画像"), tr("ファイル名"), tr("タグ数")])
        table.setIconSize(QSize(64, 64))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

    def _item_for_row(self, table: QTableWidget, row: int) -> Optional[ImageItem]:
        name_item = table.item(row, 1)
        if not name_item:
            return None
        path = name_item.data(Qt.UserRole)
        return self._items_by_path.get(path)

    def _on_source_selected(self):
        rows = self.table_source.selectionModel().selectedRows()
        image = self._item_for_row(self.table_source, rows[0].row()) if rows else None
        self.list_categories.blockSignals(True)
        self.list_categories.clear()
        if image and image.has_txt:
            counts = {category_id: 0 for category_id, _ in self._category_definitions}
            for tag in image.current_tags:
                category_id = self._category_for_tag(tag)
                if category_id not in counts:
                    category_id = "other" if "other" in counts else None
                if category_id:
                    counts[category_id] += 1
            for category_id, label in self._category_definitions:
                count = counts.get(category_id, 0)
                if count == 0:
                    continue
                item = QListWidgetItem(f"{label} ({count})")
                item.setData(Qt.UserRole, category_id)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
                self.list_categories.addItem(item)
        self.list_categories.blockSignals(False)
        self._update_copy_preview()

    def _get_category_definitions(self):
        default_order = [group_id for group_id, _, _ in DEFAULT_TAG_GROUPS]
        # 辞書JSONが壊れている場合は組み込みグループにフォールバックする（従来どおり）
        try:
            labels = self.config_mgr.get_category_labels() if self.config_mgr else build_category_labels()
        except Exception:
            labels = build_category_labels()
        try:
            order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else default_order
        except Exception:
            order = default_order
        return [(category_id, labels.get(category_id, category_id)) for category_id in order]

    def _reload_dictionary_categories(self):
        try:
            custom_dict = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else None
            legacy_group_map = self.config_mgr.get_tag_dictionary_legacy_group_map() if self.config_mgr else None
            strict_mode = self.config_mgr.sort_strict_mode if self.config_mgr else False
        except Exception:
            custom_dict, legacy_group_map, strict_mode = None, None, False
        # 辞書の正規化は再読み込み時に一度だけ行い、タグごとの判定は辞書引きにする
        self._classify_tag = TagSorter.build_group_classifier(custom_dict, legacy_group_map, strict_mode)
        self._category_definitions = self._get_category_definitions()

    def _category_for_tag(self, tag: str) -> str:
        return self._classify_tag(tag)

    def _selected_categories(self):
        return {
            self.list_categories.item(row).data(Qt.UserRole)
            for row in range(self.list_categories.count())
            if self.list_categories.item(row).checkState() == Qt.Checked
        }

    def _tags_for_categories(self, tags, categories):
        result = []
        seen = set()
        for tag in tags:
            key = normalize_tag(tag)
            if key and key not in seen and self._category_for_tag(tag) in categories:
                seen.add(key)
                result.append(tag)
        return result

    def _copy_preview_tags(self):
        result = []
        seen = set()
        for tag in parse_tags(self.txt_copy_preview.toPlainText()):
            key = normalize_tag(tag)
            if key and key not in seen:
                seen.add(key)
                result.append(tag)
        return result

    def _on_copy_preview_edited(self):
        self._copied_tags = None
        self._copied_from_path = None
        self.btn_paste.setEnabled(False)
        rows = self.table_source.selectionModel().selectedRows()
        source = self._item_for_row(self.table_source, rows[0].row()) if rows else None
        self.btn_copy.setEnabled(bool(source and source.has_txt and self._copy_preview_tags()))

    def _update_copy_preview(self, *_args):
        rows = self.table_source.selectionModel().selectedRows()
        source = self._item_for_row(self.table_source, rows[0].row()) if rows else None
        categories = self._selected_categories()
        tags = self._tags_for_categories(source.current_tags, categories) if source else []
        preview = ", ".join(tags)
        if self.txt_copy_preview.toPlainText() != preview:
            self.txt_copy_preview.setPlainText(preview)
        else:
            self.btn_copy.setEnabled(bool(source and source.has_txt and self._copy_preview_tags()))

    def _check_all_categories(self):
        self._set_all_categories(True)

    def _uncheck_all_categories(self):
        self._set_all_categories(False)

    def _set_all_categories(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        for row in range(self.list_categories.count()):
            self.list_categories.item(row).setCheckState(state)

    def _copy_source_tags(self):
        rows = self.table_source.selectionModel().selectedRows()
        if not rows:
            return
        source = self._item_for_row(self.table_source, rows[0].row())
        if not source or not source.has_txt:
            return
        selected_categories = self._selected_categories()
        self._copied_tags = self._copy_preview_tags()
        if not self._copied_tags:
            self.lbl_status.setText(tr("コピーするタグを入力してください。"))
            return
        self._copied_from_path = str(source.image_path)
        copied_category_names = [
            label for category_id, label in self._category_definitions
            if category_id in selected_categories
        ]
        self.lbl_status.setText(
            tr("{filename} から {copied_category_names} の {_copied_tags_count} タグをコピーしました。適用先を選んでください。", filename=source.filename, copied_category_names=', '.join(copied_category_names), _copied_tags_count=len(self._copied_tags))
        )
        self.btn_paste.setEnabled(bool(self._copied_tags))

    def _paste_to_targets(self):
        if not self._copied_tags:
            return
        selected_rows = self.table_targets.selectionModel().selectedRows()
        if not selected_rows:
            self.lbl_status.setText(tr("適用先の画像を1枚以上選択してください。"))
            return

        targets = [
            self._item_for_row(self.table_targets, model_index.row())
            for model_index in selected_rows
        ]
        targets = [target for target in targets if target is not None]
        skipped_no_caption = sum(1 for target in targets if not target.has_txt)
        applicable = [
            target for target in targets
            if target.has_txt and str(target.image_path) != self._copied_from_path
        ]

        with self.undo_stack.record(self.dataset):
            pasted = add_tags(applicable, self._copied_tags)
        for target, _tags in pasted:
            self._pasted_target_paths.add(str(target.image_path))
        changed = len(pasted)

        skipped_source = sum(
            1 for target in targets
            if str(target.image_path) == self._copied_from_path
        )
        self._populate_table(self.table_source)
        self._populate_table(self.table_targets)
        self.lbl_status.setText(
            tr("追加した画像: {changed} 枚 / 適用先選択: {targets_count} 枚 / txtなし: {skipped_no_caption} 枚 / コピー元除外: {skipped_source} 枚", changed=changed, targets_count=len(targets), skipped_no_caption=skipped_no_caption, skipped_source=skipped_source)
        )
        self.data_changed.emit(changed, skipped_no_caption)


__all__ = ["TagSetEqualizerView"]
