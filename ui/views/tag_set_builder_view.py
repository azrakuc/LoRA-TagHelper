"""タグクレンジング（タブ6）の「🧩 タグセット作成」サブタブ（v0.15）。

左の一覧で画像を選ぶと、右の上にキャプション（見るだけ）を出す。その下で、トリガーや衣装などの
タグセット（名前とタグ）を作ってデータセットのフォルダに保存し、公開用の一覧をまとめてコピーできる。
複数の画像を選んで、表情などのプロンプトを 1 画像 = 1 行で抽出して登録することもできる。
"""

import logging
from collections import Counter
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListView, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from core.emotion_dictionary import find_emotion_name
from core.emotion_sort import emotion_order
from core.i18n import tr
from core.tag_set import TagSetEntry, format_publish_text, load_tag_sets, normalize_entries, save_tag_sets
from core.tag_parser import parse_tags
from core.tag_set_extract import load_excluded_tags, save_excluded_tags
from ui.dialogs import SAVE_CHOICE_CANCEL, SAVE_CHOICE_SAVE, ask_save_tag_sets
from ui.style import LABEL_HINT, LABEL_MUTED, set_label_role
from ui.thumbnails import ThumbnailIconCache
from ui.views.tag_editor_models import ImageListModel, Index
from ui.views.tag_set_emotion_sort import classify_expressions
from ui.views.tag_set_extract_dialog import TagSetExtractDialog
from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit
from ui.widgets.tag_set_dictionary_dialog import TagSetDictionaryDialog

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = 64
CHILD_INDENT = 24            # 子の行を右へ寄せる幅（px）
NAME_COLUMN_WIDTH = 280
TAGS_EDIT_HEIGHT = 76
SPLITTER_SIZES = (280, 900)
PUBLISH_DIALOG_SIZE = (700, 500)
DUPLICATE_NAME_STYLE = "QComboBox { border: 2px solid #f59e0b; } QComboBox QLineEdit { color: #fbbf24; }"
EXPRESSION_HEADING_WORDS = ("表情", "感情", "expression")    # 並べ替える見出し（親の名前にどれかがある）


class _CaptionImageModel(ImageListModel):
    """タグ編集の画像一覧を使う。ここでは編集しないので、ツールチップはファイル名だけにする。"""

    def data(self, index: Index, role: int = Qt.DisplayRole):
        if role == Qt.ToolTipRole:
            item = self.item_at(index.row())
            return item.filename if item else None
        return super().data(index, role)


