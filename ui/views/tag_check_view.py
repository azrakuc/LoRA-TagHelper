from collections import Counter
from functools import partial
from typing import List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QMessageBox, QGroupBox, QTextEdit, QFrame, QTabWidget
)

from core.dataset import DatasetModel, ImageItem
from core.tag_cleaner import TagCleaner
from core.tag_parser import parse_tags
from core.tag_edit_service import set_tags
from core.undo_stack import UndoStack
from core.history_manager import HistoryManager
from ui.widgets.thumbnail_grid import ThumbnailGrid
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.views.image_detail_view import ImageDetailDialog
from ui.dataset_events import Change
from ui.views.tag_check_remove import RemoveTagsTab
from ui.widgets.translation_ui import (
    TRANSLATION_ROLE, dictionary_translations, make_translate_button, save_translation,
    translate_missing, translation_item, update_translate_button,
)
from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
from ui.widgets.dictionary_warning import warn_unreadable_dictionary
from ui.style import LABEL_SECTION_TITLE, mark_tag_list, set_label_role
from core.i18n import tr


class TagCheckView(QWidget):
    data_changed = Signal()  # データやステータスが変更されたときのシグナル
    dictionary_saved = Signal()  # 辞書エディタで分類を保存した
    # サブタブ「不要タグ削除」でタグを消した（要チェックタグの集計を作り直してもらう）
    tags_removed = Signal()
    always_delete_requested = Signal(list)  # 不要タグ削除の「次回からも自動で消す」

    def __init__(
        self,
        dataset: DatasetModel,
        cleaner: TagCleaner,
        undo_stack: UndoStack,
        history_mgr: HistoryManager,
        parent=None,
        config_mgr=None,
    ):
        super().__init__(parent)
        self.dataset = dataset
        self.cleaner = cleaner
        self.undo_stack = undo_stack
        self.history_mgr = history_mgr
        self.config_mgr = config_mgr

        self.current_tag: Optional[str] = None
        self.current_item: Optional[ImageItem] = None
        self._caption_edit_session = object()

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)

        # メインスプリッター（左：タグ一覧＆操作、右：サムネイルグリッド＆個別タグ編集）
        splitter = QSplitter(Qt.Horizontal)

        # ===== 左ペイン：要チェックタグ一覧 =====
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        header_row = QHBoxLayout()
        lbl_tags_header = QLabel(tr("要チェックタグ一覧 (該当画像数)"))
        set_label_role(lbl_tags_header, LABEL_SECTION_TITLE)
        header_row.addWidget(lbl_tags_header)
        header_row.addStretch()
        self.btn_auto_translate = make_translate_button()
        self.btn_auto_translate.clicked.connect(self._auto_translate)
        header_row.addWidget(self.btn_auto_translate)
        left_layout.addLayout(header_row)

        # テーブル（「訳」の列だけダブルクリックで編集でき、JSON辞書に保存する）
        self.table_tags = QTableWidget()
        mark_tag_list(self.table_tags)       # 文字の大きさは、設定の「全般」で変える（#8）
        self.table_tags.setColumnCount(6)
        self.table_tags.setHorizontalHeaderLabels(
            [tr("タグ名"), tr("訳"), tr("該当"), tr("確認済"), tr("未確認"), tr("処理状態")])
        self.table_tags.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_tags.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for column in range(2, 6):
            self.table_tags.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table_tags.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_tags.setSelectionMode(QTableWidget.SingleSelection)
        self.table_tags.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)
        self.table_tags.itemSelectionChanged.connect(self._on_tag_selected)
        self.table_tags.itemChanged.connect(self._on_tag_table_item_changed)
        left_layout.addWidget(self.table_tags)

        # タグ一括処理グループボックス
        action_group = QGroupBox(tr("選択中タグの一括処理 (要件10)"))
        action_layout = QVBoxLayout(action_group)
        action_layout.setSpacing(6)

        self.lbl_selected_tag_info = QLabel(tr("タグを選択してください"))
        self.lbl_selected_tag_info.setStyleSheet("QLabel { color: #a1a1aa; font-weight: bold; }")
        action_layout.addWidget(self.lbl_selected_tag_info)

        btn_grid = QHBoxLayout()
        self.btn_del_all = QPushButton(tr("全該当画像から削除"))
        self.btn_del_all.setObjectName("dangerBtn")
        self.btn_del_all.setToolTip(tr("未確認画像がある場合は警告が表示されます"))
        self.btn_del_all.clicked.connect(self._action_delete_all)
        btn_grid.addWidget(self.btn_del_all)

        self.btn_del_checked = QPushButton(tr("確認済画像だけ削除"))
        self.btn_del_checked.setObjectName("warningBtn")
        self.btn_del_checked.clicked.connect(self._action_delete_checked)
        btn_grid.addWidget(self.btn_del_checked)

        self.btn_keep = QPushButton(tr("保留 (削除しない)"))
        self.btn_keep.clicked.connect(self._action_keep)
        btn_grid.addWidget(self.btn_keep)
        action_layout.addLayout(btn_grid)

        # 全画像確認状態の一括切替
        check_all_layout = QHBoxLayout()
        self.btn_check_all = QPushButton(tr("このタグの全画像を『確認済』にする"))
        self.btn_check_all.clicked.connect(self._check_all_images)
        check_all_layout.addWidget(self.btn_check_all)

        self.btn_uncheck_all = QPushButton(tr("全画像を『未確認』にする"))
        self.btn_uncheck_all.clicked.connect(self._uncheck_all_images)
        check_all_layout.addWidget(self.btn_uncheck_all)
        action_layout.addLayout(check_all_layout)

        left_layout.addWidget(action_group)

        # 辞書に分類のないタグ（タブ3で「その他」に入るタグ）を、辞書エディタで振り分ける
        other_layout = QHBoxLayout()
        self.btn_classify_other = QPushButton(tr("🗂 その他のカテゴリ分け"))
        self.btn_classify_other.setToolTip(
            tr("読み込んだ全画像のうち、タブ3の整列で「その他」に入るタグを辞書編集で振り分けます")
        )
        self.btn_classify_other.clicked.connect(self._open_other_category_editor)
        other_layout.addWidget(self.btn_classify_other)
        self.lbl_other_count = QLabel("")
        self.lbl_other_count.setStyleSheet("QLabel { color: #a1a1aa; font-size: 11px; }")
        other_layout.addWidget(self.lbl_other_count)
        other_layout.addStretch()
        left_layout.addLayout(other_layout)

        splitter.addWidget(left_widget)

        # ===== 右ペイン：サムネイルグリッド & 画像個別タグ編集 =====
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)

        # グリッド上部バー（全選択・全解除ボタン + 選択件数表示）
        grid_top_bar = QHBoxLayout()
        self.lbl_grid_header = QLabel(tr("該当画像サムネイル一覧"))
        set_label_role(self.lbl_grid_header, LABEL_SECTION_TITLE)
        grid_top_bar.addWidget(self.lbl_grid_header)

        grid_top_bar.addSpacing(12)

        self.btn_select_all = QPushButton(tr("☑ 全選択"))
        self.btn_select_all.setStyleSheet("QPushButton { padding: 3px 8px; font-size: 11px; }")
        self.btn_select_all.clicked.connect(self._select_all_cards)
        grid_top_bar.addWidget(self.btn_select_all)

        self.btn_unselect_all = QPushButton(tr("☐ 全解除"))
        self.btn_unselect_all.setStyleSheet("QPushButton { padding: 3px 8px; font-size: 11px; }")
        self.btn_unselect_all.clicked.connect(self._unselect_all_cards)
        grid_top_bar.addWidget(self.btn_unselect_all)

        self.lbl_selection_count = QLabel(tr("選択中: 0 / 0 枚"))
        self.lbl_selection_count.setStyleSheet("QLabel { color: #60a5fa; font-weight: bold; font-size: 11px; padding-left: 4px; }")
        grid_top_bar.addWidget(self.lbl_selection_count)

        grid_top_bar.addStretch()

        lbl_hint = QLabel(tr("※ サムネイルクリックで選択、ダブルクリックまたは 🔍 で拡大表示"))
        lbl_hint.setStyleSheet("QLabel { color: #71717a; font-size: 11px; }")
        grid_top_bar.addWidget(lbl_hint)
        right_layout.addLayout(grid_top_bar)

        # サムネイルグリッド
        self.thumb_grid = ThumbnailGrid(thumb_size=130)
        self.thumb_grid.item_selected.connect(self._on_image_selected)
        self.thumb_grid.item_double_clicked.connect(self._on_image_double_clicked)
        self.thumb_grid.item_checked_changed.connect(self._on_image_checked_changed)
        # 1 枚ずつの確認状態の切り替えも、1 回の Undo で戻せるようにする（v0.15 段階 4）
        self.thumb_grid.set_check_recorder(partial(self.undo_stack.record, self.dataset))
        self.thumb_grid.action_selection_changed.connect(self._update_selection_count)
        right_layout.addWidget(self.thumb_grid, stretch=3)

        # タグ追加バー（編集対象のキャプションパネルの直上）
        add_tag_frame = QFrame()
        add_tag_frame.setStyleSheet("""
            QFrame {
                background-color: #1a1a20;
                border: 1px solid #3f3f46;
                border-radius: 6px;
                padding: 4px;
            }
        """)
        add_tag_layout = QHBoxLayout(add_tag_frame)
        add_tag_layout.setContentsMargins(6, 4, 6, 4)
        add_tag_layout.setSpacing(8)

        lbl_add_title = QLabel(tr("➕ 追加タグ:"))
        lbl_add_title.setStyleSheet("QLabel { font-weight: bold; color: #34d399; font-size: 12px; }")
        add_tag_layout.addWidget(lbl_add_title)

        self.txt_add_tag = TagAutocompleteLineEdit()
        self.txt_add_tag.setPlaceholderText(tr("追加するタグを入力 (カンマ区切り可)..."))
        self.txt_add_tag.returnPressed.connect(self._action_add_tags)
        add_tag_layout.addWidget(self.txt_add_tag)

        self.btn_add_tag = QPushButton(tr("選択した画像に追加"))
        self.btn_add_tag.setObjectName("primaryBtn")
        self.btn_add_tag.setStyleSheet("QPushButton { font-size: 12px; padding: 6px 14px; }")
        self.btn_add_tag.clicked.connect(self._action_add_tags)
        add_tag_layout.addWidget(self.btn_add_tag)

        right_layout.addWidget(add_tag_frame)

        # 下部：選択中画像のキャプション編集パネル
        edit_group = QGroupBox(tr("選択中画像の個別キャプション編集 (要件11)"))
        edit_layout = QVBoxLayout(edit_group)
        edit_layout.setSpacing(6)

        self.lbl_edit_file = QLabel(tr("画像を選択してください"))
        self.lbl_edit_file.setStyleSheet("QLabel { color: #3b82f6; font-weight: bold; }")
        edit_layout.addWidget(self.lbl_edit_file)

        self.txt_item_caption = QTextEdit()
        self.txt_item_caption.setMaximumHeight(80)
        self.txt_item_caption.setPlaceholderText(tr("タグはカンマ区切りで入力します..."))
        self.txt_item_caption.textChanged.connect(self._on_caption_text_changed)
        edit_layout.addWidget(self.txt_item_caption)

        right_layout.addWidget(edit_group, stretch=1)
        splitter.addWidget(right_widget)

        # スプリッター比率
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        # 要チェックタグの画面と「不要タグ削除」をサブタブで切り替える
        check_page = QWidget()
        check_layout = QVBoxLayout(check_page)
        check_layout.setContentsMargins(0, 0, 0, 0)
        check_layout.addWidget(splitter)
        self.remove_tab = RemoveTagsTab(self.dataset, self.undo_stack, self.config_mgr,
                                        history_mgr=self.history_mgr)
        self.remove_tab.data_changed.connect(self.tags_removed.emit)
        self.remove_tab.always_delete_requested.connect(self.always_delete_requested.emit)
        self.remove_tab.dictionary_changed.connect(self.dictionary_saved.emit)
        self.subtabs = QTabWidget()
        self.subtabs.addTab(check_page, tr("🏷️ 要チェックタグ"))
        self.subtabs.addTab(self.remove_tab, tr("🧽 不要タグ削除"))
        main_layout.addWidget(self.subtabs)

    # ---------------- 訳 ----------------

    def _on_tag_table_item_changed(self, item):
        """「訳」のセルを手で直した: JSON辞書に保存し、ほかの画面にも辞書の変更として知らせる。"""
        if item.column() != 1:
            return
        saved = save_translation(self, item.data(TRANSLATION_ROLE), item.text())
        # 編集を確定した直後に表を作り直さないよう、イベントループに戻ってから更新する
        QTimer.singleShot(0, self.dictionary_saved.emit if saved else self.refresh_views)

    def update_translation_controls(self):
        """自動翻訳の設定が変わった: ボタンの押せる・押せないを合わせる（表の作り直しはしない）。"""
        update_translate_button(self.btn_auto_translate)
        update_translate_button(self.remove_tab.translate_button)

    def _auto_translate(self):
        tags = [s.tag for s in self.cleaner.get_summaries()]
        if translate_missing(self, tags):
            self.refresh_views()

    def set_suggester(self, suggester):
        self.txt_add_tag.set_suggester(suggester)
        self.remove_tab.set_suggester(suggester)

    def apply_dataset_change(self, change):
        """データセットの変更を表示に反映する（ui.dataset_events から呼ばれる）。"""
        if change.only_tags_from(self):
            return  # 自分の操作は、その場で表示を更新済み
        if change.has(Change.LOADED):
            self._reset_for_new_dataset()
        self.refresh_views()

    def _reset_for_new_dataset(self):
        """別のデータセットを読み込んだ: 前のデータの選択・編集中の画像・削除対象を残さない。"""
        self.current_tag = None
        self.current_item = None
        self._caption_edit_session = object()
        self.table_tags.clearSelection()
        self.thumb_grid.clear()
        self.lbl_edit_file.setText(tr("画像を選択してください"))
        self.txt_item_caption.blockSignals(True)
        self.txt_item_caption.clear()
        self.txt_item_caption.blockSignals(False)
        self.remove_tab.reset()

    def refresh_views(self):
        """タグテーブルとグリッドの表示を最新データに更新"""
        summaries = self.cleaner.get_summaries()

        # テーブルの行数を合わせる
        self.table_tags.blockSignals(True)
        self.table_tags.setRowCount(len(summaries))

        current_row = -1
        translations = dictionary_translations()
        read_only = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        for row, s in enumerate(summaries):
            item_tag = QTableWidgetItem(s.tag)
            item_tag.setData(Qt.UserRole, s.tag)
            item_total = QTableWidgetItem(str(s.total_count))
            item_total.setTextAlignment(Qt.AlignCenter)
            item_checked = QTableWidgetItem(str(s.checked_count))
            item_checked.setTextAlignment(Qt.AlignCenter)
            item_checked.setForeground(Qt.green)
            item_unchecked = QTableWidgetItem(str(s.unchecked_count))
            item_unchecked.setTextAlignment(Qt.AlignCenter)
            if s.unchecked_count > 0:
                item_unchecked.setForeground(Qt.yellow)

            item_status = QTableWidgetItem(s.status_display)
            item_status.setTextAlignment(Qt.AlignCenter)

            for column, item in enumerate((item_tag, translation_item(s.tag, translations), item_total,
                                           item_checked, item_unchecked, item_status)):
                if column != 1:
                    item.setFlags(read_only)
                self.table_tags.setItem(row, column, item)

            if s.tag == self.current_tag:
                current_row = row

        self.table_tags.blockSignals(False)
        update_translate_button(self.btn_auto_translate)

        if current_row >= 0 or summaries:
            # 同じ行が選ばれたままだと選択の変更が通知されず、右側が前のデータのまま残るので、
            # 選んだ行に合わせて必ず表示し直す
            self.table_tags.selectRow(current_row if current_row >= 0 else 0)
            self._on_tag_selected()
        else:
            self.thumb_grid.clear()
            self.lbl_selected_tag_info.setText(tr("要チェックタグはありません"))
        self._sync_caption_editor()
        self._update_other_count()
        self.remove_tab.refresh()

    # ---------------- その他のカテゴリ分け ----------------

    def other_category_tags(self) -> List[str]:
        """全画像のタグのうち、タブ3の整列で「その他」に入るもの（使われている画像が多い順）。"""
        if not self.config_mgr:
            return []
        classify = self.config_mgr.get_sort_category_classifier()
        counts: Counter = Counter()
        for item in self.dataset.items:
            counts.update(dict.fromkeys(item.current_tags).keys())  # 同じ画像の重複は 1 回と数える（辞書そのものを渡すと、値を足してしまう）
        other = [tag for tag in counts if classify(tag) == "other"]
        other.sort(key=lambda tag: (-counts[tag], tag))
        return other

    def _update_other_count(self):
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            self.lbl_other_count.setText(tr("（JSON辞書が未設定）"))
            return
        self.lbl_other_count.setText(tr("その他: {other_category_tags_count} 件", other_category_tags_count=len(self.other_category_tags())))

    def _open_other_category_editor(self):
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            QMessageBox.information(
                self, tr("JSON辞書が利用できません"),
                tr("設定画面でJSON辞書を作成または選択してから編集してください。"),
            )
            return
        if warn_unreadable_dictionary(self, self.config_mgr):
            return
        tags = self.other_category_tags()
        if not tags:
            QMessageBox.information(self, tr("対象なし"), tr("「その他」に入るタグはありません。"))
            return
        dialog = DictionaryEditorDialog(self.config_mgr.tag_dictionary_path, tags, self)
        dialog.setWindowTitle(tr("「その他」のタグを分類"))
        # 表示の更新は、辞書変更の通知（apply_dataset_change）で各タブが行う
        dialog.dictionary_saved.connect(self.dictionary_saved.emit)
        dialog.exec()

    def _sync_caption_editor(self):
        """Undo などで編集中の画像のタグが外から変わったら、編集欄の表示を合わせる。

        入力中は編集欄とタグが一致しているので書き換えない（カーソル位置を保つ）。
        """
        if not self.current_item:
            return
        if parse_tags(self.txt_item_caption.toPlainText()) != self.current_item.current_tags:
            self.txt_item_caption.blockSignals(True)
            self.txt_item_caption.setPlainText(self.current_item.current_caption)
            self.txt_item_caption.blockSignals(False)

    def _on_tag_selected(self):
        selected_rows = self.table_tags.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        tag_item = self.table_tags.item(row, 0)
        if not tag_item:
            return

        self.current_tag = tag_item.data(Qt.UserRole)
        summary = self.cleaner.tag_summaries.get(self.current_tag)
        if not summary:
            return

        self.lbl_selected_tag_info.setText(
            tr("対象タグ:「{tag}」 (計 {total_count} 枚 / 未確認 {unchecked_count} 枚)", tag=summary.tag, total_count=summary.total_count, unchecked_count=summary.unchecked_count)
        )
        self.lbl_grid_header.setText(tr("「{tag}」が含まれる画像 ({total_count} 枚)", tag=summary.tag, total_count=summary.total_count))

        # サムネイルグリッドに該当画像をセット
        self.thumb_grid.set_items(summary.matching_items, target_tag=summary.tag)
        self._update_selection_count()

    def _on_image_selected(self, item: ImageItem):
        self.current_item = item
        self._caption_edit_session = object()  # 画像を選び直したら新しい編集として Undo に積む
        self.lbl_edit_file.setText(tr("編集対象: {filename}", filename=item.filename))
        self.txt_item_caption.blockSignals(True)
        self.txt_item_caption.setPlainText(item.current_caption)
        self.txt_item_caption.blockSignals(False)

    def _on_image_double_clicked(self, item: ImageItem):
        summary = self.cleaner.tag_summaries.get(self.current_tag)
        all_items = summary.matching_items if summary else self.dataset.items
        dlg = ImageDetailDialog(item, all_items=all_items, parent=self)
        dlg.caption_changed.connect(self._on_detail_caption_changed)
        # 拡大画面で開いている間の変更をまとめて1回の Undo にする（何も変えなければ積まない）
        with self.undo_stack.record(self.dataset):
            dlg.exec()

    def _on_detail_caption_changed(self, item: ImageItem):
        if self.current_item == item:
            self.txt_item_caption.blockSignals(True)
            self.txt_item_caption.setPlainText(item.current_caption)
            self.txt_item_caption.blockSignals(False)
        self.refresh_views()
        self.data_changed.emit()

    def _on_image_checked_changed(self):
        self.refresh_views()
        self.data_changed.emit()

    def _on_caption_text_changed(self):
        if not self.current_item:
            return
        new_tags = parse_tags(self.txt_item_caption.toPlainText())
        if new_tags != self.current_item.current_tags:
            # 画像を選んでから最初の変更のときだけ Undo に積む（1文字ごとには積まない）
            self.undo_stack.push_once(self.dataset, self._caption_edit_session, [self.current_item])
            set_tags(self.current_item, new_tags)
        self.data_changed.emit()

    def _check_all_images(self):
        self._set_all_checked(True)

    def _uncheck_all_images(self):
        self._set_all_checked(False)

    def _select_all_cards(self):
        self.thumb_grid.set_all_action_selected(True)

    def _unselect_all_cards(self):
        self.thumb_grid.set_all_action_selected(False)

    def _set_all_checked(self, checked: bool):
        if not self.current_tag:
            return
        with self.undo_stack.record(self.dataset):
            self.thumb_grid.set_all_checked(checked)
        self.refresh_views()
        self.data_changed.emit()

    def _action_delete_all(self):
        """全該当画像から削除 (要件10: 未確認画像がある場合は警告)"""
        if not self.current_tag or self.current_tag not in self.cleaner.tag_summaries:
            return

        summary = self.cleaner.tag_summaries[self.current_tag]
        if summary.unchecked_count > 0:
            res = QMessageBox.warning(
                self,
                tr("未確認画像が含まれています"),
                tr("タグ「{tag}」には未確認の画像が {unchecked_count} 枚残っています。\n\n未確認の画像も含め、すべての該当画像からこのタグを削除しますか？", tag=summary.tag, unchecked_count=summary.unchecked_count),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if res != QMessageBox.Yes:
                return

        with self.undo_stack.record(self.dataset):
            records = self.cleaner.apply_action_to_tag(self.current_tag, "delete_all")
        if records and self.dataset.folder_path:
            self.history_mgr.add_records(str(self.dataset.folder_path), records)

        self.refresh_views()
        self.data_changed.emit()

    def _action_delete_checked(self):
        """確認済み画像だけ削除"""
        if not self.current_tag or self.current_tag not in self.cleaner.tag_summaries:
            return

        summary = self.cleaner.tag_summaries[self.current_tag]
        if summary.checked_count == 0:
            QMessageBox.information(
                self,
                tr("確認済み画像がありません"),
                tr("確認済みの画像が0枚です。確認済みチェックボックスをオンにしてから実行してください。")
            )
            return

        with self.undo_stack.record(self.dataset):
            records = self.cleaner.apply_action_to_tag(self.current_tag, "delete_checked")
        if records and self.dataset.folder_path:
            self.history_mgr.add_records(str(self.dataset.folder_path), records)

        self.refresh_views()
        self.data_changed.emit()

    def _action_keep(self):
        """保留（削除しない）"""
        if not self.current_tag or self.current_tag not in self.cleaner.tag_summaries:
            return

        with self.undo_stack.record(self.dataset):
            self.cleaner.apply_action_to_tag(self.current_tag, "keep")
        self.refresh_views()
        self.data_changed.emit()

    def _update_selection_count(self):
        """選択中画像件数ラベルの更新"""
        total = self.thumb_grid.total_count
        selected = self.thumb_grid.selected_count
        self.lbl_selection_count.setText(tr("選択中: {selected} / {total} 枚", selected=selected, total=total))
        self.btn_add_tag.setEnabled(selected > 0)

    def _action_add_tags(self):
        """選択された画像群に入力されたタグを一括追加"""
        tags_text = self.txt_add_tag.text().strip()
        if not tags_text:
            return

        target_items = self.thumb_grid.get_action_selected_items()
        if not target_items:
            QMessageBox.information(
                self,
                tr("画像未選択"),
                tr("タグを追加する対象の画像がチェック選択されていません。\n画像カードの「選択」チェックボックスをオンにしてください。")
            )
            return

        with self.undo_stack.record(self.dataset):
            modified_count = self.cleaner.add_tags_to_items(tags_text, target_items)
        self.txt_add_tag.clear()

        # 対象画像のうち1枚をフォーカスして個別編集エリアに即座に反映
        if target_items:
            self._on_image_selected(target_items[0])

        # サムネイルカードのツールチップと表示を最新化
        for card in self.thumb_grid.cards:
            card.update_tooltip()

        self.data_changed.emit()

        if modified_count > 0:
            QMessageBox.information(
                self,
                tr("タグ追加完了"),
                tr("選択された {modified_count} 枚の画像にタグを追加しました:\n「{tags_text}」\n\n※ 変更内容は「3. タグソート・保存」タブから確定して保存できます。", modified_count=modified_count, tags_text=tags_text)
            )
        else:
            QMessageBox.information(
                self,
                tr("追加対象なし"),
                tr("指定されたタグ「{tags_text}」は、選択された画像に既に含まれていたため変更はありませんでした。", tags_text=tags_text)
            )

