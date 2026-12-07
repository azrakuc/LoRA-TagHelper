"""タブ4「タグ編集」（v0.15 段階 3）: 選んだ画像のタグを、まとめて追加・削除・書き換え・並べ替えする。

左: 画像の一覧（複数選択。タグで絞り込める）、中央: 選んだ画像のタグ、右: 全タグ／共通タグの一覧
（絞り込み・並べ替えができ、選んだタグを選んだ画像・絞り込んだ画像・全画像に追加・削除できる。段階 5）。
変更は ``undo_stack.record`` で囲み（選んだ画像だけを記録する）、1 回の Undo で戻せる（Redo でやり直せる）。保存は今のタブ3・4と同じ（``save_requested``）。
txt のない画像は、タグコピペと同じく編集の対象にしない（一覧には灰色で出し、選べない）。
"""

from functools import partial
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListView, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox, QSplitter, QTextEdit,
    QTreeView, QVBoxLayout, QWidget,
)

from core.config_manager import ConfigManager
from core.dataset import DatasetModel, ImageItem
from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.i18n import tr
from core.tag_dictionary import build_category_labels
from core.tag_edit_service import (
    POSITION_END, POSITION_START, _KeyMemo, add_tags_at, move_tag, remove_tag_from_item, remove_tags, replace_tag,
    set_tags, unique_tags,
)
from core.tag_index import (
    FILTER_ALL, FILTER_ANY, FILTER_NOT, FILTER_XOR, SelectionTag, TagIndex, TagKeyCache, filter_items,
    NEW_TAGS_LAST, SelectionOrder, summarize_selection,
)
from core.tag_parser import parse_tags
from core.tag_sorter import TagSorter, sort_options
from core.undo_stack import UndoStack
from ui.dataset_events import Change
from ui.style import LABEL_MUTED, mark_tag_list, set_label_role
from ui.thumbnails import ThumbnailIconCache
from ui.views.image_preview_window import ImagePreviewWindow
from ui.views.tag_editor_dialogs import SET_EMPTY_ONLY, ReplaceTagDialog, ask_set_to_all_mode
from ui.views.tag_editor_models import (
    COUNT_ORDER_CATEGORY, COUNT_ORDERS, ImageListModel, SelectionTagsModel, TagCountsModel, TagKeyRole,
    arrange_entries, is_editable,
)
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.widgets.translation_ui import (
    dictionary_translations, get_translator, make_translate_button, translate_missing, update_translate_button,
)

OTHER_CATEGORY = "other"   # カテゴリの順の最後に置く「その他」
THUMBNAIL_SIZE = 64   # タグコピペ（タブ4）と同じ。サムネイルのキャッシュを共有する

# 中央の一覧の列の、最初の幅（利用者が自由に変えられる）
TAG_COLUMN_WIDTHS = (
    (SelectionTagsModel.COLUMN_TAG, 260),
    (SelectionTagsModel.COLUMN_TRANSLATION, 200),
    (SelectionTagsModel.COLUMN_COUNT, 80),
    (SelectionTagsModel.COLUMN_CATEGORY, 200),   # 「衣装・装飾・アクセサリー」が切れない幅
)
WORK_DONE_GAP = 24            # 開閉のボタンと「作業完了」のボタンの、少なくともあける間隔
# 絞り込みに使っている条件のボタンの色（押されていることが分かるように）
FILTER_BUTTON_STYLE = "QPushButton:checked { background-color: #2563eb; color: #ffffff; border: 1px solid #93c5fd; }"

# 追加する位置の選択肢（コンボボックスの順）
POSITION_CHOICES = (POSITION_START, POSITION_END, "index")

# 画像の絞り込みの条件（コンボボックスの順）
FILTER_MODES = (FILTER_ALL, FILTER_ANY, FILTER_XOR, FILTER_NOT)
FILTER_DELAY_MS = 250

# 右の一覧のタグを追加・削除する対象（コンボボックスの順）
TARGET_SELECTED, TARGET_FILTERED, TARGET_ALL = "selected", "filtered", "all"
TARGETS = (TARGET_SELECTED, TARGET_FILTERED, TARGET_ALL)


