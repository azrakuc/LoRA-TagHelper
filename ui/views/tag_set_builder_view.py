"""タグクレンジング（タブ6）の「🧩 タグセット作成」サブタブ（v0.15）。

左の一覧で画像を選ぶと、右の上にキャプション（見るだけ）を出す。その下で、トリガーや衣装などの
タグセット（名前とタグ）を作ってデータセットのフォルダに保存し、公開用の一覧をまとめてコピーできる。
"""

import logging
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListView, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from core.i18n import tr
from core.tag_set import TagSetEntry, format_publish_text, load_tag_sets, normalize_entries, save_tag_sets
from ui.dialogs import SAVE_CHOICE_CANCEL, SAVE_CHOICE_SAVE, ask_save_tag_sets
from ui.style import LABEL_HINT, LABEL_MUTED, set_label_role
from ui.thumbnails import ThumbnailIconCache
from ui.views.tag_editor_models import ImageListModel, Index
from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = 64
CHILD_INDENT = 24            # 子の行を右へ寄せる幅（px）
NAME_COLUMN_WIDTH = 280
TAGS_EDIT_HEIGHT = 76
SPLITTER_SIZES = (280, 900)
PUBLISH_DIALOG_SIZE = (700, 500)


class _CaptionImageModel(ImageListModel):
    """タグ編集の画像一覧を使う。ここでは編集しないので、ツールチップはファイル名だけにする。"""

    def data(self, index: Index, role: int = Qt.DisplayRole):
        if role == Qt.ToolTipRole:
            item = self.item_at(index.row())
            return item.filename if item else None
        return super().data(index, role)


class _TagSetRow(QWidget):
    """タグセットの 1 行: 左に親・子と名前、右にタグ。"""

    changed = Signal()
    move_requested = Signal(object, int)     # (行, -1 で上へ・+1 で下へ)
    remove_requested = Signal(object)

    def __init__(self, entry: TagSetEntry, suggester=None, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        name_column = QWidget()
        name_column.setFixedWidth(NAME_COLUMN_WIDTH)
        left = QVBoxLayout(name_column)
        left.setContentsMargins(0, 0, 0, 0)
        self.combo_kind = QComboBox()
        self.combo_kind.addItem(tr("親"), False)
        self.combo_kind.addItem(tr("子（上の親の派生）"), True)
        self.combo_kind.setCurrentIndex(1 if entry.is_child else 0)
        left.addWidget(self.combo_kind)
        self.edit_name = QLineEdit(entry.name)
        self.edit_name.setCursorPosition(0)       # 長い名前は、先頭から見せる
        self.edit_name.setPlaceholderText(tr("例: トリガー (Trigger)"))
        left.addWidget(self.edit_name)
        left.addStretch()
        layout.addWidget(name_column)
        self.edit_tags = TagAutocompleteTextEdit()
        self.edit_tags.setAcceptRichText(False)
        self.edit_tags.setTabChangesFocus(True)
        self.edit_tags.setPlaceholderText(tr("タグ（カンマ区切り）"))
        self.edit_tags.setFixedHeight(TAGS_EDIT_HEIGHT)
        self.edit_tags.set_suggester(suggester)
        self.edit_tags.setPlainText(entry.tags)
        layout.addWidget(self.edit_tags, stretch=1)
        buttons = QVBoxLayout()
        self.btn_up = QPushButton("↑")
        self.btn_up.setToolTip(tr("上へ移動"))
        self.btn_down = QPushButton("↓")
        self.btn_down.setToolTip(tr("下へ移動"))
        self.btn_remove = QPushButton("✕")
        self.btn_remove.setToolTip(tr("この行を削除"))
        for button in (self.btn_up, self.btn_down, self.btn_remove):
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._apply_indent()
        self.combo_kind.currentIndexChanged.connect(self._on_kind_changed)
        self.edit_name.textChanged.connect(self._on_edited)
        self.edit_tags.textChanged.connect(self._on_edited)
        self.btn_up.clicked.connect(self._request_up)
        self.btn_down.clicked.connect(self._request_down)
        self.btn_remove.clicked.connect(self._request_remove)

    def entry(self) -> TagSetEntry:
        return TagSetEntry(self.edit_name.text(), self.edit_tags.toPlainText(), bool(self.combo_kind.currentData()))

    def _apply_indent(self) -> None:
        indent = CHILD_INDENT if self.combo_kind.currentData() else 0
        self.layout().setContentsMargins(indent, 0, 0, 0)

    def _on_kind_changed(self, _index: int) -> None:
        self._apply_indent()
        self.changed.emit()

    def _on_edited(self, *_args) -> None:
        self.changed.emit()

    def _request_up(self) -> None:
        self.move_requested.emit(self, -1)

    def _request_down(self) -> None:
        self.move_requested.emit(self, 1)

    def _request_remove(self) -> None:
        self.remove_requested.emit(self)


class PublishDialog(QDialog):
    """公開用の一覧を見て、まとめてコピーする画面。"""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("公開用の一覧"))
        self.resize(*PUBLISH_DIALOG_SIZE)
        layout = QVBoxLayout(self)
        self.view_text = QPlainTextEdit(text)
        self.view_text.setReadOnly(True)
        layout.addWidget(self.view_text)
        self.lbl_copied = QLabel()
        set_label_role(self.lbl_copied, LABEL_HINT)
        self.lbl_copied.hide()
        layout.addWidget(self.lbl_copied)
        buttons = QDialogButtonBox()
        self.btn_copy = buttons.addButton(tr("📋 すべてコピー"), QDialogButtonBox.ActionRole)
        self.btn_copy.clicked.connect(self.copy_all)
        close = buttons.addButton(tr("閉じる"), QDialogButtonBox.RejectRole)
        close.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def copy_all(self) -> None:
        QApplication.clipboard().setText(self.view_text.toPlainText())
        self.lbl_copied.setText(tr("コピーしました。"))
        self.lbl_copied.show()


