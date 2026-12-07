"""JSON辞書の全タグの分類先（カテゴリ）を付け替える画面（設定の「辞書設定」タブから開く）。

タグは数千〜数万になるので、行ごとの部品は作らず、モデルで表示する。行を選んで、まとめて移す。
辞書にないタグ（読み込み中の画像のタグと、訳だけがあるタグ）は「未登録」として出し、移すと辞書に登録される。
"""

from pathlib import Path
from typing import Dict, Iterable, List

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from core.dictionary_io import backup_dictionary_file, save_dictionary_atomic
from core.i18n import tr
from core.tag_dictionary import build_custom_tag_dict, load_tag_dictionary, move_tags_to_categories, normalize_tag
from core.tag_translation import MACHINE_TRANSLATIONS_KEY, TRANSLATIONS_KEY, DictionaryTranslations
from ui.style import mark_tag_list
from ui.widgets.translation_ui import get_translator

COLUMN_TAG, COLUMN_TRANSLATION, COLUMN_CATEGORY = range(3)
CHANGED_ROW_COLOR = "#14532d"
UNREGISTERED = ""     # 辞書のどのカテゴリにもないタグの分類先（カテゴリIDは空にならない）


class DictionaryTagsModel(QAbstractTableModel):
    """辞書のタグと分類先。move() は画面の中だけの変更で、ファイルには書かない。"""

    def __init__(self, tags: List[str], categories: Dict[str, str], translations: List[str],
                 labels: Dict[str, str], parent=None):
        super().__init__(parent)
        self.tags = tags
        self.sources = [categories[tag] for tag in tags]     # 開いたときの分類先
        self.targets = list(self.sources)
        self.translations = translations
        self.labels = labels
        self._visible = list(range(len(tags)))

    # ---------------------------------------------------------------- 表示
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._visible)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return (tr("タグ"), tr("訳"), tr("分類先"))[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._visible[index.row()]
        if role == Qt.DisplayRole:
            if index.column() == COLUMN_TAG:
                return self.tags[row]
            if index.column() == COLUMN_TRANSLATION:
                return self.translations[row]
            label = self.labels.get(self.targets[row], self.targets[row])
            if self.targets[row] == self.sources[row]:
                return label
            return f"{self.labels.get(self.sources[row], self.sources[row])} → {label}"
        if role == Qt.BackgroundRole and self.targets[row] != self.sources[row]:
            return QBrush(QColor(CHANGED_ROW_COLOR))
        return None

    # ---------------------------------------------------------------- 絞り込みと移動
    def set_filter(self, text: str, category) -> None:
        """タグか訳に text を含み、開いたときの分類先が category（None なら全部）の行だけを出す。"""
        key = normalize_tag(text)
        self.beginResetModel()
        self._visible = [
            row for row, tag in enumerate(self.tags)
            if (category is None or self.sources[row] == category)
            and (not key or key in normalize_tag(tag) or key in normalize_tag(self.translations[row]))
        ]
        self.endResetModel()

    def move(self, rows: List[int], category: str) -> None:
        """表示している行 rows の分類先を category にする。"""
        for row in rows:
            self.targets[self._visible[row]] = category
        if rows:
            self.dataChanged.emit(self.index(min(rows), 0), self.index(max(rows), COLUMN_CATEGORY))

    def moves(self) -> List[tuple]:
        """開いたときから分類先が変わった (タグ, 分類先)。"""
        return [(tag, target) for tag, source, target in zip(self.tags, self.sources, self.targets) if source != target]


class DictionaryCategoryDialog(QDialog):
    dictionary_saved = Signal()

    def __init__(self, dictionary_path: str, parent=None, dataset_tags: Iterable[str] = ()):
        super().__init__(parent)
        self.dictionary_path = Path(dictionary_path)
        dictionary = load_tag_dictionary(self.dictionary_path)     # 読めなければ例外（呼び出し側で知らせる）
        categories = dictionary.get("categories", {})
        order = [c for c in dictionary.get("category_order", []) if c in categories]
        order += [c for c in categories if c not in order]
        labels = {c: str(categories[c].get("label", c)) for c in order if isinstance(categories[c], dict)}
        self.category_ids = list(labels)

        custom_dict = build_custom_tag_dict(dictionary)
        spellings: Dict[str, str] = {}     # 正規化したタグ → 辞書に書かれた表記（エイリアスは含めない）
        for category_id in self.category_ids:
            for tag in categories[category_id].get("tags", []):
                if isinstance(tag, str) and normalize_tag(tag):
                    spellings.setdefault(normalize_tag(tag), tag)
        # 未登録のタグ。画像の表記を先に使う（custom_dict はエイリアスも含むので、エイリアスは出ない）
        translation_only = [tag for key in (TRANSLATIONS_KEY, MACHINE_TRANSLATIONS_KEY) for tag in dictionary.get(key, {})]
        for tag in [*dataset_tags, *translation_only]:
            key = normalize_tag(tag)
            if key and key not in custom_dict:
                spellings.setdefault(key, tag)
        tags = sorted(spellings.values(), key=str.casefold)
        translator = get_translator()
        tables = DictionaryTranslations.from_dictionary(dictionary)
        translations = [translator.lookup(tag, tables)[0] if translator else "" for tag in tags]
        self.model = DictionaryTagsModel(
            tags, {tag: custom_dict.get(normalize_tag(tag), UNREGISTERED) for tag in tags}, translations,
            {**labels, UNREGISTERED: tr("未登録")}, self)
        self._init_ui(labels)

    def _init_ui(self, labels: Dict[str, str]) -> None:
        self.setWindowTitle(tr("辞書のタグの分類を編集"))
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("タグを選んで移し先のカテゴリを指定し、［移す］を押してください。保存するまで辞書は変わりません。")))
        layout.addWidget(QLabel(tr("「未登録」は、読み込み中の画像のタグと訳だけがあるタグです。移すと辞書に登録されます。")))

        filter_row = QHBoxLayout()
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText(tr("タグや訳で検索"))
        self.edit_search.setClearButtonEnabled(True)
        self.edit_search.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self.edit_search, stretch=1)
        filter_row.addWidget(QLabel(tr("現在の分類で絞り込み:")))
        self.combo_filter = QComboBox()
        self.combo_filter.addItem(tr("すべてのカテゴリ"), None)
        self.combo_filter.addItem(tr("未登録"), UNREGISTERED)
        for category in self.category_ids:
            self.combo_filter.addItem(labels[category], category)
        self.combo_filter.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self.combo_filter)
        layout.addLayout(filter_row)

        self.table = QTableView()
        mark_tag_list(self.table)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAutoScroll(False)     # ドラッグ中に勝手にスクロールしない（辞書エディタと同じ）
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(COLUMN_TAG, 260)
        self.table.setColumnWidth(COLUMN_TRANSLATION, 200)
        self.table.selectionModel().selectionChanged.connect(self._update_state)
        self.model.modelReset.connect(self._update_state)
        layout.addWidget(self.table, stretch=1)

        move_row = QHBoxLayout()
        self.lbl_count = QLabel()
        move_row.addWidget(self.lbl_count, stretch=1)
        move_row.addWidget(QLabel(tr("移し先:")))
        self.combo_target = QComboBox()
        for category in self.category_ids:
            self.combo_target.addItem(labels[category], category)
        move_row.addWidget(self.combo_target)
        self.btn_move = QPushButton(tr("移す"))
        self.btn_move.clicked.connect(self._move_selected)
        move_row.addWidget(self.btn_move)
        layout.addLayout(move_row)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_state()

    # ---------------------------------------------------------------- 操作
    def _selected_rows(self) -> List[int]:
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def _apply_filter(self, *_args) -> None:
        self.model.set_filter(self.edit_search.text(), self.combo_filter.currentData())

    def _move_selected(self) -> None:
        self.model.move(self._selected_rows(), self.combo_target.currentData())
        self._update_state()

    def _update_state(self, *_args) -> None:
        selected = len(self._selected_rows())
        self.lbl_count.setText(tr("表示 {shown} 件 / 選択 {selected} 件 / 変更 {changed} 件", shown=self.model.rowCount(),
                                  selected=selected, changed=len(self.model.moves())))
        self.btn_move.setEnabled(bool(selected))

    def reject(self) -> None:
        if self.model.moves() and QMessageBox.question(
                self, tr("変更を破棄"), tr("保存していない変更があります。破棄して閉じますか？"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        super().reject()

    def _save(self) -> None:
        moves = self.model.moves()
        if not moves:
            self.accept()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            # 開いている間に書かれた内容（自動翻訳の訳など）を消さないよう、読み直してから移す
            dictionary = load_tag_dictionary(self.dictionary_path)
            move_tags_to_categories(dictionary, moves)
            backup_dictionary_file(self.dictionary_path)
            save_dictionary_atomic(self.dictionary_path, dictionary)
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            QMessageBox.critical(self, tr("辞書保存エラー"), tr("辞書を保存できませんでした:\n{error}", error=error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.dictionary_saved.emit()
        self.accept()