class _NameCombo(QComboBox):
    """セット名の欄: 自由に入力でき、登録した名前を選んで呼び出せる。"""

    def __init__(self, config_mgr, text: str, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setCompleter(None)                      # 入力の途中で、勝手に補わない
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._fill(text)

    def _fill(self, text: str) -> None:
        self.blockSignals(True)
        self.clear()
        if self.config_mgr is not None:
            self.addItems(self.config_mgr.tag_set_names)
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self.blockSignals(False)

    def showPopup(self):
        self._fill(self.currentText())               # 開くたびに、今の登録を出す
        super().showPopup()

    def wheelEvent(self, event):
        event.ignore()      # 一覧のスクロール中に、名前が変わらないように


class _TagSetRow(QWidget):
    """タグセットの 1 行: 左に親・子と名前、右にタグ。"""

    changed = Signal()
    move_requested = Signal(object, int)     # (行, -1 で上へ・+1 で下へ)
    remove_requested = Signal(object)
    register_requested = Signal(str)

    def __init__(self, entry: TagSetEntry, suggester=None, config_mgr=None, parent=None):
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
        name_row = QHBoxLayout()
        self.combo_name = _NameCombo(config_mgr, entry.name)
        self.edit_name = self.combo_name.lineEdit()
        self.edit_name.setCursorPosition(0)       # 長い名前は、先頭から見せる
        self.edit_name.setPlaceholderText(tr("例: トリガー (Trigger)"))
        name_row.addWidget(self.combo_name, stretch=1)
        self.btn_register = QPushButton("★")
        self.btn_register.setToolTip(tr("この名前を「よく使うセット名」に登録します"))
        self.btn_register.setEnabled(config_mgr is not None)
        self.btn_register.clicked.connect(self._request_register)
        name_row.addWidget(self.btn_register)
        left.addLayout(name_row)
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

    def set_duplicate(self, duplicate: bool) -> None:
        """同じ名前の行があれば、名前の欄に色を付ける。"""
        style = DUPLICATE_NAME_STYLE if duplicate else ""
        if style != self.combo_name.styleSheet():
            self.combo_name.setStyleSheet(style)
            self.combo_name.setToolTip(tr("同じ名前の行があります") if duplicate else "")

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

    def _request_register(self) -> None:
        self.register_requested.emit(self.edit_name.text())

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
    def __init__(self, dataset, suggester=None, config_mgr=None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.config_mgr = config_mgr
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
        self.list_images.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_images.setIconSize(QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        self.list_images.setUniformItemSizes(True)
        self.list_images.selectionModel().currentChanged.connect(self._on_current_changed)
        self.list_images.selectionModel().selectionChanged.connect(self._update_extract_button)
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
        self.btn_extract = QPushButton(tr("🎭 プロンプトセット抽出"))
        self.btn_extract.setToolTip(tr("左の一覧で選んだ画像（Ctrl・Shift で複数）から、1 画像 = 1 行で登録します"))
        self.btn_extract.clicked.connect(self.extract_prompts)
        buttons.addWidget(self.btn_extract)
        self.btn_name = QPushButton(tr("🏷️ 名前を自動で付ける"))
        self.btn_name.setToolTip(tr("「表情」などの見出しの下の行に、タグから感情の辞書の名前を付けます"))
        self.btn_name.clicked.connect(self.assign_emotion_names)
        buttons.addWidget(self.btn_name)
        self.btn_sort = QPushButton(tr("😊 喜怒哀楽で並べ替え"))
        self.btn_sort.setToolTip(tr("「表情」などの見出しの下の行を、喜怒哀楽の順に並べ替えます"))
        self.btn_sort.clicked.connect(self.sort_by_emotion)
        buttons.addWidget(self.btn_sort)
        self.lbl_status = QLabel()
        set_label_role(self.lbl_status, LABEL_MUTED)
        buttons.addStretch(1)
        self.btn_publish = QPushButton(tr("📄 公開用の一覧"))
        self.btn_publish.clicked.connect(self.show_publish_dialog)
        buttons.addWidget(self.btn_publish)
        self.btn_save = QPushButton(tr("💾 保存"))
        self.btn_save.clicked.connect(self.save)
        buttons.addWidget(self.btn_save)
        sets_layout.addLayout(buttons)
        sets_layout.addWidget(self.lbl_status)     # ボタンが多いので、状況の文は下の行に出す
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
            self._replace_items(items)
        else:
            self.image_model.refresh_rows()
        self._show_caption()
        self._update_extract_button()

    def _replace_items(self, items: list) -> None:
        """一覧を作り直す。一覧に残る画像は、選んだままにする。"""
        current = self._current_item()
        current_name = current.filename if current else None
        selected = {item.filename for item in self.selected_items()}
        self.image_model.set_items(items)
        selection = self.list_images.selectionModel()
        for row, item in enumerate(items):
            if item.filename == current_name:
                selection.setCurrentIndex(self.image_model.index(row), QItemSelectionModel.NoUpdate)
            if item.filename in selected:
                selection.select(self.image_model.index(row), QItemSelectionModel.Select)

    def selected_items(self) -> list:
        rows = sorted(index.row() for index in self.list_images.selectionModel().selectedRows())
        return [self.image_model.item_at(row) for row in rows]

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

    def _insert_row(self, entry: TagSetEntry, index: Optional[int] = None) -> "_TagSetRow":
        index = len(self.rows) if index is None else index
        row = _TagSetRow(entry, self.suggester, self.config_mgr)
        row.register_requested.connect(self.register_name)
        row.changed.connect(self._update_state)
        row.move_requested.connect(self.move_row)
        row.remove_requested.connect(self.remove_row)
        self.rows_layout.insertWidget(index, row)   # 末尾なら、余白の前
        self.rows.insert(index, row)
        return row

    def _drop_row(self, row: "_TagSetRow") -> None:
        self.rows.remove(row)
        self.rows_layout.removeWidget(row)
        row.hide()
        row.deleteLater()    # 行のボタンの処理中に消すので、すぐには壊さない

    def register_name(self, name: str) -> None:
        """名前を「よく使うセット名」に足して、設定に保存する。"""
        name = name.strip()
        if not name or self.config_mgr is None:
            return
        names = self.config_mgr.tag_set_names
        if name in names:
            self.lbl_status.setText(tr("「{name}」は登録済みです。", name=name))
            return
        self.config_mgr.tag_set_names = names + [name]
        self.config_mgr.save()
        self.lbl_status.setText(tr("「{name}」をよく使うセット名に登録しました。", name=name))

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

    # ================================================================ プロンプトセット抽出
    def _update_extract_button(self, *_args) -> None:
        self.btn_extract.setEnabled(self._folder is not None and bool(self.selected_items()))

    def extract_prompts(self) -> None:
        """選んだ画像のタグから、除外を選んで 1 画像 = 1 行を登録する（保存は「保存」で行う）。"""
        items = self.selected_items()
        if self._folder is None or not items:
            return
        remembered: set = set()
        can_remember = True
        try:
            remembered = load_excluded_tags(self._folder)
        except OSError as error:
            logger.warning("除外タグを読み込めませんでした: %s", error)
            can_remember = False
        heading = tr("表情 (expression)")
        # 行の名前は、感情の辞書に当てはまればその名前、なければファイル名
        rules = self.config_mgr.emotion_rules if self.config_mgr else []
        images = [(find_emotion_name(item.current_tags, rules) or item.image_path.stem, list(item.current_tags))
                  for item in items]
        dialog = TagSetExtractDialog(images, remembered, self._child_tags(heading), self)
        accepted = dialog.exec() == QDialog.Accepted
        entries, excluded = dialog.entries(), dialog.excluded_tags()
        # 今回の画像にないタグの覚えは残し、あるタグは画面で選んだとおりにする
        excluded |= remembered - dialog.present_tags()
        dialog.deleteLater()
        if not accepted:
            return
        self._add_under_heading(heading, entries)
        if entries and not rules:
            self.lbl_status.setText(tr(
                "感情の辞書が空のため、行の名前はファイル名です。「名前を自動で付ける」で辞書を読み込めます。"))
        if can_remember and excluded != remembered:
            try:
                save_excluded_tags(self._folder, excluded)
            except OSError as error:
                self.lbl_status.setText(tr("除外したタグを覚えられませんでした: {error}", error=error))

    def _heading_range(self, heading: str):
        """見出し（親）の行と、続く子の行の範囲 (開始, 終わり)。見出しがなければ None。"""
        for start, row in enumerate(self.rows):
            entry = row.entry()
            if not entry.is_child and entry.name.strip() == heading:
                end = start + 1
                while end < len(self.rows) and self.rows[end].entry().is_child:
                    end += 1
                return start, end
        return None

    def _child_tags(self, heading: str) -> List[str]:
        found = self._heading_range(heading)
        return [row.entry().tags for row in self.rows[found[0] + 1:found[1]]] if found else []

    def _add_under_heading(self, heading: str, entries: List[TagSetEntry]) -> None:
        if not entries:
            return
        found = self._heading_range(heading)
        if found is None:
            self._insert_row(TagSetEntry(heading))
        end = found[1] if found else len(self.rows)
        for offset, entry in enumerate(entries):
            self._insert_row(entry, end + offset)
        self._update_state()

    # ================================================================ 喜怒哀楽の並べ替え
    def _expression_blocks(self, minimum: int = 2) -> List[tuple]:
        """表情の見出し（親）の下の、子の行の範囲 (開始, 終わり)。子が minimum 行以上のものだけ。"""
        blocks, start, wanted = [], 0, False
        for index, entry in enumerate(self.entries() + [TagSetEntry()]):    # 末尾の番兵で、最後の範囲を閉じる
            if entry.is_child:
                continue
            if wanted and index - start >= minimum:
                blocks.append((start, index))
            start = index + 1
            wanted = any(word in entry.name.lower() for word in EXPRESSION_HEADING_WORDS)
        return blocks

    def assign_emotion_names(self) -> None:
        """表情の見出しの下の行のうち、タグが感情の辞書に当てはまる行の名前を、辞書の名前にする。"""
        rules = self.config_mgr.emotion_rules if self.config_mgr else []
        if not rules:
            rules = self._offer_emotion_dictionary()
        if not rules:
            return
        rows = [row for start, end in self._expression_blocks(1) for row in self.rows[start:end]]
        unmatched = 0
        for row in rows:
            name = find_emotion_name(parse_tags(row.entry().tags), rules)
            if name is None:
                unmatched += 1
            else:
                row.edit_name.setText(name)
                row.edit_name.setCursorPosition(0)
        self._update_state()
        self.lbl_status.setText(tr("{count} 行に名前を付けました（辞書に当てはまらない行: {unmatched}）。",
                                   count=len(rows) - unmatched, unmatched=unmatched))

    def _offer_emotion_dictionary(self) -> list:
        """辞書が空のとき、その場で登録してもらう。登録した内容を返す。"""
        if self.config_mgr is None:
            return []
        answer = QMessageBox.question(
            self, tr("感情の辞書が空です"),
            tr("名前を付けるには、感情の辞書の登録が必要です。今、登録しますか？\n"
               "（［ファイルから読み込む...］で expression.txt を取り込めます）"))
        if answer != QMessageBox.Yes:
            return []
        dialog = TagSetDictionaryDialog(self.config_mgr, self)
        dialog.exec()
        dialog.deleteLater()
        return self.config_mgr.emotion_rules

    def sort_by_emotion(self) -> None:
        blocks = self._expression_blocks()
        if not blocks:
            QMessageBox.information(self, tr("喜怒哀楽で並べ替え"), tr(
                "並べ替える行がありません。名前に「表情」「感情」「expression」がある親の下に、子の行が 2 つ以上必要です。"))
            return
        entries = self.entries()
        targets = [entries[index] for start, end in blocks for index in range(start, end)]
        found = classify_expressions(self, targets)
        if found is None:
            return
        classes, message = found
        offset = 0
        for start, end in blocks:     # 見出しごとに、その中だけで並べ替える
            size = end - start
            order = emotion_order(targets[offset:offset + size], classes[offset:offset + size])
            self._reorder_rows(start, [self.rows[start + i] for i in order])
            offset += size
        self._update_state()
        self.lbl_status.setText(message)

    def _reorder_rows(self, start: int, rows: list) -> None:
        for index, row in enumerate(rows, start):
            self.rows_layout.removeWidget(row)
            self.rows_layout.insertWidget(index, row)
        self.rows[start:start + len(rows)] = rows

    def _update_state(self) -> None:
        loaded = self._folder is not None
        modified = self.is_modified()
        self.btn_add.setEnabled(loaded)
        self.btn_add_child.setEnabled(loaded)
        self._update_extract_button()
        self.btn_save.setEnabled(loaded and self._can_save and modified)
        self.btn_publish.setEnabled(bool(normalize_entries(self.entries())))
        self.btn_sort.setEnabled(bool(self._expression_blocks()))
        self.btn_name.setEnabled(bool(self._expression_blocks(1)))
        names = Counter(row.edit_name.text().strip() for row in self.rows)
        for index, row in enumerate(self.rows):
            name = row.edit_name.text().strip()
            row.set_duplicate(bool(name) and names[name] > 1)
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