class TagSetBuilderView(QWidget):
    def __init__(self, dataset, suggester=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.suggester = suggester
        self.rows: List[_TagSetRow] = []
        self._folder: Optional[Path] = None      # タグセットを読んだフォルダ（保存先）
        self._saved: List[TagSetEntry] = []      # ファイルの中身
        self._can_save = False                   # ファイルを読めなかったときは、上書きしない
        self.image_model = _CaptionImageModel(ThumbnailIconCache(box=THUMBNAIL_SIZE, limit=None, fit_to_box=True), self)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self._apply_filter)
        self._build_ui()
        self.reload()
        self.refresh()

    # ================================================================ 画面
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)

        left = QGroupBox(tr("画像"))
        left_layout = QVBoxLayout(left)
        self.edit_filter = QLineEdit()
        self.edit_filter.setPlaceholderText(tr("ファイル名で絞り込み"))
        self.edit_filter.setClearButtonEnabled(True)
        self.edit_filter.textChanged.connect(self._on_filter_text_changed)
        left_layout.addWidget(self.edit_filter)
        self.list_images = QListView()
        self.list_images.setModel(self.image_model)
        self.list_images.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_images.setIconSize(QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        self.list_images.setUniformItemSizes(True)
        self.list_images.selectionModel().currentChanged.connect(self._on_current_changed)
        left_layout.addWidget(self.list_images)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        caption_box = QGroupBox(tr("画像キャプション（見るだけ）"))
        caption_layout = QVBoxLayout(caption_box)
        self.view_caption = QPlainTextEdit()
        self.view_caption.setReadOnly(True)
        self.view_caption.setPlaceholderText(tr("左の一覧で画像を選ぶと、キャプションを表示します。"))
        caption_layout.addWidget(self.view_caption)
        right_layout.addWidget(caption_box, stretch=1)

        sets_box = QGroupBox(tr("タグセット"))
        sets_layout = QVBoxLayout(sets_box)
        container = QWidget()
        self.rows_layout = QVBoxLayout(container)
        self.rows_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(container)
        sets_layout.addWidget(scroll)
        buttons = QHBoxLayout()
        self.btn_add = QPushButton(tr("＋ 追加"))
        self.btn_add.clicked.connect(self.add_parent_row)
        self.btn_add_child = QPushButton(tr("＋ 子を追加"))
        self.btn_add_child.clicked.connect(self.add_child_row)
        buttons.addWidget(self.btn_add)
        buttons.addWidget(self.btn_add_child)
        self.lbl_status = QLabel()
        set_label_role(self.lbl_status, LABEL_MUTED)
        buttons.addWidget(self.lbl_status, stretch=1)
        self.btn_publish = QPushButton(tr("📄 公開用の一覧"))
        self.btn_publish.clicked.connect(self.show_publish_dialog)
        buttons.addWidget(self.btn_publish)
        self.btn_save = QPushButton(tr("💾 保存"))
        self.btn_save.clicked.connect(self.save)
        buttons.addWidget(self.btn_save)
        sets_layout.addLayout(buttons)
        right_layout.addWidget(sets_box, stretch=3)
        splitter.addWidget(right)

        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes(list(SPLITTER_SIZES))
        layout.addWidget(splitter)

    def set_suggester(self, suggester) -> None:
        self.suggester = suggester
        for row in self.rows:
            row.edit_tags.set_suggester(suggester)

    # ================================================================ 画像
    def refresh(self) -> None:
        """データセットの今の状態を、一覧とキャプションに反映する（タグセットの入力欄は変えない）。"""
        if self._dataset_folder() != self._folder:
            self.reload()
        items = self._filtered_items()
        if items != self.image_model.items():
            current = self._current_item()
            name = current.filename if current else None
            self.image_model.set_items(items)
            for row, item in enumerate(items):
                if item.filename == name:
                    self.list_images.setCurrentIndex(self.image_model.index(row))
                    break
        else:
            self.image_model.refresh_rows()
        self._show_caption()

    def _filtered_items(self) -> list:
        text = self.edit_filter.text().strip().lower()
        return [item for item in self.dataset.items if text in item.filename.lower()]

    def _on_filter_text_changed(self, _text: str) -> None:
        self._filter_timer.start()

    def _apply_filter(self) -> None:
        self._filter_timer.stop()
        self.refresh()

    def _current_item(self):
        index = self.list_images.currentIndex()
        return self.image_model.item_at(index.row()) if index.isValid() else None

    def _on_current_changed(self, _current: QModelIndex, _previous: QModelIndex) -> None:
        self._show_caption()

    def _show_caption(self) -> None:
        item = self._current_item()
        text = item.current_caption if item else ""
        if text != self.view_caption.toPlainText():
            self.view_caption.setPlainText(text)

    # ================================================================ タグセット
    def _dataset_folder(self) -> Optional[Path]:
        folder = self.dataset.folder_path
        return Path(folder) if folder and Path(folder).is_dir() else None

    def reload(self) -> None:
        """保存したタグセットを読み直す。同じフォルダに保存していない変更があるときは、入力欄を残す。"""
        folder = self._dataset_folder()
        if folder is not None and folder == self._folder and self.is_modified():
            return
        self._folder = folder
        entries: List[TagSetEntry] = []
        self._can_save = folder is not None
        message = ""
        if folder is not None:
            try:
                entries = load_tag_sets(folder)
            except ValueError as error:
                message = tr("タグセットのファイルが壊れていたため、{name} に移しました。", name=str(error))
            except OSError as error:
                logger.warning("タグセットを読み込めませんでした: %s", error)
                self._can_save = False
                message = tr("タグセットを読み込めないため、保存できません: {error}", error=error)
        self._saved = entries
        self._set_rows(entries)
        if message:
            self.lbl_status.setText(message)

    def entries(self) -> List[TagSetEntry]:
        return [row.entry() for row in self.rows]

    def is_modified(self) -> bool:
        return self._folder is not None and normalize_entries(self.entries()) != self._saved

    def _set_rows(self, entries) -> None:
        for row in list(self.rows):
            self._drop_row(row)
        for entry in entries:
            self._insert_row(entry)
        self._update_state()

    def _insert_row(self, entry: TagSetEntry) -> "_TagSetRow":
        row = _TagSetRow(entry, self.suggester)
        row.changed.connect(self._update_state)
        row.move_requested.connect(self.move_row)
        row.remove_requested.connect(self.remove_row)
        self.rows_layout.insertWidget(len(self.rows), row)   # 末尾の余白の前
        self.rows.append(row)
        return row

    def _drop_row(self, row: "_TagSetRow") -> None:
        self.rows.remove(row)
        self.rows_layout.removeWidget(row)
        row.hide()
        row.deleteLater()    # 行のボタンの処理中に消すので、すぐには壊さない

    def add_parent_row(self) -> None:
        self._add_row(TagSetEntry())

    def add_child_row(self) -> None:
        self._add_row(TagSetEntry(is_child=True))

    def _add_row(self, entry: TagSetEntry) -> None:
        self._insert_row(entry).edit_name.setFocus()
        self._update_state()

    def move_row(self, row: "_TagSetRow", step: int) -> None:
        index = self.rows.index(row)
        target = index + step
        if not 0 <= target < len(self.rows):
            return
        self.rows.pop(index)
        self.rows.insert(target, row)
        self.rows_layout.removeWidget(row)
        self.rows_layout.insertWidget(target, row)
        self._update_state()

    def remove_row(self, row: "_TagSetRow") -> None:
        self._drop_row(row)
        self._update_state()

    def _update_state(self) -> None:
        loaded = self._folder is not None
        modified = self.is_modified()
        self.btn_add.setEnabled(loaded)
        self.btn_add_child.setEnabled(loaded)
        self.btn_save.setEnabled(loaded and self._can_save and modified)
        self.btn_publish.setEnabled(bool(normalize_entries(self.entries())))
        for index, row in enumerate(self.rows):
            row.btn_up.setEnabled(index > 0)
            row.btn_down.setEnabled(index < len(self.rows) - 1)
        self.lbl_status.setText(tr("● 未保存の変更があります") if modified else "")

    def save(self) -> bool:
        """タグを整えて保存する。保存できたら True。"""
        if self._folder is None or not self._can_save:
            return False
        entries = normalize_entries(self.entries())
        try:
            save_tag_sets(self._folder, entries)
        except OSError as error:
            QMessageBox.critical(self, tr("タグセット"), tr("タグセットを保存できませんでした:\n{error}", error=error))
            return False
        self._saved = entries
        self._set_rows(entries)
        self.lbl_status.setText(tr("保存しました。"))
        return True

    def confirm_leave(self, next_folder: Optional[str] = None) -> bool:
        """別のデータセットを開く・アプリを閉じる前に呼ぶ。続けてよければ True。

        next_folder が今と同じフォルダ（読み込み直し）なら、入力欄は残るので聞かない。
        """
        if not self.is_modified():
            return True
        if next_folder is not None and Path(next_folder) == self._folder:
            return True
        choice = ask_save_tag_sets(self, self._folder.name)
        if choice == SAVE_CHOICE_CANCEL:
            return False
        if choice == SAVE_CHOICE_SAVE:
            return self.save()
        self._set_rows(self._saved)     # 保存しない: 保存してある内容に戻す
        return True

    def publish_text(self) -> str:
        return format_publish_text(self.entries())

    def show_publish_dialog(self) -> None:
        PublishDialog(self.publish_text(), self).exec()


__all__ = ["PublishDialog", "TagSetBuilderView"]
