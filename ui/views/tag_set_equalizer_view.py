"""Copy a tag set from one image to multiple images in the active dataset."""

from typing import List, Optional

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView,
)

from core.backup_manager import BackupManager
from core.config_manager import ConfigManager
from core.dataset import DatasetModel, ImageItem
from core.default_tag_dict import DEFAULT_TAG_GROUPS
from core.tag_dictionary import normalize_tag
from core.tag_parser import parse_tags
from core.tag_sorter import TagSorter
from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit


class TagSetEqualizerView(QWidget):
    data_changed = Signal(int, int)  # changed count, skipped-without-caption count
    save_requested = Signal()
    reload_requested = Signal()
    external_editor_requested = Signal()

    def __init__(self, dataset: DatasetModel, backup_mgr: BackupManager,
                 config_mgr: Optional[ConfigManager] = None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.config_mgr = config_mgr
        try:
            self._custom_dict = config_mgr.get_tag_dictionary_custom_dict() if config_mgr else None
            self._legacy_group_map = config_mgr.get_tag_dictionary_legacy_group_map() if config_mgr else None
            self._strict_mode = config_mgr.sort_strict_mode if config_mgr else False
        except Exception:
            self._custom_dict = None
            self._legacy_group_map = None
            self._strict_mode = False
        self._copied_tags: Optional[List[str]] = None
        self._copied_from_path: Optional[str] = None
        self._thumbnail_cache = {}
        self._populated_paths = {}
        self._items_by_path = {}
        self._pasted_target_paths = set()
        self._category_definitions = self._get_category_definitions()
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        intro = QLabel(
            "コピー元1枚から選んだカテゴリのタグを複数画像に追加します。"
            "コピー前にタグ編集が可能で削除と追加が可能です。"
            "適用先の既存タグは残り、重複タグは追加されません。"
            "緑色の行と✔は今回タグを追加した画像です。txt保存後に色付け解除されます。"
        )
        intro.setWordWrap(False)
        intro.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(intro)

        external_controls = QHBoxLayout()
        self.btn_open_external_editor = QPushButton("外部エディタでフォルダを開く")
        self.btn_open_external_editor.clicked.connect(self.external_editor_requested.emit)
        external_controls.addWidget(self.btn_open_external_editor)
        self.btn_reload_from_disk = QPushButton("ディスクから再読み込み")
        self.btn_reload_from_disk.setToolTip(
            "外部エディタで保存したキャプションをアプリに読み込みます。"
        )
        self.btn_reload_from_disk.clicked.connect(self.reload_requested.emit)
        external_controls.addWidget(self.btn_reload_from_disk)
        self.btn_save_txt = QPushButton("💾 変更をtxtへ保存")
        self.btn_save_txt.setObjectName("successBtn")
        self.btn_save_txt.setToolTip("3と同じ手順でバックアップ後、変更をtxtへ保存します")
        self.btn_save_txt.clicked.connect(self.save_requested.emit)
        external_controls.addWidget(self.btn_save_txt)
        external_controls.addStretch(1)
        layout.addLayout(external_controls)

        columns = QHBoxLayout()
        source_box = QGroupBox("コピー元 (1枚)")
        source_layout = QVBoxLayout(source_box)
        self.table_source = QTableWidget(0, 2)
        self._configure_image_table(self.table_source)
        self.table_source.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_source.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_source.itemSelectionChanged.connect(self._on_source_selected)
        source_layout.addWidget(self.table_source, stretch=2)
        source_layout.addWidget(QLabel("コピーするカテゴリ (カテゴリ内のタグ数):"))
        self.list_categories = QListWidget()
        self.list_categories.setMaximumHeight(150)
        self.list_categories.itemChanged.connect(self._update_copy_preview)
        source_layout.addWidget(self.list_categories)
        category_buttons = QHBoxLayout()
        self.btn_select_all_categories = QPushButton("すべて選択")
        self.btn_select_all_categories.clicked.connect(lambda: self._set_all_categories(True))
        category_buttons.addWidget(self.btn_select_all_categories)
        self.btn_clear_categories = QPushButton("すべて解除")
        self.btn_clear_categories.clicked.connect(lambda: self._set_all_categories(False))
        category_buttons.addWidget(self.btn_clear_categories)
        source_layout.addLayout(category_buttons)
        source_layout.addWidget(QLabel("コピー対象タグ（カンマ区切り、追加・削除できます）:"))
        self.txt_copy_preview = TagAutocompleteTextEdit()
        self.txt_copy_preview.setMaximumHeight(90)
        self.txt_copy_preview.textChanged.connect(self._on_copy_preview_edited)
        source_layout.addWidget(self.txt_copy_preview)
        self.btn_copy = QPushButton("編集したタグをコピー")
        self.btn_copy.setObjectName("primaryBtn")
        self.btn_copy.clicked.connect(self._copy_source_tags)
        source_layout.addWidget(self.btn_copy)
        columns.addWidget(source_box, 1)

        target_box = QGroupBox("適用先 (複数選択)")
        target_layout = QVBoxLayout(target_box)
        self.table_targets = QTableWidget(0, 2)
        self._configure_image_table(self.table_targets)
        self.table_targets.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_targets.setSelectionMode(QAbstractItemView.ExtendedSelection)
        target_layout.addWidget(self.table_targets)
        self.btn_paste = QPushButton("選択画像へタグを追加")
        self.btn_paste.setObjectName("successBtn")
        self.btn_paste.clicked.connect(self._paste_to_targets)
        target_layout.addWidget(self.btn_paste)
        columns.addWidget(target_box, 1)
        layout.addLayout(columns, stretch=1)

        self.lbl_status = QLabel("データセットを読み込んでください。")
        self.lbl_status.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.lbl_status)
        self.refresh_items()

    def refresh_items(self, clear_copy: bool = True):
        self._reload_dictionary_categories()
        self._items_by_path = {str(item.image_path): item for item in self.dataset.items}
        if clear_copy:
            self._pasted_target_paths.clear()
            self._copied_tags = None
            self._copied_from_path = None
            self.lbl_status.setText("コピー元を選び、タグセットをコピーしてください。")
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
                    suffix = " (txtなし)" if not image.has_txt else ""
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
            suffix = " (txtなし)" if not image.has_txt else ""
            name = QTableWidgetItem(image.filename + suffix)
            name.setData(Qt.UserRole, str(image.image_path))
            name.setData(Qt.UserRole + 1, image.filename + suffix)
            tag_count = QTableWidgetItem(str(len(image.current_tags)))
            tag_count.setTextAlignment(Qt.AlignCenter)
            thumbnail = QTableWidgetItem()
            thumbnail.setFlags(thumbnail.flags() & ~Qt.ItemIsEditable)
            icon = self._thumbnail_cache.get(str(image.image_path))
            if icon is None:
                icon = self._load_thumbnail(str(image.image_path))
                self._thumbnail_cache[str(image.image_path)] = icon
            thumbnail.setIcon(icon)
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
                    "タグ追加済み。txt保存後にこの表示は解除されます。"
                    if marked else str(path or "")
                )

    def clear_paste_markers(self):
        self._pasted_target_paths.clear()
        self._apply_pasted_markers(self.table_targets)

    @staticmethod
    def _load_thumbnail(image_path: str) -> QIcon:
        image_reader = QImageReader(image_path)
        image_reader.setAutoTransform(True)
        original_size = image_reader.size()
        if original_size.isValid() and original_size.width() and original_size.height():
            scale = min(64 / original_size.width(), 64 / original_size.height())
            image_reader.setScaledSize(QSize(
                max(1, round(original_size.width() * scale)),
                max(1, round(original_size.height() * scale)),
            ))
        source_image = image_reader.read()
        if source_image.isNull():
            return QIcon()
        pixmap = QPixmap.fromImage(source_image).scaled(
            64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        return QIcon(pixmap)

    @staticmethod
    def _configure_image_table(table: QTableWidget):
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["画像", "ファイル名", "タグ数"])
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
        labels = {group_id: label for group_id, label, _ in DEFAULT_TAG_GROUPS}
        if self.config_mgr and self.config_mgr.tag_dictionary_path:
            try:
                dictionary = self.config_mgr.load_tag_dictionary_data()
                categories = dictionary.get("categories", {})
                labels.update({
                    category_id: data.get("label", category_id)
                    for category_id, data in categories.items()
                    if isinstance(data, dict)
                })
                order = self.config_mgr.get_tag_dictionary_group_order()
                return [(category_id, labels.get(category_id, category_id)) for category_id in order]
            except Exception:
                pass
        try:
            order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else [
                group_id for group_id, _, _ in DEFAULT_TAG_GROUPS
            ]
        except Exception:
            order = [group_id for group_id, _, _ in DEFAULT_TAG_GROUPS]
        return [(category_id, labels.get(category_id, category_id)) for category_id in order]

    def _reload_dictionary_categories(self):
        try:
            self._custom_dict = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else None
            self._legacy_group_map = self.config_mgr.get_tag_dictionary_legacy_group_map() if self.config_mgr else None
            self._strict_mode = self.config_mgr.sort_strict_mode if self.config_mgr else False
        except Exception:
            self._custom_dict = None
            self._legacy_group_map = None
            self._strict_mode = False
        self._category_definitions = self._get_category_definitions()

    def _category_for_tag(self, tag: str) -> str:
        return TagSorter.get_tag_group(
            tag, self._custom_dict, self._legacy_group_map, self._strict_mode
        )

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
            self.lbl_status.setText("コピーするタグを入力してください。")
            return
        self._copied_from_path = str(source.image_path)
        copied_category_names = [
            label for category_id, label in self._category_definitions
            if category_id in selected_categories
        ]
        self.lbl_status.setText(
            f"{source.filename} から {', '.join(copied_category_names)} の "
            f"{len(self._copied_tags)} タグをコピーしました。適用先を選んでください。"
        )
        self.btn_paste.setEnabled(bool(self._copied_tags))

    def _paste_to_targets(self):
        if not self._copied_tags:
            return
        selected_rows = self.table_targets.selectionModel().selectedRows()
        if not selected_rows:
            self.lbl_status.setText("適用先の画像を1枚以上選択してください。")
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

        additions = []
        for target in applicable:
            existing = {normalize_tag(tag) for tag in target.current_tags}
            additions.append([
                tag for tag in self._copied_tags
                if normalize_tag(tag) not in existing
            ])
        changed = sum(bool(tags) for tags in additions)
        if changed:
            self.backup_mgr.push_undo_state(self.dataset)
            for target, tags in zip(applicable, additions):
                if tags:
                    target.current_tags.extend(tags)
                    self._pasted_target_paths.add(str(target.image_path))

        skipped_source = sum(
            1 for target in targets
            if str(target.image_path) == self._copied_from_path
        )
        self._populate_table(self.table_source)
        self._populate_table(self.table_targets)
        self.lbl_status.setText(
            f"追加した画像: {changed} 枚 / 適用先選択: {len(targets)} 枚"
            f" / txtなし: {skipped_no_caption} 枚 / コピー元除外: {skipped_source} 枚"
        )
        self.data_changed.emit(changed, skipped_no_caption)


__all__ = ["TagSetEqualizerView"]