class TagEditorView(QWidget):
    work_marks_changed = Signal()      # 作業完了の印を付け外しした（作業記録に保存する）
    data_changed = Signal()      # タグを変えた（MainWindow が Change.TAGS を通知する）
    save_requested = Signal()
    undo_requested = Signal()
    redo_requested = Signal()

    def __init__(self, dataset: DatasetModel, undo_stack: UndoStack, config_mgr: Optional[ConfigManager] = None,
                 icon_cache: Optional[ThumbnailIconCache] = None, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.config_mgr = config_mgr
        # 「タグの並び → キー」を、全タグの件数と選んだ画像の集計で共有する（Undo で戻った並びも数え直さない）
        self._key_cache = TagKeyCache()
        self._index = TagIndex(self._key_cache)
        self._all_entries: Optional[list] = None   # 右の「全タグ」の行（全タグの件数が変わるまで使い回す）
        self._all_spellings: Dict[str, str] = {}
        self._showing_all_entries = False           # 右の一覧に、今「全タグ」を出しているか
        self._shown_arrangement: tuple = ()          # 右の一覧の今の（絞り込みの文字, 並べ方）
        self._summary: List[SelectionTag] = []
        self._tag_order = SelectionOrder()           # 中央の一覧の行の並び（編集しても場所を変えない）
        self._new_tag_position = NEW_TAGS_LAST      # 追加の操作の間だけ、新しいタグの行を入れる場所
        self._spelling_of_key: Dict[str, str] = {}   # 右の一覧のキー → 追加するときの表記
        self._selected: Optional[List[ImageItem]] = None   # 選んでいる画像（選択が変わったら None）
        self._category_labels: Dict[str, str] = {}
        self._suggester = None
        self._preview_window: Optional[ImagePreviewWindow] = None   # 初めて開くときに作る
        self._pressed_mode: Optional[str] = None     # 押されている条件のボタン（なければ None）
        self.filter_mode_buttons: Dict[str, QPushButton] = {}
        cache = icon_cache or ThumbnailIconCache(box=THUMBNAIL_SIZE, limit=None, fit_to_box=True)
        self.image_model = ImageListModel(cache, self)
        self.tags_model = SelectionTagsModel(self)
        self.counts_model = TagCountsModel(self)
        # 選択の変化は、続けて届くこと（範囲選択・ドラッグ）が多いので、まとめて 1 回で集計する
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(0)
        self._selection_timer.timeout.connect(self._refresh_selection)
        # 絞り込みの入力は、打ち終わるのを少し待ってから 1 回で絞り込む（1 文字ごとに一覧を作り直さない）
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DELAY_MS)
        self._filter_timer.timeout.connect(self.apply_image_filter)
        self._filter: tuple = ((), FILTER_ALL)   # 今の絞り込み（タグ, 条件）
        self._reload_categories()
        self._init_ui()
        self.shortcuts: Dict[str, QShortcut] = {}
        self._build_shortcuts()
        self.refresh_items()

    # ================================================================ 画面
    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_image_panel())
        splitter.addWidget(self._build_tags_panel())
        splitter.addWidget(self._build_counts_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 2)
        layout.addWidget(splitter, stretch=1)

        bottom = QHBoxLayout()
        self.lbl_status = QLabel()
        set_label_role(self.lbl_status, LABEL_MUTED)
        bottom.addWidget(self.lbl_status, stretch=1)
        self.btn_undo = QPushButton(tr("↩️ 元に戻す (Undo)"))
        self.btn_undo.clicked.connect(self.undo_requested.emit)
        bottom.addWidget(self.btn_undo)
        self.btn_redo = QPushButton(tr("↪️ やり直す (Redo)"))
        self.btn_redo.clicked.connect(self.redo_requested.emit)
        bottom.addWidget(self.btn_redo)
        self.btn_save = QPushButton(tr("💾 txtに保存"))
        self.btn_save.clicked.connect(self.save_requested.emit)
        bottom.addWidget(self.btn_save)
        layout.addLayout(bottom)

    def _build_image_panel(self) -> QWidget:
        box = QGroupBox(tr("画像"))
        layout = QVBoxLayout(box)
        # 入力欄は 1 行を使う（条件・解除と同じ行だと、狭くてタグが切れる）
        self.edit_image_filter = TagAutocompleteLineEdit()
        self.edit_image_filter.setPlaceholderText(tr("タグで絞り込む（カンマ区切りで複数）"))
        self.edit_image_filter.textChanged.connect(self._on_filter_text_changed)
        self.edit_image_filter.returnPressed.connect(self.apply_image_filter)
        layout.addWidget(self.edit_image_filter)
        filter_row = QHBoxLayout()
        self.lbl_filter_mode = QLabel()          # 今の条件（条件は右の一覧のボタンで選ぶ）
        set_label_role(self.lbl_filter_mode, LABEL_MUTED)
        filter_row.addWidget(self.lbl_filter_mode)
        filter_row.addStretch()
        self.btn_clear_filter = QPushButton(tr("絞り込みを解除"))
        self.btn_clear_filter.clicked.connect(self.clear_image_filter)
        filter_row.addWidget(self.btn_clear_filter)
        layout.addLayout(filter_row)
        self.list_images = QListView()
        self.list_images.setModel(self.image_model)
        self.list_images.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_images.setIconSize(QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        self.list_images.setUniformItemSizes(True)   # 行の高さを測り直さない（1 万枚でも速い）
        self.list_images.selectionModel().selectionChanged.connect(self._on_image_selection_changed)
        self.list_images.selectionModel().currentChanged.connect(self._follow_image_list)
        self.list_images.clicked.connect(self._follow_image_list)     # プレビューのボタンで移ったあと、同じ行を押す
        self.list_images.doubleClicked.connect(self.open_preview)
        layout.addWidget(self.list_images)
        buttons = QHBoxLayout()
        self.btn_select_all = QPushButton(tr("全選択"))
        self.btn_select_all.clicked.connect(self.list_images.selectAll)
        self.btn_invert = QPushButton(tr("選択の反転"))
        self.btn_invert.clicked.connect(self.invert_selection)
        self.btn_clear_selection = QPushButton(tr("選択を解除"))
        self.btn_clear_selection.clicked.connect(self.list_images.clearSelection)
        for button in (self.btn_select_all, self.btn_invert, self.btn_clear_selection):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        return box

    def _build_tags_panel(self) -> QWidget:
        box = QGroupBox(tr("選んだ画像のタグ"))
        layout = QVBoxLayout(box)
        category_row = QHBoxLayout()
        category_row.addWidget(QLabel(tr("カテゴリ:")))
        self.combo_category = QComboBox()
        self.combo_category.setToolTip(tr("選んだカテゴリのタグだけを表示します"))
        category_row.addWidget(self.combo_category, stretch=1)
        self.lbl_category_count = QLabel()
        set_label_role(self.lbl_category_count, LABEL_MUTED)
        category_row.addWidget(self.lbl_category_count)
        # 中央に出ているタグのうち、訳のないものを訳す（タブ2の「不要タグ削除」と同じ。押せるかは設定に合わせる）
        self.btn_auto_translate = make_translate_button()
        self.btn_auto_translate.clicked.connect(self._auto_translate)
        category_row.addWidget(self.btn_auto_translate)
        layout.addLayout(category_row)
        self._populate_category_filter()
        self.combo_category.currentIndexChanged.connect(self._show_selection_tags)
        self.tree_tags = QTreeView()
        mark_tag_list(self.tree_tags)
        self.tree_tags.setModel(self.tags_model)
        self.tree_tags.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree_tags.setUniformRowHeights(True)
        header = self.tree_tags.header()
        # 列の幅は、どの列も自由に変えられるようにする（伸び縮みする列を作ると、ほかの列の幅を変えるたびに
        # 縮んで読めなくなる）。表より広くなったら、横にスクロールする。「内容に合わせる」にはしない
        # （作り直すたびに全行を測り直して、タグが数千あると 1 秒近くかかる）
        header.setStretchLastSection(False)
        for column, width in TAG_COLUMN_WIDTHS:
            header.setSectionResizeMode(column, QHeaderView.Interactive)
            header.resizeSection(column, width)
        self.tree_tags.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.tree_tags.selectionModel().selectionChanged.connect(self._update_buttons)
        self.tree_tags.selectionModel().currentChanged.connect(self._follow_tag_tree)
        self.tree_tags.clicked.connect(self._follow_tag_tree)
        layout.addWidget(self.tree_tags, stretch=1)
        fold_row = QHBoxLayout()
        self.btn_expand_all = QPushButton(tr("すべて開く"))
        self.btn_expand_all.setToolTip(tr("タグごとの画像の行を、すべて開きます"))
        self.btn_expand_all.clicked.connect(self.tree_tags.expandAll)
        self.btn_collapse_all = QPushButton(tr("すべて閉じる"))
        self.btn_collapse_all.setToolTip(tr("タグごとの画像の行を、すべて閉じます"))
        self.btn_collapse_all.clicked.connect(self.tree_tags.collapseAll)
        fold_row.addWidget(self.btn_expand_all)
        fold_row.addWidget(self.btn_collapse_all)
        fold_row.addSpacing(WORK_DONE_GAP)     # 開閉のボタンと押し間違えないように離して、右に寄せる
        fold_row.addStretch()
        self.btn_work_done = QPushButton(tr("✔ 作業完了"))
        self.btn_work_done.setToolTip(tr(
            "選んだ画像に作業完了の印をつけます（左の一覧の色が変わります）。選んだ画像がすべて完了のときは、解除します。"
            "印はデータセットのフォルダに保存され、次に開いたときも残ります"))
        self.btn_work_done.clicked.connect(self.toggle_work_done)
        fold_row.addWidget(self.btn_work_done)
        layout.addLayout(fold_row)

        add_row = QHBoxLayout()
        self.edit_tag = TagAutocompleteLineEdit()
        self.edit_tag.setPlaceholderText(tr("追加するタグ（カンマ区切りで複数）、または書き換え後のタグ"))
        self.edit_tag.textChanged.connect(self._update_buttons)
        self.edit_tag.returnPressed.connect(self.add_from_input)
        add_row.addWidget(self.edit_tag, stretch=1)
        self.combo_position = QComboBox()
        self.combo_position.addItems([tr("先頭に"), tr("末尾に"), tr("位置を指定")])
        self.combo_position.setCurrentIndex(POSITION_CHOICES.index(POSITION_END))
        self.combo_position.currentIndexChanged.connect(self._update_buttons)
        add_row.addWidget(self.combo_position)
        self.spin_position = QSpinBox()
        self.spin_position.setRange(1, 999)
        self.spin_position.setToolTip(tr("何番目に入れるか（1 が先頭）。タグの数より大きいときは末尾"))
        add_row.addWidget(self.spin_position)
        self.btn_add = QPushButton(tr("＋ 追加"))
        self.btn_add.clicked.connect(self.add_from_input)
        add_row.addWidget(self.btn_add)
        layout.addLayout(add_row)

        edit_row = QHBoxLayout()
        self.btn_remove = QPushButton(tr("－ 削除"))
        self.btn_remove.setToolTip(tr("選んだタグを、選んだ画像から削除します（画像の行を選ぶと、その画像だけから削除）"))
        self.btn_remove.clicked.connect(self.remove_selected_tags)
        self.btn_rename = QPushButton(tr("✎ 書き換え"))
        self.btn_rename.setToolTip(tr("選んだタグ 1 つを、入力欄のタグに書き換えます（選んだ画像だけ）"))
        self.btn_rename.clicked.connect(self.rename_selected_tag)
        self.btn_up = QPushButton(tr("↑"))
        self.btn_up.setToolTip(tr("1 枚を選んでいるとき、選んだタグを 1 つ前へ"))
        self.btn_up.clicked.connect(self.move_selected_tag_up)
        self.btn_down = QPushButton(tr("↓"))
        self.btn_down.setToolTip(tr("1 枚を選んでいるとき、選んだタグを 1 つ後ろへ"))
        self.btn_down.clicked.connect(self.move_selected_tag_down)
        self.btn_sort = QPushButton(tr("⇅ 並べ替え"))
        self.btn_sort.setToolTip(tr(
            "選んだ画像のタグを、タブ3「タグソート・保存」と同じ設定（先頭固定の数・カテゴリの順・辞書）で並べ替えます"))
        self.btn_sort.clicked.connect(self.sort_selected_images)
        for button in (self.btn_remove, self.btn_rename, self.btn_up, self.btn_down, self.btn_sort):
            edit_row.addWidget(button)
        edit_row.addStretch()
        self.btn_replace_all = QPushButton(tr("⇄ 全画像で置き換え"))
        self.btn_replace_all.setToolTip(tr("タグ 1 つを、データセットの全画像で別のタグに置き換えます"))
        self.btn_replace_all.clicked.connect(self.open_replace_dialog)
        edit_row.addWidget(self.btn_replace_all)
        layout.addLayout(edit_row)

        clipboard_row = QHBoxLayout()
        self.btn_copy = QPushButton(tr("📋 コピー"))
        self.btn_copy.setToolTip(tr("1 枚を選んでいるとき、その画像のタグをクリップボードへ（a, b, c の形）"))
        self.btn_copy.clicked.connect(self.copy_tags)
        self.btn_paste = QPushButton(tr("📥 貼り付け"))
        self.btn_paste.setToolTip(tr("クリップボードのタグで、選んだ画像のタグを置き換えます"))
        self.btn_paste.clicked.connect(self.paste_tags)
        self.btn_paste_add = QPushButton(tr("➕ 足して貼り付け"))
        self.btn_paste_add.setToolTip(tr("クリップボードのタグのうち、ないタグだけを選んだ画像の末尾に足します"))
        self.btn_paste_add.clicked.connect(self.paste_tags_adding)
        self.btn_set_to_all = QPushButton(tr("全画像に設定…"))
        self.btn_set_to_all.setToolTip(tr("1 枚を選んでいるとき、その画像のタグを、タグが空の画像か全画像に設定します"))
        self.btn_set_to_all.clicked.connect(self.set_tags_to_all_images)
        for button in (self.btn_copy, self.btn_paste, self.btn_paste_add):
            clipboard_row.addWidget(button)
        clipboard_row.addStretch()
        clipboard_row.addWidget(self.btn_set_to_all)
        layout.addLayout(clipboard_row)
        return box

    def _build_counts_panel(self) -> QWidget:
        box = QGroupBox(tr("タグの一覧"))
        layout = QVBoxLayout(box)
        choice = QHBoxLayout()
        self.radio_all = QRadioButton(tr("全タグ"))
        self.radio_common = QRadioButton(tr("共通タグ"))
        self.radio_common.setToolTip(tr("選んだ画像のすべてにあるタグ"))
        self.radio_all.setChecked(True)
        self._count_mode = QButtonGroup(self)
        for button in (self.radio_all, self.radio_common):
            self._count_mode.addButton(button)
            choice.addWidget(button)
        choice.addStretch()
        self._count_mode.buttonToggled.connect(self._on_count_mode_toggled)
        layout.addLayout(choice)
        arrange = QHBoxLayout()
        self.edit_count_filter = QLineEdit()
        self.edit_count_filter.setPlaceholderText(tr("絞り込む（文字を含むタグ）"))
        self.edit_count_filter.setClearButtonEnabled(True)
        self.edit_count_filter.textChanged.connect(self._refresh_counts)
        arrange.addWidget(self.edit_count_filter, stretch=1)
        self.combo_count_order = QComboBox()
        self.combo_count_order.addItems([
            tr("件数の多い順"), tr("件数の少ない順"), tr("50音順（昇順）"), tr("50音順（降順）"), tr("カテゴリ順")])
        self.combo_count_order.setToolTip(tr(
            "50音順は、英字はアルファベット順。カテゴリ順は、タブ3「タグソート・保存」のカテゴリの順で、"
            "同じカテゴリの中は件数の多い順"))
        self.combo_count_order.currentIndexChanged.connect(self._refresh_counts)
        arrange.addWidget(self.combo_count_order)
        layout.addLayout(arrange)
        self.list_counts = QListView()
        mark_tag_list(self.list_counts)
        self.list_counts.setModel(self.counts_model)
        self.list_counts.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_counts.setUniformItemSizes(True)
        self.list_counts.selectionModel().selectionChanged.connect(self._update_buttons)
        layout.addWidget(self.list_counts, stretch=1)
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel(tr("対象:")))
        self.combo_listed_target = QComboBox()
        self.combo_listed_target.addItems([tr("選んだ画像"), tr("絞り込んだ画像"), tr("全画像")])
        self.combo_listed_target.setToolTip(tr("右の一覧で選んだタグを、どの画像に追加・削除するか"))
        self.combo_listed_target.currentIndexChanged.connect(self._update_buttons)
        buttons.addWidget(self.combo_listed_target)
        self.btn_add_listed = QPushButton(tr("＋ 追加"))
        self.btn_add_listed.clicked.connect(self._add_listed_tags_to_chosen_target)
        self.btn_remove_listed = QPushButton(tr("－ 削除"))
        self.btn_remove_listed.clicked.connect(self._remove_listed_tags_from_chosen_target)
        buttons.addWidget(self.btn_add_listed)
        buttons.addWidget(self.btn_remove_listed)
        layout.addLayout(buttons)
        layout.addWidget(QLabel(tr("選んだタグで、左の画像を絞り込む:")))
        filter_buttons = QHBoxLayout()
        self._filter_mode_group = QButtonGroup(self)
        self._filter_mode_group.setExclusive(False)     # 4 つとも押されていない状態（絞り込みなし）がある
        for mode_id, (mode, label, tip) in enumerate(self._filter_mode_choices()):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setToolTip(tr("{description}\nもう一度押すと、絞り込みを解除します", description=tip))
            button.setStyleSheet(FILTER_BUTTON_STYLE)
            self._filter_mode_group.addButton(button, mode_id)
            self.filter_mode_buttons[mode] = button
            filter_buttons.addWidget(button)
        self._set_pressed_mode(None)
        self._filter_mode_group.idClicked.connect(self._on_filter_mode_clicked)
        layout.addLayout(filter_buttons)
        return box

    def set_suggester(self, suggester) -> None:
        self._suggester = suggester
        self.edit_tag.set_suggester(suggester)
        self.edit_image_filter.set_suggester(suggester)

    # ================================================================ データセットの変更
    def refresh_items(self) -> None:
        """データセットを読み込み直した: 一覧を（今の絞り込みで）作り直し、選択を解除する。"""
        self._filter_timer.stop()
        self.image_model.set_items(self._filtered_items(*self._filter))
        self._selected = None
        self._refresh_selection()

    # ================================================================ 画像の絞り込み
    def _filtered_items(self, tags: Sequence[str], mode: str) -> List[ImageItem]:
        return filter_items(self.dataset.items, tags, mode, self._key_cache) if tags else list(self.dataset.items)

    def is_filtered(self) -> bool:
        return bool(self._filter[0])

    def apply_image_filter(self, *_args) -> None:
        """入力欄のタグと条件で、画像の一覧を絞り込む。絞り込んだ中に残る画像は、選んだままにする。

        一覧は、絞り込みを変えたとき（と読み込み直したとき）だけ作り直す。編集でタグが条件に合わなくなった
        画像も、一覧に残す（作業中に行が消えないように）。
        """
        self._filter_timer.stop()
        tags = tuple(parse_tags(self.edit_image_filter.text()))
        if tags and self._pressed_mode is None:
            self._set_pressed_mode(FILTER_ALL)      # 入力欄で絞り込んだ: 使っている条件（AND）を押した状態にする
        elif not tags and self.is_filtered():
            self._set_pressed_mode(None)            # 絞り込みがなくなった
        new_filter = (tags, self.filter_mode())
        if new_filter == self._filter:
            return
        kept = self.selected_items()
        self._filter = new_filter
        self.image_model.set_items(self._filtered_items(*new_filter))
        self.select_items(kept)

    def _on_filter_text_changed(self, _text: str) -> None:
        self._filter_timer.start()
        self.btn_clear_filter.setEnabled(True)

    def clear_image_filter(self) -> None:
        """絞り込みを解除して、条件のボタンを 4 つとも押されていない状態にする。"""
        self._set_pressed_mode(None)
        self.edit_image_filter.clear()
        self.apply_image_filter()

    def filter_by_tags(self, tags: Sequence[str]) -> None:
        """tags で画像を絞り込む（入力欄に入れて、すぐに絞り込む）。"""
        self.edit_image_filter.setText(", ".join(tags))
        self.apply_image_filter()

    @staticmethod
    def _filter_mode_choices() -> tuple:
        """（条件, ボタンの文字, 説明）。ボタンの並びは FILTER_MODES と同じ。"""
        return (
            (FILTER_ALL, tr("AND"), tr("選んだタグを、すべて持つ画像")),
            (FILTER_ANY, tr("OR"), tr("選んだタグのうち、どれかを持つ画像")),
            (FILTER_XOR, tr("XOR"), tr("選んだタグのうち、ちょうど 1 つだけを持つ画像")),
            (FILTER_NOT, tr("NOT"), tr("選んだタグを、1 つも持たない画像")),
        )

    def filter_mode(self) -> str:
        """今の絞り込みの条件（FILTER_ALL・FILTER_ANY・FILTER_XOR・FILTER_NOT）。どれも押していなければ AND。"""
        return self._pressed_mode or FILTER_ALL

    def _set_pressed_mode(self, mode: Optional[str]) -> None:
        """mode のボタンだけを押された状態にして（None ならすべて離す）、左の条件の表示を合わせる。"""
        self._pressed_mode = mode
        for button_mode, button in self.filter_mode_buttons.items():
            button.setChecked(button_mode == mode)
        self.lbl_filter_mode.setText(
            tr("条件: {mode}", mode=self.filter_mode_buttons[mode].text()) if mode else "")

    def _on_filter_mode_clicked(self, mode_id: int) -> None:
        """条件のボタンを押した: 右の一覧でタグを選んでいればそのタグで、なければ入力欄のタグで絞り込む。

        押されているボタンをもう一度押したときは、絞り込みを解除する。
        """
        mode = FILTER_MODES[mode_id]
        if mode == self._pressed_mode:
            self.clear_image_filter()
            return
        self._set_pressed_mode(mode)
        if not self.filter_by_listed_tags():
            self.apply_image_filter()

    def filter_by_listed_tags(self) -> bool:
        """右の一覧で選んだタグで、今の条件で画像を絞り込む。選んでいなければ何もしない。"""
        tags = self._listed_spellings()
        if not tags:
            return False
        self.filter_by_tags(tags)
        return True

    def filter_by_selected_tags(self) -> bool:
        """中央の一覧で選んだタグ（なければ右の一覧で選んだタグ）で、画像を絞り込む。"""
        rows = self.tree_tags.selectionModel().selectedRows()
        usages = (self.tags_model.usage_at(index) for index in rows if not index.internalId())
        tags = [usage.variants[0] for usage in usages if usage is not None] or self._listed_spellings()
        if not tags:
            return False
        self.filter_by_tags(tags)
        return True

    def apply_dataset_change(self, change) -> None:
        """データセットの変更を表示に反映する（ui.dataset_events から、入れ物の TagManagerView 経由で呼ばれる）。"""
        if change.only_tags_from(self):
            return     # 自分の変更は、その場で表示を更新済み
        if change.has(Change.DICTIONARY):
            self._reload_categories()
            self._populate_category_filter()
        if change.has(Change.LOADED):
            self.refresh_items()
            return
        self.image_model.refresh_rows()
        self._refresh_selection(external=True)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # 隠れている間に、タブ2の自動翻訳などで訳が増えていることがある（データセットの変更ではないので届かない）
        self.tags_model.set_translate(_translation_lookup())
        self.update_translation_controls()

    def update_translation_controls(self) -> None:
        """自動翻訳の設定が変わった: ボタンの押せる・押せないを合わせる（一覧の作り直しはしない）。"""
        update_translate_button(self.btn_auto_translate)

    def _auto_translate(self) -> None:
        """中央の一覧に出ているタグ（選んだ画像のタグを、カテゴリで絞り込んだもの）のうち、訳のないものを訳す。"""
        if translate_missing(self, [usage.key for usage in self.tags_model.usages()]):
            self.tags_model.set_translate(_translation_lookup())     # 行の開閉と選択は変えず、訳の列だけ描き直す

    def _reload_categories(self) -> None:
        """カテゴリの分け方と名前を、設定の辞書から読み直す（壊れていれば組み込みの分け方）。"""
        try:
            custom_dict = self.config_mgr.get_tag_dictionary_custom_dict() if self.config_mgr else None
            legacy_group_map = self.config_mgr.get_tag_dictionary_legacy_group_map() if self.config_mgr else None
            strict_mode = self.config_mgr.sort_strict_mode if self.config_mgr else False
        except Exception:
            custom_dict, legacy_group_map, strict_mode = None, None, False
        # 同じタグのカテゴリは 1 回だけ求める（選び直すたびに数千のタグを分け直さない）
        self._category_of = _KeyMemo(TagSorter.build_group_classifier(custom_dict, legacy_group_map, strict_mode))
        try:
            self._category_labels = self.config_mgr.get_category_labels() if self.config_mgr else build_category_labels()
        except Exception:
            self._category_labels = build_category_labels()
        self._shown_arrangement = ()     # カテゴリ順の右の一覧を、新しい分け方で作り直す

    # ================================================================ 選択
    def selected_items(self) -> List[ImageItem]:
        """選んでいる画像（一覧の順。txt のない画像は含まない）。選択が変わるまでは、求めた結果を使い回す。"""
        if self._selected is None:
            items = (self.image_model.item_at(row) for row in self._selected_rows())
            self._selected = [item for item in items if item is not None and is_editable(item)]
        return list(self._selected)

    def _selected_rows(self) -> List[int]:
        # selectedRows() は 1 万行で 1 回 0.4 秒かかるので、選択の範囲から行を数える
        rows = set()
        for selected_range in self.list_images.selectionModel().selection():
            rows.update(range(selected_range.top(), selected_range.bottom() + 1))
        return sorted(rows)

    def select_items(self, items: Sequence[ImageItem]) -> None:
        """items を選ぶ（ほかの選択は外す）。一覧にない画像・txt のない画像は飛ばす。"""
        rows = sorted(row for row in (self.image_model.row_of(item) for item in items if is_editable(item))
                      if row >= 0)
        self._select_rows(rows)
        self._refresh_selection()

    def _select_rows(self, rows: Sequence[int]) -> None:
        """rows（昇順）を選ぶ。続いた行は 1 つの範囲にまとめる（1 行ずつだと、1 万行で選択が遅い）。"""
        selection = QItemSelection()
        model = self.image_model
        start = previous = None
        for row in list(rows) + [None]:
            if start is not None and (row is None or row != previous + 1):
                selection.select(model.index(start), model.index(previous))
                start = None
            if row is not None and start is None:
                start = row
            previous = row
        self.list_images.selectionModel().select(
            selection, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def invert_selection(self) -> None:
        selected = set(self._selected_rows())
        self._select_rows([row for row in range(self.image_model.rowCount()) if row not in selected])
        self._refresh_selection()

    def _on_image_selection_changed(self, *_args) -> None:
        self._selected = None
        self._selection_timer.start()

    def _refresh_selection(self, external: bool = False) -> None:
        """選んだ画像のタグと、右の一覧・状態の行を作り直す。external は、ほかの画面の変更を反映するとき。"""
        self._selection_timer.stop()
        items = self.selected_items()
        same = self._tag_order.same_selection(items)
        summary = summarize_selection(items, self._key_cache, classify=self._category_of.__getitem__)
        self._summary = self._tag_order.arrange(items, summary, self._new_tag_position, external)
        self._show_selection_tags(keep_view=same)
        self._refresh_counts()
        self._update_preview()          # タグを編集したあとの、プレビューのタグの表示

    def _show_selection_tags(self, *_args, keep_view: bool = True) -> None:
        """中央の一覧を、今の集計とカテゴリの絞り込みで作り直す。

        keep_view（同じ画像を選んでいる）なら、閉じた行と、見えている位置を保つ。
        """
        kept = _selected_keys(self.tree_tags)
        view_state = _tree_view_state(self.tree_tags, self.tags_model) if keep_view else None
        shown = self._tags_in_chosen_category()
        # モデル（子の部品）に画面のメソッドを持たせない（循環して画面が消えなくなる。#23）
        self.tags_model.set_summary(shown, len(self.selected_items()),
                                    partial(_category_label, self._category_labels), _translation_lookup())
        self.tree_tags.expandAll()      # 画像ごとにタグを調整する作業なので、開いておくのが基本（上限は設けない）
        if view_state is not None:
            _restore_tree_view(self.tree_tags, self.tags_model, view_state)
        _select_keys(self.tree_tags, kept)
        filtered = self.combo_category.currentData() is not None
        self.lbl_category_count.setText(
            tr("{shown} / {total} 件", shown=len(shown), total=len(self._summary)) if filtered else "")
        self._update_buttons()

    def _populate_category_filter(self) -> None:
        """カテゴリの絞り込みの選択肢（タブ3のカテゴリの順）を作る。選んでいたカテゴリは保つ。"""
        current = self.combo_category.currentData()
        self.combo_category.blockSignals(True)
        self.combo_category.clear()
        self.combo_category.addItem(tr("全カテゴリ"), None)
        for category in self._category_order():
            self.combo_category.addItem(_category_label(self._category_labels, category), category)
        self.combo_category.setCurrentIndex(max(0, self.combo_category.findData(current)) if current else 0)
        self.combo_category.blockSignals(False)

    def _tags_in_chosen_category(self) -> List[SelectionTag]:
        """選んだカテゴリのタグ。カテゴリの順にないカテゴリは「その他」とする（並べ替えで末尾になるのと同じ）。"""
        chosen = self.combo_category.currentData()
        if chosen is None:
            return list(self._summary)
        order = set(self._category_order())
        return [usage for usage in self._summary
                if (usage.category if usage.category in order else OTHER_CATEGORY) == chosen]

    def _on_count_mode_toggled(self, _button, checked: bool) -> None:
        if checked:
            self._refresh_counts()

    def _refresh_counts(self, *_args) -> None:
        order = COUNT_ORDERS[self.combo_count_order.currentIndex()]
        groups = self._category_order() if order == COUNT_ORDER_CATEGORY else ()
        arrangement = (self.edit_count_filter.text(), order, groups)
        if self.radio_all.isChecked():
            # 全タグの件数も並べ方も変わっていなければ（選択を変えただけ）、一覧を作り直さない
            self._sync_index()
            if self._all_entries is None:
                counts = self._index.tag_counts()
                self._all_entries = [(entry.key, entry.label, entry.count) for entry in counts]
                self._all_spellings = {entry.key: entry.variants[0] for entry in counts}
            elif self._showing_all_entries and self._shown_arrangement == arrangement:
                self._update_buttons()
                return
            entries = self._all_entries
            self._spelling_of_key = self._all_spellings
        else:
            selected = len(self.selected_items())
            common = [usage for usage in self._summary if selected and usage.count == selected]
            entries = [(usage.key, usage.label, usage.count) for usage in common]
            self._spelling_of_key = {usage.key: usage.variants[0] for usage in common}
        kept = _selected_keys(self.list_counts)
        self._show_count_entries(entries, *arrangement)
        self._showing_all_entries = self.radio_all.isChecked()
        self._shown_arrangement = arrangement
        _select_keys(self.list_counts, kept)
        self._update_buttons()

    def _category_order(self) -> tuple:
        """タブ3「タグソート・保存」のカテゴリの順（「その他」は最後）。読めなければ組み込みの順。"""
        try:
            order = self.config_mgr.get_tag_dictionary_group_order() if self.config_mgr else None
        except Exception:
            order = None
        return tuple(group for group in (order or DEFAULT_GROUP_ORDER) if group != OTHER_CATEGORY) + (OTHER_CATEGORY,)

    def _show_count_entries(self, entries: Sequence[tuple], text: str, order: str, groups: tuple) -> None:
        """右の一覧に、entries を絞り込んで並べて出す。カテゴリ順のときは、行にカテゴリ名を添える。"""
        if order != COUNT_ORDER_CATEGORY:
            self.counts_model.set_entries(arrange_entries(entries, text, order))
            return
        category_of = {entry[0]: self._category_of[self._spelling_of_key[entry[0]]] for entry in entries}
        ranks = {group: rank for rank, group in enumerate(groups)}
        last = ranks[OTHER_CATEGORY]
        arranged = arrange_entries(entries, text, order, lambda entry: ranks.get(category_of[entry[0]], last))
        self.counts_model.set_entries(
            arranged, {key: _category_label(self._category_labels, group) for key, group in category_of.items()})

    def _sync_index(self) -> None:
        """全タグの件数を今のタグに合わせる。件数が変わったら、右の「全タグ」の行を作り直す印をつける。"""
        if self._index.sync(self.dataset.items):
            self._all_entries = None

    def _update_buttons(self, *_args) -> None:
        items = self.selected_items()
        tag_rows = self.tree_tags.selectionModel().selectedRows()
        has_text = bool(parse_tags(self.edit_tag.text()))
        single_tag = len(tag_rows) == 1 and not tag_rows[0].internalId()
        self.btn_add.setEnabled(bool(items) and has_text)
        self.spin_position.setEnabled(self.combo_position.currentIndex() == POSITION_CHOICES.index("index"))
        self.btn_remove.setEnabled(bool(items) and bool(tag_rows))
        self.btn_rename.setEnabled(bool(items) and single_tag and len(parse_tags(self.edit_tag.text())) == 1)
        self.btn_sort.setEnabled(bool(items))
        self.btn_work_done.setEnabled(bool(items))
        self.btn_work_done.setText(tr("↺ 完了を解除") if _all_work_done(items) else tr("✔ 作業完了"))
        self.btn_copy.setEnabled(len(items) == 1)
        self.btn_paste.setEnabled(bool(items))
        self.btn_paste_add.setEnabled(bool(items))
        self.btn_set_to_all.setEnabled(len(items) == 1)
        # カテゴリで絞り込んでいる間は、隠れたタグをまたぐ移動が見えないので、移動できないようにする
        filtered = self.combo_category.currentData() is not None
        can_move = len(items) == 1 and single_tag and not filtered
        move_tip = tr("カテゴリの絞り込み中は移動できません") if filtered else ""
        for button in (self.btn_up, self.btn_down):
            button.setEnabled(can_move)
            button.setToolTip(move_tip)
        listed = bool(self.list_counts.selectionModel().selectedRows())
        target = TARGETS[self.combo_listed_target.currentIndex()]
        has_target = bool(items) if target == TARGET_SELECTED else self.image_model.rowCount() > 0
        self.btn_add_listed.setEnabled(has_target and listed)
        self.btn_remove_listed.setEnabled(has_target and listed)
        self.btn_clear_filter.setEnabled(self.is_filtered() or bool(self.edit_image_filter.text()))
        self.btn_undo.setEnabled(self.undo_stack.can_undo)
        self.btn_redo.setEnabled(self.undo_stack.can_redo)
        if self.is_filtered():
            status = tr("選択: {selected} 枚 / 絞り込み: {shown} 枚 / 全 {total} 枚　未保存の変更: {modified} 枚",
                        selected=len(items), shown=self.image_model.rowCount(), total=self.dataset.total_images,
                        modified=self.dataset.total_modified)
        else:
            status = tr("選択: {selected} 枚 / 全 {total} 枚　未保存の変更: {modified} 枚",
                        selected=len(items), total=self.dataset.total_images, modified=self.dataset.total_modified)
        self.lbl_status.setText(status)

    # ================================================================ 作業完了の印
    def toggle_work_done(self, *_args) -> bool:
        """選んだ画像に作業完了の印をつける。すべてについているときは外す（混ざっていれば、すべてにつける）。

        印はタグを変えないので、Undo にも未保存の変更にも数えない。作業記録には、すぐ保存する。
        """
        items = self.selected_items()
        if not items:
            return False
        done = not _all_work_done(items)
        for item in items:
            item.is_work_done = done
        self.image_model.refresh_rows()
        self._update_buttons()
        self.work_marks_changed.emit()
        return True

    # ================================================================ 編集
    def _edit(self, items: Sequence[ImageItem], operation: Callable[[], object]) -> bool:
        """operation を Undo の記録で囲んで実行し、変わったら表示を更新して通知する。変わったら True。

        operation が変えるのは items（選んだ画像）だけなので、Undo にはその画像だけを写して比べる。
        """
        with self.undo_stack.record(self.dataset, items) as record:
            operation()
        if record.changed:
            self.image_model.refresh_rows()
            self._refresh_selection()
            self.data_changed.emit()
        else:
            self._update_buttons()
        return record.changed

    def _position(self):
        choice = POSITION_CHOICES[self.combo_position.currentIndex()]
        return self.spin_position.value() - 1 if choice == "index" else choice

    def add_from_input(self) -> bool:
        """入力欄のタグを、選んだ画像の指定した位置に追加する（付いているタグは飛ばす）。"""
        items, tags = self.selected_items(), parse_tags(self.edit_tag.text())
        if not items or not tags:
            return False
        changed = self._add_at_chosen_position(items, tags)
        if changed:
            self.edit_tag.clear()
        return changed

    def _add_at_chosen_position(self, items: Sequence[ImageItem], tags: Sequence[str]) -> bool:
        """tags を items の指定した位置に追加する。中央の一覧の新しい行も、指定した位置に出す。"""
        position = self._position()
        self._new_tag_position = position
        try:
            return self._edit(items, partial(add_tags_at, items, tags, position, cache=self._key_cache))
        finally:
            self._new_tag_position = NEW_TAGS_LAST

    def remove_selected_tags(self) -> bool:
        """選んだタグを削除する。タグの行は選んだ画像すべてから、画像の行はその画像だけから。"""
        items = self.selected_items()
        rows = self.tree_tags.selectionModel().selectedRows()
        whole = [self.tags_model.usage_at(index) for index in rows if not index.internalId()]
        single = [(self.tags_model.item_at(index), self.tags_model.usage_at(index))
                  for index in rows if index.internalId()]

        cache = self._key_cache

        def remove():
            remove_tags(items, [variant for usage in whole if usage for variant in usage.variants], cache=cache)
            for item, usage in single:
                if item is not None and usage is not None:
                    remove_tag_from_item(item, usage.key)
        return bool(items and rows) and self._remove_keeping_selection(items, remove)

    def _remove_keeping_selection(self, items: Sequence[ImageItem], operation: Callable[[], object]) -> bool:
        """削除の operation を実行する。中央の一覧で選んでいた行がすべてなくなったら、次の行を選ぶ。"""
        anchor = _first_selected_position(self.tree_tags)
        before = list(self.tags_model.usages())
        changed = self._edit(items, operation)
        if changed and anchor is not None and not self.tree_tags.selectionModel().hasSelection():
            _select_after_removal(self.tree_tags, self.tags_model, before, anchor)
        return changed

    def rename_selected_tag(self) -> bool:
        """選んだタグ 1 つを、入力欄のタグに書き換える（選んだ画像だけ）。"""
        usage, new_tags = self._selected_usage(), parse_tags(self.edit_tag.text())
        items = self.selected_items()
        if usage is None or len(new_tags) != 1 or not items:
            return False
        self._tag_order.replace(usage.key, self._key_cache.key_of[new_tags[0]])
        changed = self._edit(items, partial(replace_tag, items, usage.variants[0], new_tags[0], cache=self._key_cache))
        if changed:
            self.edit_tag.clear()
        return changed

    def move_selected_tag_up(self) -> bool:
        return self._move_selected_tag(-1)

    def move_selected_tag_down(self) -> bool:
        return self._move_selected_tag(+1)

    def _move_selected_tag(self, offset: int) -> bool:
        items, usage = self.selected_items(), self._selected_usage()
        if len(items) != 1 or usage is None or self.combo_category.currentData() is not None:
            return False
        changed = self._edit(items, lambda: move_tag(items[0], usage.key, offset))
        if changed:   # 動かしたタグを選んだままにする（続けて動かせるように）
            row = self.tags_model.row_of_key(usage.key)
            if row >= 0:
                # setCurrentIndex は押しているキーを見る（Ctrl+PageUp だと Ctrl+クリックと同じく選択を外す）ので、
                # 選び方を指定する
                self.tree_tags.selectionModel().setCurrentIndex(
                    self.tags_model.index(row, 0), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        return changed

    def replace_in_all_images(self, old: str, new: str) -> int:
        """データセットの全画像で、old と同じタグ（すべての表記）を new に置き換える（1 回の Undo で戻せる）。

        処理はタブ6と同じ ``replace_tag``（new がすでにある画像では old を消すだけ）。変わった画像の数を返す。
        """
        items = self.target_items(TARGET_ALL)
        changed: List[ImageItem] = []
        if items and old.strip() and new.strip():
            self._tag_order.replace(self._key_cache.key_of[old], self._key_cache.key_of[new])
            self._edit(items, partial(replace_all_collecting, changed, items, old, new, self._key_cache))
        return len(changed)

    def open_replace_dialog(self, *_args) -> int:
        """置き換えのダイアログを開く（選んでいるタグを、置き換える前のタグに入れておく）。変わった画像の数を返す。"""
        usage = self._selected_usage()
        listed = self._listed_spellings()
        old_tag = usage.variants[0] if usage is not None else (listed[0] if len(listed) == 1 else "")
        self._sync_index()
        dialog = ReplaceTagDialog(self._index.count, old_tag, self._suggester, self)
        try:
            if dialog.exec() != QDialog.Accepted or dialog.tags() is None:
                return 0
            old, new = dialog.tags()
        finally:
            dialog.deleteLater()
        return self.replace_in_all_images(old, new)

    def sort_selected_images(self, *_args) -> bool:
        """選んだ画像のタグを、タブ3と同じ設定で並べ替える（1 回の Undo で戻せる。T5: 対象は選んだ画像）。

        先頭固定の数は設定に保存された値（タブ3の入力欄の初期値）、カテゴリの順はタブ3で保存した順を使う。
        """
        items = self.selected_items()
        if not items:
            return False
        try:
            options = sort_options(self.config_mgr)
        except Exception as error:
            QMessageBox.critical(self, tr("辞書読み込みエラー"), tr("タグ辞書を読み込めませんでした:\n{error}", error=error))
            return False
        self._tag_order.reset()          # 並べ替えは、中央の一覧の行も並べ直す
        changed = self._edit(items, lambda: TagSorter.sort_items(items, **options))
        if not changed:                  # タグが整列済みでも、行は並べ直す
            self._refresh_selection()
        return changed

    def open_preview(self, index=None) -> bool:
        """画像の一覧の index（渡さなければ今の行）の画像を、別ウィンドウで大きく見る。

        ウィンドウは開いたままタグを編集でき（モーダルではない）、大きさと位置を自由に変えられる。開いている間は、
        画像の一覧の行か、中央の表の画像の行を選ぶと、その画像を表示する。ウィンドウの前後のボタンは、画像の一覧の
        順に表示だけを移す（選択は変えない）。タグの編集は普通のタグ編集と同じで、1 回ごとに Undo できる。
        """
        if index is None or not index.isValid():
            index = self.list_images.currentIndex()
        item = self.image_model.item_at(index.row()) if index.isValid() else None
        if item is None:
            return False
        if self._preview_window is None:
            self._preview_window = ImagePreviewWindow(self)
            self._preview_window.step_requested.connect(self._step_preview)
        self._show_in_preview(item)
        self._preview_window.show()
        self._preview_window.raise_()
        self._preview_window.activateWindow()
        return True

    def _show_in_preview(self, item: Optional[ImageItem]) -> None:
        """プレビューのウィンドウに item（None なら空）を、画像の一覧の中の位置と一緒に出す。"""
        row = self.image_model.row_of(item) if item is not None else -1
        self._preview_window.set_item(item if row >= 0 else None, row + 1, self.image_model.rowCount())

    def _preview_is_open(self) -> bool:
        return self._preview_window is not None and self._preview_window.isVisible()

    def _follow_image_list(self, index, *_args) -> None:
        """画像の一覧で行を選んだ: 開いているプレビューを、その画像にする。"""
        if self._preview_is_open() and index.isValid():
            self._show_in_preview(self.image_model.item_at(index.row()))

    def _follow_tag_tree(self, index, *_args) -> None:
        """中央の表で画像の行（タグの下の行）を選んだ: 開いているプレビューを、その画像にする。"""
        item = self.tags_model.item_at(index) if self._preview_is_open() else None
        if item is not None:
            self._show_in_preview(item)

    def _step_preview(self, step: int) -> None:
        """プレビューの前後のボタン: 画像の一覧の順に、step だけ移った画像を出す。"""
        shown = self._preview_window.current_item()
        row = (self.image_model.row_of(shown) if shown is not None else -1) + step
        if 0 <= row < self.image_model.rowCount():
            self._show_in_preview(self.image_model.item_at(row))

    def _update_preview(self) -> None:
        """タグや一覧が変わった: 開いているプレビューは同じ画像のまま、表示を合わせる。

        その画像が一覧からなくなった（読み込み直し・絞り込み）ときは、一覧の今の行（なければ空）にする。
        """
        if not self._preview_is_open():
            return
        item = self._preview_window.current_item()
        if item is None or self.image_model.row_of(item) < 0:
            current = self.list_images.currentIndex()
            item = self.image_model.item_at(current.row()) if current.isValid() else None
        self._show_in_preview(item)

    # ---------------------------------------------------------------- コピー・貼り付け（決定 f-1〜f-4）
    def copy_tags(self, *_args) -> bool:
        """1 枚だけ選んでいるとき、その画像のタグを OS のクリップボードへ（a, b, c の形）。"""
        items = self.selected_items()
        if len(items) != 1:
            return False
        QGuiApplication.clipboard().setText(", ".join(items[0].current_tags))
        return True

    def _clipboard_tags(self) -> List[str]:
        return unique_tags(parse_tags(QGuiApplication.clipboard().text()))

    def paste_tags(self, *_args) -> bool:
        """クリップボードのタグで、選んだ画像（複数可）のタグを置き換える。タグがなければ何もしない。"""
        items, tags = self.selected_items(), self._clipboard_tags()
        if not items or not tags:
            return False
        return self._edit(items, lambda: [set_tags(item, tags) for item in items])

    def paste_tags_adding(self, *_args) -> bool:
        """クリップボードのタグのうち、ないタグだけを、選んだ画像の末尾に足す（タグコピペと同じ）。"""
        items, tags = self.selected_items(), self._clipboard_tags()
        if not items or not tags:
            return False
        return self._edit(items, partial(add_tags_at, items, tags, POSITION_END, cache=self._key_cache))

    def set_tags_to_all_images(self, *_args) -> bool:
        """1 枚の画像のタグを、タグが空の画像だけか、全画像（置き換え）に設定する（確認してから。1 回の Undo）。

        「全画像」は、絞り込んでいるときもデータセットの全画像（T6）。
        """
        items = self.selected_items()
        if len(items) != 1 or not items[0].current_tags:
            return False
        source, tags = items[0], list(items[0].current_tags)
        targets = [item for item in self.target_items(TARGET_ALL) if item is not source]
        empty = [item for item in targets if not item.current_tags]
        mode = ask_set_to_all_mode(self, source.filename, len(tags), len(empty), len(targets))
        if mode is None:
            return False
        chosen = empty if mode == SET_EMPTY_ONLY else targets
        return bool(chosen) and self._edit(chosen, lambda: [set_tags(item, tags) for item in chosen])

    def _selected_usage(self) -> Optional[SelectionTag]:
        rows = self.tree_tags.selectionModel().selectedRows()
        if len(rows) != 1 or rows[0].internalId():
            return None
        return self.tags_model.usage_at(rows[0])

    def _listed_spellings(self) -> List[str]:
        rows = sorted(index.row() for index in self.list_counts.selectionModel().selectedRows())
        entries = (self.counts_model.entry_at(row) for row in rows)
        return [self._spelling_of_key[entry[0]] for entry in entries if entry is not None]

    def target_items(self, target: str) -> List[ImageItem]:
        """target（選んだ画像・絞り込んだ画像・全画像）の画像。txt のない画像は含まない。

        絞り込んでいないときの「絞り込んだ画像」は、一覧の全画像。
        """
        if target == TARGET_SELECTED:
            return self.selected_items()
        source = self.image_model.items() if target == TARGET_FILTERED else self.dataset.items
        return [item for item in source if is_editable(item)]

    def _add_listed_tags_to_chosen_target(self) -> bool:
        return self.add_listed_tags(TARGETS[self.combo_listed_target.currentIndex()])

    def _remove_listed_tags_from_chosen_target(self) -> bool:
        return self.remove_listed_tags(TARGETS[self.combo_listed_target.currentIndex()])

    def add_listed_tags(self, target: str = TARGET_SELECTED) -> bool:
        """右の一覧で選んだタグを、target の画像の指定した位置に追加する（1 回の Undo で戻せる）。"""
        return self.add_tags_to(target, self._listed_spellings())

    def remove_listed_tags(self, target: str = TARGET_SELECTED) -> bool:
        """右の一覧で選んだタグを、target の画像から削除する（1 回の Undo で戻せる）。"""
        return self.remove_tags_from(target, self._listed_spellings())

    def add_tags_to(self, target: str, tags: Sequence[str]) -> bool:
        items, tags = self.target_items(target), list(tags)
        if not items or not tags:
            return False
        return self._add_at_chosen_position(items, tags)

    def remove_tags_from(self, target: str, tags: Sequence[str]) -> bool:
        items, tags = self.target_items(target), list(tags)
        if not items or not tags:
            return False
        return self._remove_keeping_selection(items, partial(remove_tags, items, tags, cache=self._key_cache))

    # ================================================================ ホットキー（段階 5、BDTM と同じ既定のキー）
    def _build_shortcuts(self) -> None:
        """タグ編集の画面にフォーカスがあるときだけ効くキー。アプリ全体のキー（Ctrl+Z・Ctrl+Y・Ctrl+S など）は
        使わない（T1・T2）。入力欄では、文字の入力・コピー・貼り付けを優先する（入力欄がキーを使う）。"""
        keys = (
            ("Ctrl+E", self.focus_tag_input),
            ("Ctrl+D", self.remove_selected_tags),
            ("Ctrl+PgUp", self.move_selected_tag_up),
            ("Ctrl+PgDown", self.move_selected_tag_down),
            ("Ctrl+F", self.find_selected_tag_in_list),
            ("Ctrl+W", self.add_hotkey_tags_to_all),
            ("Shift+W", self.add_hotkey_tags_to_selected),
            ("Ctrl+Shift+W", self.add_hotkey_tags_to_filtered),
            ("Ctrl+R", self.remove_hotkey_tags_from_all),
            ("Shift+R", self.remove_hotkey_tags_from_selected),
            ("Ctrl+Shift+R", self.remove_hotkey_tags_from_filtered),
            ("Ctrl+G", self.open_replace_dialog),
            ("Ctrl+Shift+F", self.filter_by_selected_tags),
            ("Ctrl+Shift+G", self.clear_image_filter),
            ("Shift+F", self.focus_count_filter),
            ("Shift+G", self.edit_count_filter.clear),
            ("Ctrl+1", self.list_images.setFocus),
            ("Ctrl+2", self.tree_tags.setFocus),
            ("Ctrl+3", self.list_counts.setFocus),
            ("Ctrl+C", self.copy_tags),
            ("Ctrl+V", self.paste_tags),
            ("Ctrl+Shift+V", self.paste_tags_adding_by_hotkey),
        )
        for key, slot in keys:
            self._add_shortcut(key, slot, self, Qt.WidgetWithChildrenShortcut)
        # Space は画像の一覧だけ（ほかの一覧・入力欄では Space のまま）
        self._add_shortcut("Space", self.open_preview, self.list_images, Qt.WidgetShortcut)

    def _add_shortcut(self, key: str, slot, widget: QWidget, context) -> None:
        shortcut = QShortcut(QKeySequence(key), widget)
        shortcut.setContext(context)
        shortcut.activated.connect(slot)   # 部品のメソッドをそのままつなぐ（lambda・partial で持たない。#23）
        self.shortcuts[key] = shortcut

    def focus_tag_input(self) -> None:
        self.edit_tag.setFocus()
        self.edit_tag.selectAll()

    def focus_count_filter(self) -> None:
        self.edit_count_filter.setFocus()
        self.edit_count_filter.selectAll()

    def find_selected_tag_in_list(self) -> bool:
        """中央の一覧で選んだタグを、右の「全タグ」の一覧で選び、見える位置に出す。"""
        usage = self._selected_usage()
        if usage is None:
            return False
        self.radio_all.setChecked(True)
        if self.counts_model_row(usage.key) < 0:
            self.edit_count_filter.clear()     # 絞り込みで隠れていたら、絞り込みを解く
        row = self.counts_model_row(usage.key)
        if row < 0:
            return False
        index = self.counts_model.index(row)
        self.list_counts.selectionModel().setCurrentIndex(   # Ctrl+F の Ctrl で選択が外れないように
            index, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.list_counts.scrollTo(index)
        self.list_counts.setFocus()
        return True

    def counts_model_row(self, key: str) -> int:
        """右の一覧の key の行（なければ -1）。"""
        model = self.counts_model
        return next((row for row in range(model.rowCount()) if model.entry_at(row)[0] == key), -1)

    def _hotkey_tags(self) -> List[str]:
        """ホットキーで追加・削除するタグ: 中央の一覧にフォーカスがあればそこで選んだタグ、なければ右の一覧で
        選んだタグ、それもなければ入力欄のタグ。"""
        if self.tree_tags.hasFocus():
            rows = self.tree_tags.selectionModel().selectedRows()
            usages = (self.tags_model.usage_at(index) for index in rows if not index.internalId())
            tags = [usage.variants[0] for usage in usages if usage is not None]
            if tags:
                return tags
        return self._listed_spellings() or parse_tags(self.edit_tag.text())

    def add_hotkey_tags_to_all(self) -> bool:
        return self.add_tags_to(TARGET_ALL, self._hotkey_tags())

    def add_hotkey_tags_to_selected(self) -> bool:
        return self.add_tags_to(TARGET_SELECTED, self._hotkey_tags())

    def add_hotkey_tags_to_filtered(self) -> bool:
        return self.add_tags_to(TARGET_FILTERED, self._hotkey_tags())

    def remove_hotkey_tags_from_all(self) -> bool:
        return self.remove_tags_from(TARGET_ALL, self._hotkey_tags())

    def remove_hotkey_tags_from_selected(self) -> bool:
        if self.tree_tags.hasFocus():
            return self.remove_selected_tags()     # 画像の行を選んでいれば、その画像だけから
        return self.remove_tags_from(TARGET_SELECTED, self._hotkey_tags())

    def remove_hotkey_tags_from_filtered(self) -> bool:
        return self.remove_tags_from(TARGET_FILTERED, self._hotkey_tags())

    def paste_tags_adding_by_hotkey(self) -> bool:
        """Ctrl+Shift+V。入力欄で打っているときは何もしない（入力欄は Ctrl+Shift+V を使わないので、キーが届く）。"""
        if _is_text_input(QApplication.focusWidget()):
            return False
        return self.paste_tags_adding()


def _is_text_input(widget: Optional[QWidget]) -> bool:
    return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit))


def replace_all_collecting(changed: List[ImageItem], items: Sequence[ImageItem], old: str, new: str,
                           cache: TagKeyCache) -> None:
    """replace_tag の結果（変えた画像）を changed に入れる（self を持たない呼び出しにするため）。"""
    changed.extend(replace_tag(items, old, new, cache=cache))


def _all_work_done(items: Sequence[ImageItem]) -> bool:
    return bool(items) and all(item.is_work_done for item in items)


def _tree_view_state(tree: QTreeView, model: SelectionTagsModel) -> tuple:
    """中央の一覧の見え方: (閉じているタグのキー, 一番上に見えている行の (キー, 画像), 縦の位置, 横の位置)。"""
    collapsed = set()
    for row, usage in enumerate(model.usages()):
        if not tree.isExpanded(model.index(row, 0)):
            collapsed.add(usage.key)
    top = tree.indexAt(QPoint(1, 1))
    anchor = (model.usage_at(top).key, model.item_at(top)) if top.isValid() else None
    return collapsed, anchor, tree.verticalScrollBar().value(), tree.horizontalScrollBar().value()


def _restore_tree_view(tree: QTreeView, model: SelectionTagsModel, state: tuple) -> None:
    """作り直した中央の一覧に、閉じた行と、一番上に見えていた行を戻す（その行がなくなったら、位置の値で戻す）。"""
    collapsed, anchor, scrolled, sideways = state
    for row, usage in enumerate(model.usages()):
        if usage.key in collapsed:
            tree.collapse(model.index(row, 0))
    if scrolled == 0 and sideways == 0:
        return
    index = None
    if anchor is not None:
        key, item = anchor
        row = model.row_of_key(key)
        if row >= 0:
            index = model.index(row, 0)
            if item is not None:
                items = model.usage_at(index).items
                index = model.index(items.index(item), 0, index) if item in items else None
    tree.doItemsLayout()
    if scrolled and index is not None:
        tree.scrollTo(index, QAbstractItemView.PositionAtTop)
    else:
        tree.verticalScrollBar().setValue(scrolled)
    tree.horizontalScrollBar().setValue(sideways)     # scrollTo は横も動かすので、あとで戻す


def _first_selected_position(tree: QTreeView) -> Optional[Tuple[int, int]]:
    """中央の一覧で選んでいる行のうち、一番上のものの (タグの行, 画像の行)。タグの行は画像の行が -1。"""
    positions = [(index.parent().row(), index.row()) if index.parent().isValid() else (index.row(), -1)
                 for index in tree.selectionModel().selectedRows()]
    return min(positions, default=None)


def _select_after_removal(tree: QTreeView, model: SelectionTagsModel, before: Sequence[SelectionTag],
                          anchor: Tuple[int, int]) -> None:
    """削除の前の並び before の anchor の位置から見て、残っている次の行を選ぶ（次がなければ前の行）。

    画像の行を消したときは、同じタグの次の画像の行、なければ次のタグ。
    """
    row, child = anchor
    target = None
    if child >= 0:
        target = _surviving_image_row(model, before[row], before[row].items[child:])
    if target is None:
        # タグの行を消したときは、その位置から後ろ。画像の行なら、次のタグから
        target = _surviving_tag_row(model, before[row if child < 0 else row + 1:])
    if target is None and child >= 0:
        target = _surviving_image_row(model, before[row], reversed(before[row].items[:child]))
    if target is None:
        target = _surviving_tag_row(model, reversed(before[:row + 1]))
    if target is None:
        return
    sideways = tree.horizontalScrollBar().value()
    tree.selectionModel().setCurrentIndex(target, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
    tree.scrollTo(target)
    tree.horizontalScrollBar().setValue(sideways)     # scrollTo は横も動かすので、戻す


def _surviving_tag_row(model: SelectionTagsModel, usages: Iterable[SelectionTag]) -> Optional[QModelIndex]:
    """usages のうち、最初に残っているタグの行。"""
    rows = (model.row_of_key(usage.key) for usage in usages)
    return next((model.index(row, 0) for row in rows if row >= 0), None)


def _surviving_image_row(model: SelectionTagsModel, usage: SelectionTag,
                         items: Iterable[ImageItem]) -> Optional[QModelIndex]:
    """usage のタグが残っていれば、items のうち最初にまだそのタグを持つ画像の行。"""
    row = model.row_of_key(usage.key)
    if row < 0:
        return None
    parent = model.index(row, 0)
    remaining = model.usage_at(parent).items
    return next((model.index(remaining.index(item), 0, parent) for item in items if item in remaining), None)


def _translation_lookup():
    """タグのキー → (訳, 出どころ)。辞書の訳は、ここで 1 回だけ読む。訳の検索器がなければ None（訳の列は空）。"""
    translator = get_translator()
    return partial(translator.lookup, tables=dictionary_translations()) if translator else None


def _category_label(labels: Dict[str, str], category_id: str) -> str:
    """カテゴリ ID の表示名（辞書にない ID は、そのまま出す）。"""
    return labels.get(category_id, category_id)


def _selected_keys(view: QAbstractItemView) -> List[str]:
    """一覧で選んでいるタグの行のキー（子の行は含めない）。一覧を作り直したあとに選び直すため。"""
    return [index.data(TagKeyRole) for index in view.selectionModel().selectedRows()
            if not index.parent().isValid()]


def _select_keys(view: QAbstractItemView, keys: Sequence[str]) -> None:
    """キーが keys のタグの行を選ぶ（なくなったタグは飛ばす）。"""
    if not keys:
        return
    model, wanted = view.model(), set(keys)
    selection = QItemSelection()
    for row in range(model.rowCount()):
        index = model.index(row, 0)
        if index.data(TagKeyRole) in wanted:
            selection.select(index, index)
    view.selectionModel().select(selection, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)


__all__ = ["TagEditorView"]
