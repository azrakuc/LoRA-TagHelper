from pathlib import Path
from typing import List, Optional
from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QTextBrowser, QMessageBox, QGroupBox, QFrame, QSpinBox,
    QListWidget, QListWidgetItem, QListView
)

from core.dataset import DatasetModel, ImageItem
from core.backup_manager import BackupManager
from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_GROUP_ORDER, DEFAULT_TAG_GROUPS
from core.tag_dictionary import build_group_order, normalize_tag
from core.tag_sorter import TagSorter
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog


class PreviewView(QWidget):
    save_completed = Signal()

    def __init__(
        self,
        dataset: DatasetModel,
        backup_mgr: BackupManager,
        config_mgr: Optional[ConfigManager] = None,
        parent=None
    ):
        super().__init__(parent)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.config_mgr = config_mgr
        self.modified_items: List[ImageItem] = []
        self.visible_items: List[ImageItem] = []
        self._sort_source_tags: dict[str, List[str]] = {}
        self._last_sorted_tags: dict[str, List[str]] = {}
        self._current_diff_item: Optional[ImageItem] = None
        self._visible_paths: List[str] = []

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # Compact toolbar keeps the file list and diff area dominant.
        summary_frame = QFrame()
        summary_frame.setObjectName("previewToolbar")
        summary_frame.setMaximumHeight(58)
        summary_layout = QHBoxLayout(summary_frame)
        summary_layout.setContentsMargins(10, 6, 10, 6)
        summary_layout.setSpacing(8)

        self.lbl_summary = QLabel("変更対象画像数: 0 枚 | 削除タグ数: 0 個")
        self.lbl_summary.setStyleSheet("font-size: 13px; font-weight: bold; color: #93c5fd;")
        summary_layout.addWidget(self.lbl_summary)
        summary_layout.addStretch(1)

        self.btn_save = QPushButton("💾 確定して保存 (txtを更新)")
        self.btn_save.setObjectName("successBtn")
        self.btn_save.setStyleSheet("font-size: 12px; padding: 5px 12px;")
        self.btn_save.setToolTip("現在の差分をバックアップ後、txtファイルへ保存します")
        self.btn_save.clicked.connect(self._on_save_clicked)
        summary_layout.addWidget(self.btn_save)

        lbl_fixed = QLabel("先頭固定")
        lbl_fixed.setStyleSheet("color: #d4d4d8; font-size: 12px;")
        summary_layout.addWidget(lbl_fixed)

        self.spin_fixed = QSpinBox()
        self.spin_fixed.setRange(0, 20)
        default_fixed = self.config_mgr.fixed_tag_count if self.config_mgr else 1
        self.spin_fixed.setValue(default_fixed)
        self.spin_fixed.setFixedWidth(54)
        self.spin_fixed.setToolTip("この数だけ先頭のタグを並べ替えずに残します")
        summary_layout.addWidget(self.spin_fixed)

        self.btn_auto_sort = QPushButton("↕ タグを整列")
        self.btn_auto_sort.setObjectName("primaryBtn")
        self.btn_auto_sort.setStyleSheet("font-size: 12px; padding: 5px 12px;")
        self.btn_auto_sort.setToolTip("設定中の辞書カテゴリ順でタグを並べ替えます")
        self.btn_auto_sort.clicked.connect(self._on_auto_sort_clicked)
        summary_layout.addWidget(self.btn_auto_sort)

        main_layout.addWidget(summary_frame)

        category_order_row = QHBoxLayout()
        category_order_label = QLabel("カテゴリ順")
        category_order_label.setStyleSheet("font-weight: bold; color: #d4d4d8;")
        category_order_row.addWidget(category_order_label)

        self.list_category_order = QListWidget()
        self.list_category_order.setFlow(QListView.LeftToRight)
        self.list_category_order.setWrapping(False)
        self.list_category_order.setFixedHeight(46)
        self.list_category_order.setSelectionMode(QListWidget.SingleSelection)
        self.list_category_order.setToolTip("カテゴリを選択し、矢印ボタンでソート順を変更します")
        self.list_category_order.itemSelectionChanged.connect(self._refresh_current_diff)
        category_order_row.addWidget(self.list_category_order, stretch=1)

        self.btn_category_up = QPushButton("↑")
        self.btn_category_up.setToolTip("選択カテゴリを前へ移動")
        self.btn_category_up.clicked.connect(lambda: self._move_category_order(-1))
        category_order_row.addWidget(self.btn_category_up)

        self.btn_category_down = QPushButton("↓")
        self.btn_category_down.setToolTip("選択カテゴリを後ろへ移動")
        self.btn_category_down.clicked.connect(lambda: self._move_category_order(1))
        category_order_row.addWidget(self.btn_category_down)

        self.btn_category_reset = QPushButton("初期順")
        self.btn_category_reset.setToolTip("選択中の辞書に定義された初期順へ戻します")
        self.btn_category_reset.clicked.connect(self._reset_category_order)
        category_order_row.addWidget(self.btn_category_reset)

        self.lbl_category_order_status = QLabel()
        self.lbl_category_order_status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        category_order_row.addWidget(self.lbl_category_order_status)
        main_layout.addLayout(category_order_row)
        self.refresh_category_order()

        # スプリッター（左：データセット一覧、右：変更前後のキャプション）
        splitter = QSplitter(Qt.Horizontal)

        # 左：変更対象ファイル一覧テーブル
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        lbl_files = QLabel("データセットファイル一覧")
        lbl_files.setStyleSheet("font-weight: bold; color: #e4e4e7;")
        left_layout.addWidget(lbl_files)

        self.table_files = QTableWidget()
        self.table_files.setColumnCount(4)
        self.table_files.setHorizontalHeaderLabels(["ファイル名", "元タグ数", "現在", "状態"])
        self.table_files.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_files.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_files.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_files.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table_files.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_files.setSelectionMode(QTableWidget.SingleSelection)
        self.table_files.itemSelectionChanged.connect(self._on_file_selected)
        left_layout.addWidget(self.table_files)

        splitter.addWidget(left_widget)

        # 右：差分プレビュー
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        diff_title_row = QHBoxLayout()
        lbl_diff_title = QLabel("キャプション差分 (Diff)")
        lbl_diff_title.setStyleSheet("font-weight: bold; color: #e4e4e7;")
        diff_title_row.addWidget(lbl_diff_title)
        self.lbl_highlight_hint = QLabel("カテゴリ順を選択すると該当タグを黄色枠で表示")
        self.lbl_highlight_hint.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        diff_title_row.addWidget(self.lbl_highlight_hint)
        diff_title_row.addStretch(1)
        self.btn_edit_dictionary = QPushButton("✏ 辞書を編集")
        self.btn_edit_dictionary.setObjectName("primaryBtn")
        self.btn_edit_dictionary.clicked.connect(self._open_dictionary_editor)
        diff_title_row.addWidget(self.btn_edit_dictionary)
        right_layout.addLayout(diff_title_row)

        self.lbl_image_preview = QLabel("画像を選択してください")
        self.lbl_image_preview.setAlignment(Qt.AlignCenter)
        self.lbl_image_preview.setFixedSize(180, 130)
        self.lbl_image_preview.setStyleSheet(
            "background-color: #141418; color: #a1a1aa; "
            "border: 1px solid #3f3f46; border-radius: 4px;"
        )
        right_layout.addWidget(self.lbl_image_preview, alignment=Qt.AlignLeft)

        self.browser_diff = QTextBrowser()
        self.browser_diff.setStyleSheet("font-family: Consolas, monospace; font-size: 13px; background-color: #141418;")
        right_layout.addWidget(self.browser_diff)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        main_layout.addWidget(splitter, stretch=1)

    def refresh_category_order(self):
        if self.config_mgr:
            order = self.config_mgr.get_tag_dictionary_group_order()
            if self.config_mgr.tag_dictionary_path:
                dictionary = self.config_mgr.load_tag_dictionary_data()
                categories = dictionary.get("categories", {})
                labels = {
                    category: data.get("label", category)
                    for category, data in categories.items()
                    if isinstance(data, dict)
                }
            else:
                labels = {group_id: label for group_id, label, _ in DEFAULT_TAG_GROUPS}
        else:
            order = list(DEFAULT_GROUP_ORDER)
            labels = {group_id: label for group_id, label, _ in DEFAULT_TAG_GROUPS}

        self.list_category_order.blockSignals(True)
        self.list_category_order.clear()
        for index, category in enumerate(order, start=1):
            label = labels.get(category, category)
            item = QListWidgetItem(f"{index}. {label}")
            item.setData(Qt.UserRole, category)
            item.setToolTip(category)
            self.list_category_order.addItem(item)
        self.list_category_order.blockSignals(False)
        self.lbl_category_order_status.setText(f"{len(order)}カテゴリ")

    def get_category_order(self) -> List[str]:
        return [
            self.list_category_order.item(index).data(Qt.UserRole)
            for index in range(self.list_category_order.count())
        ]

    def _move_category_order(self, delta: int):
        row = self.list_category_order.currentRow()
        target_row = row + delta
        if row < 0 or target_row < 0 or target_row >= self.list_category_order.count():
            return
        current = self.list_category_order.item(row)
        target = self.list_category_order.item(target_row)
        if current.data(Qt.UserRole) == "other" or target.data(Qt.UserRole) == "other":
            return

        item = self.list_category_order.takeItem(row)
        self.list_category_order.insertItem(target_row, item)
        self.list_category_order.setCurrentRow(target_row)
        for index in range(self.list_category_order.count()):
            entry = self.list_category_order.item(index)
            category = entry.data(Qt.UserRole)
            entry.setText(f"{index + 1}. {entry.text().split('. ', 1)[-1]}")
            entry.setToolTip(category)

        self._save_category_order()
        self.lbl_category_order_status.setText("順序を保存しました。『タグを整列』で適用できます")

    def _save_category_order(self):
        if not self.config_mgr:
            return
        order = self.get_category_order()
        if self.config_mgr.tag_dictionary_path:
            self.config_mgr.tag_dictionary_group_order = order
        else:
            self.config_mgr.tag_group_order = order
        self.config_mgr.save()

    def _reset_category_order(self):
        if self.config_mgr and self.config_mgr.tag_dictionary_path:
            dictionary = self.config_mgr.load_tag_dictionary_data()
            self.config_mgr.tag_dictionary_group_order = []
            self.config_mgr.save()
            order = build_group_order(dictionary)
            labels = {
                category: data.get("label", category)
                for category, data in dictionary.get("categories", {}).items()
                if isinstance(data, dict)
            }
        else:
            order = list(DEFAULT_GROUP_ORDER)
            labels = {group_id: label for group_id, label, _ in DEFAULT_TAG_GROUPS}
            if self.config_mgr:
                self.config_mgr.tag_group_order = order
                self.config_mgr.save()

        self.list_category_order.clear()
        for index, category in enumerate(order, start=1):
            item = QListWidgetItem(f"{index}. {labels.get(category, category)}")
            item.setData(Qt.UserRole, category)
            item.setToolTip(category)
            self.list_category_order.addItem(item)
        self.lbl_category_order_status.setText("初期順へ戻しました")

    def refresh_preview(self):
        """Show every dataset file while keeping the save list limited to changes."""
        selected_rows = self.table_files.selectionModel().selectedRows()
        selected_path = None
        if selected_rows:
            selected_item = self.table_files.item(selected_rows[0].row(), 0)
            if selected_item:
                selected_path = selected_item.data(Qt.UserRole)

        self.visible_items = list(self.dataset.items)
        self.modified_items = [
            item for item in self.dataset.items
            if item.is_modified
        ]

        total_deleted_tags = sum(
            len(item.original_tags) - len(item.current_tags)
            for item in self.modified_items
            if len(item.original_tags) > len(item.current_tags)
        )

        self.lbl_summary.setText(
            f"変更対象画像数: {len(self.modified_items)} 枚 | 削除タグ総数: {total_deleted_tags} 個"
        )
        self.btn_save.setEnabled(len(self.modified_items) > 0)

        paths = [str(item.image_path) for item in self.visible_items]
        rebuild_table = paths != self._visible_paths
        self.table_files.blockSignals(True)
        if rebuild_table:
            self.table_files.setRowCount(len(self.visible_items))

        for row, item in enumerate(self.visible_items):
            item_name = self.table_files.item(row, 0) if not rebuild_table else None
            item_orig = self.table_files.item(row, 1) if not rebuild_table else None
            item_current = self.table_files.item(row, 2) if not rebuild_table else None
            item_state = self.table_files.item(row, 3) if not rebuild_table else None
            if item_name is None:
                item_name = QTableWidgetItem()
                item_orig = QTableWidgetItem()
                item_current = QTableWidgetItem()
                item_state = QTableWidgetItem()
                self.table_files.setItem(row, 0, item_name)
                self.table_files.setItem(row, 1, item_orig)
                self.table_files.setItem(row, 2, item_current)
                self.table_files.setItem(row, 3, item_state)

            item_name.setText(item.filename)
            item_name.setData(Qt.UserRole, str(item.image_path))
            item_orig.setText(str(len(item.original_tags)))
            item_orig.setTextAlignment(Qt.AlignCenter)
            item_current.setText(str(len(item.current_tags)))
            item_current.setTextAlignment(Qt.AlignCenter)
            item_state.setText("変更あり" if item.is_modified else "未変更")
            item_state.setTextAlignment(Qt.AlignCenter)
            item_state.setForeground(Qt.green if item.is_modified else Qt.gray)

        self.table_files.blockSignals(False)
        self._visible_paths = paths

        if self.visible_items:
            selected_row = next(
                (index for index, item in enumerate(self.visible_items)
                 if str(item.image_path) == selected_path),
                0,
            )
            self.table_files.selectRow(selected_row)
            self._render_diff(self.visible_items[selected_row])
        else:
            self._current_diff_item = None
            self._show_image_preview(None)
            self.browser_diff.setHtml("<p style='color: #a1a1aa;'>画像フォルダーを読み込んでください。</p>")

    def reset_for_dataset(self):
        """Drop per-dataset sort state and render the newly loaded dataset."""
        self._sort_source_tags.clear()
        self._last_sorted_tags.clear()
        self.refresh_preview()

    def _on_file_selected(self):
        selected_rows = self.table_files.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        item = self.visible_items[row]
        self._render_diff(item)

    def _render_diff(self, item: ImageItem):
        """変更前後のキャプション差分をHTMLハイライト表示"""
        self._current_diff_item = item
        self._show_image_preview(item)
        orig_tags_set = set(item.original_tags)
        new_tags_set = set(item.current_tags)

        selected_category = self._selected_category()
        custom_dict = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else None
        normalized_custom_dict = {
            normalize_tag(tag): group
            for tag, group in (custom_dict or {}).items()
        }
        legacy_group_map = self.config_mgr.get_tag_dictionary_legacy_group_map() if self.config_mgr else None
        strict_mode = self.config_mgr.sort_strict_mode if self.config_mgr else False

        def category_for_tag(tag: str) -> str:
            normalized = normalize_tag(tag)
            if normalized_custom_dict:
                group = normalized_custom_dict.get(normalized)
                if group is not None:
                    return legacy_group_map.get(group, group) if legacy_group_map else group
                if strict_mode:
                    return "other"
            return TagSorter.get_tag_group(
                tag, legacy_group_map=legacy_group_map, strict_mode=False
            )

        tag_groups = {}
        if selected_category:
            for tag in set(item.original_tags + item.current_tags):
                tag_groups[normalize_tag(tag)] = category_for_tag(tag)
        matching_tags = [
            tag for tag in item.current_tags
            if selected_category and tag_groups.get(normalize_tag(tag)) == selected_category
        ]
        if selected_category:
            selected_item = self.list_category_order.currentItem()
            category_label = selected_item.text().split(". ", 1)[-1] if selected_item else selected_category
            self.lbl_highlight_hint.setText(
                f"{escape(category_label)}: {len(matching_tags)} タグを黄色で強調"
                if matching_tags else f"{escape(category_label)}: 該当タグなし"
            )
        else:
            self.lbl_highlight_hint.setText("カテゴリ順を選択すると該当タグを黄色で強調")

        def render_tag(tag: str, change: str = "") -> str:
            safe_tag = escape(tag)
            group = tag_groups.get(normalize_tag(tag)) if selected_category else None
            if change == "deleted":
                style = "background-color: #7f1d1d; color: #fca5a5; text-decoration: line-through;"
            elif change == "added":
                style = "background-color: #064e3b; color: #6ee7b7;"
            else:
                style = "color: #d4d4d8;"
            if selected_category and group == selected_category:
                style = "background-color: #854d0e; color: #fef08a; font-weight: bold; text-decoration: underline;"
            return f"<span style='{style} padding: 2px 4px; border-radius: 3px;'>{safe_tag}</span>"

        # 削除されたタグ
        deleted = [t for t in item.original_tags if t not in new_tags_set]
        # 追加されたタグ
        added = [t for t in item.current_tags if t not in orig_tags_set]

        html = f"""
        <div style="padding: 10px; line-height: 1.6;">
            <h3 style="color: #60a5fa; margin-bottom: 8px;">ファイル: {escape(item.filename)}</h3>
            
            <p><b style="color: #ef4444;">【変更前】</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 4px 8px; border-radius: 4px; display: block;">
        """

        # 変更前ハイライト（削除されるタグを赤背景・取り消し線に）
        orig_spans = [render_tag(t, "deleted" if t in deleted else "") for t in item.original_tags]
        html += ", ".join(orig_spans)

        html += f"""
            </span></p>

            <p style="margin-top: 14px;"><b style="color: #10b981;">【変更後】</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 4px 8px; border-radius: 4px; display: block;">
        """

        # 変更後ハイライト（追加されたタグを緑背景に）
        new_spans = [render_tag(t, "added" if t in added else "") for t in item.current_tags]
        html += ", ".join(new_spans)

        html += f"""
            </span></p>

            <div style="margin-top: 16px; font-size: 11px; color: #a1a1aa;">
                <b>削除タグ:</b> {escape(", ".join(deleted) if deleted else "なし")}<br/>
                <b>追加タグ:</b> {escape(", ".join(added) if added else "なし")}
            </div>
        </div>
        """
        self.browser_diff.setHtml(html)

    def _selected_category(self) -> Optional[str]:
        item = self.list_category_order.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _refresh_current_diff(self):
        if self._current_diff_item is not None:
            self._render_diff(self._current_diff_item)

    def _open_dictionary_editor(self):
        if not self.config_mgr or not self.config_mgr.tag_dictionary_path:
            QMessageBox.information(
                self, "JSON辞書が未設定です",
                "設定画面でJSON辞書を選択してから編集してください。",
            )
            return
        if self._current_diff_item is None:
            QMessageBox.information(self, "画像が未選択です", "一覧から画像を選択してください。")
            return

        dialog = DictionaryEditorDialog(
            self.config_mgr.tag_dictionary_path,
            self._current_diff_item.current_tags,
            self,
        )
        dialog.dictionary_saved.connect(self._on_dictionary_saved)
        dialog.exec()

    def _on_dictionary_saved(self):
        selected = self._selected_category()
        self.refresh_category_order()
        if selected:
            for row in range(self.list_category_order.count()):
                if self.list_category_order.item(row).data(Qt.UserRole) == selected:
                    self.list_category_order.setCurrentRow(row)
                    break
        self._refresh_current_diff()

    def _show_image_preview(self, item: Optional[ImageItem]):
        if item is None:
            self.lbl_image_preview.setPixmap(QPixmap())
            self.lbl_image_preview.setText("画像を選択してください")
            self.lbl_image_preview.setToolTip("")
            return

        pixmap = QPixmap(str(item.image_path))
        self.lbl_image_preview.setToolTip(str(item.image_path))
        if pixmap.isNull():
            self.lbl_image_preview.setPixmap(QPixmap())
            self.lbl_image_preview.setText("画像を表示できません")
            return

        self.lbl_image_preview.setText("")
        self.lbl_image_preview.setPixmap(
            pixmap.scaled(
                self.lbl_image_preview.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )

    def _on_save_clicked(self):
        """確定して保存 (要件15, 16)"""
        if not self.modified_items:
            QMessageBox.information(self, "保存対象なし", "変更されたキャプションはありません。")
            return

        confirm = QMessageBox.question(
            self,
            "保存の確定",
            f"{len(self.modified_items)} 件の txt ファイルを上書き保存します。\n"
            "※ 保存直前に元の txt ファイル群はバックアップフォルダへ安全に退避されます。\n\n"
            "保存を実行してよろしいですか？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes
        )
        if confirm != QMessageBox.Yes:
            return

        result = self.backup_mgr.save_changes(self.dataset)
        self._sort_source_tags.clear()
        self._last_sorted_tags.clear()

        msg = f"保存が完了しました。\n\n・成功: {result.success_count} 件\n・失敗: {result.fail_count} 件\n"
        if result.backup_path:
            msg += f"\nバックアップ先:\n{result.backup_path}"

        if result.fail_count > 0:
            error_details = "\n".join([f"{f}: {err}" for f, err in result.failed_files[:5]])
            msg += f"\n\n失敗詳細:\n{error_details}"
            QMessageBox.warning(self, "保存完了 (一部失敗)", msg)
        else:
            QMessageBox.information(self, "保存完了", msg)

        self.refresh_preview()
        self.save_completed.emit()

    def _on_auto_sort_clicked(self):
        """指定されたルールでデータセット内の全画像のタグを自動整列 (オートソート)"""
        if not self.dataset.items:
            QMessageBox.information(self, "情報", "画像データセットが読み込まれていません。")
            return

        fixed_count = self.spin_fixed.value()
        try:
            group_order = self.get_category_order() if self.config_mgr else None
            custom_dict = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else None
            legacy_group_map = (
                self.config_mgr.get_tag_dictionary_legacy_group_map() if self.config_mgr else None
            )
            fixed_positions = (
                self.config_mgr.get_fixed_tag_positions() if self.config_mgr else None
            )
            tag_dict_index = (
                self.config_mgr.get_tag_dictionary_index() if self.config_mgr else None
            )
            strict_mode = (
                self.config_mgr.sort_strict_mode if self.config_mgr else False
            )
        except Exception as error:
            QMessageBox.critical(self, "辞書読み込みエラー", f"タグ辞書を読み込めませんでした:\n{error}")
            return

        source_tags_by_path = {}
        for item in self.dataset.items:
            path = str(item.image_path)
            current_tags = list(item.current_tags)
            last_sorted_tags = self._last_sorted_tags.get(path)
            if last_sorted_tags is None or current_tags != last_sorted_tags:
                self._sort_source_tags[path] = current_tags
            source_tags_by_path[path] = self._sort_source_tags.get(path, current_tags)

        self.backup_mgr.push_undo_state(self.dataset)
        modified_count = TagSorter.sort_dataset(
            self.dataset,
            fixed_count=fixed_count,
            group_order=group_order,
            custom_dict=custom_dict,
            legacy_group_map=legacy_group_map,
            fixed_positions=fixed_positions,
            source_tags_by_path=source_tags_by_path,
            tag_dict_index=tag_dict_index,
            strict_mode=strict_mode,
        )
        for item in self.dataset.items:
            self._last_sorted_tags[str(item.image_path)] = list(item.current_tags)

        self.refresh_preview()
        if modified_count > 0:
            QMessageBox.information(
                self,
                "オートソート完了",
                f"{modified_count} 枚の画像のタグをルールに従って整列しました。\n"
                f"(先頭 {fixed_count} 個は固定、以降をグループ順に並べ替え)\n\n"
                "※ 差分プレビューで並び順を確認し、「確定して保存」で反映できます。\n"
                "※ Ctrl+Z で直前の状態に戻すことも可能です。"
            )
        else:
            QMessageBox.information(
                self,
                "ソート完了",
                "すべての画像が既に指定ルール通りに整列されていたため、順序の変更はありませんでした。"
            )

