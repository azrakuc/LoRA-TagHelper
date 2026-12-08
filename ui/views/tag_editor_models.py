"""タグエディタ（タブ4「タグ編集」、v0.15 段階 3）の表示のモデル。

行ごとに部品を作らず、ビューが表示している行の分だけ ``data()`` で中身を渡す。1 万枚でも、
一覧を作るのに待たされない。

- ``ImageListModel``: 画像の一覧（サムネイル）。サムネイルは、表示された行の分だけ別のスレッドで読む。
- ``SelectionTagsModel``: 選んだ画像のタグ（親の行 = タグと訳、子の行 = そのタグを持つ画像）。
- ``TagCountsModel``: 全タグ／共通タグの一覧（件数つき）。
"""

from typing import AbstractSet, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QAbstractItemModel, QAbstractListModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QPixmap

from core.dataset import ImageItem
from core.i18n import tr
from core.tag_index import SelectionTag
from core.tag_translation import SOURCE_MACHINE
from ui.thumbnails import ThumbnailIconCache, ThumbnailLoadToken, get_thumbnail_loader
from ui.widgets.translation_ui import MACHINE_TRANSLATION_COLOR, translation_tooltip

# txt のない画像（編集の対象にしない）の文字の色
DISABLED_TEXT_COLOR = QColor(128, 128, 128)
# 作業完了の印をつけた画像の行の背景色。選んでいる行は選択の色になるので、文字の「✔」でも分かるようにする
WORK_DONE_COLOR = QColor("#166534")
WORK_DONE_MARK = "✔ "
# 中央の一覧（選んだ画像のタグ）の、画像の行の色。タグの行と見分けられるように、背景を navy にして文字を明るくする。
# 選んでいる行は、モデルの背景より選択の色が優先される
IMAGE_ROW_BACKGROUND = QColor("#000080")
IMAGE_ROW_TEXT = QColor("#e4e4e7")
# 足して、まだ txt に保存していないタグの文字の色（ライム。緑の背景や琥珀色の訳と見分けられる色相。Dev #12）
UNSAVED_TAG_TEXT = QColor("#a3e635")

# 描画で求められたサムネイルを、少し待ってからまとめて 1 回で頼む。0 だと、スクロール 1 回の描き直しが
# 2 回に分かれ（1 行と残り）、読み込みも 2 回になる。読み込みが終わるたびに GUI スレッドでごみの回収が走る
# （ui/workers.py）ので、回数が少ないほど引っかかりが減る（1 万枚で、スクロール 1 回 0.4 秒 → 0.2 秒台）
THUMBNAIL_REQUEST_DELAY_MS = 30

ItemRole = Qt.UserRole        # 行の ImageItem
TagKeyRole = Qt.UserRole + 1  # 行のタグのキー（タグの一覧）

Index = "QModelIndex | QPersistentModelIndex"


def is_editable(item: ImageItem) -> bool:
    """タグエディタで編集できる画像か（txt のない画像は、タグコピペと同じく対象にしない）。"""
    return item.has_txt


class ImageListModel(QAbstractListModel):
    """データセットの画像の一覧。サムネイルは、表示された行の分だけ ThumbnailLoader に頼む。"""

    def __init__(self, icon_cache: ThumbnailIconCache, parent=None):
        super().__init__(parent)
        self._icon_cache = icon_cache
        self._items: List[ImageItem] = []
        self._rows_of_path: Dict[str, List[int]] = {}
        self._requested: set = set()            # 読み込みを頼んだ（まだ届いていない）画像のパス
        self._pending: List[str] = []           # 次にまとめて頼む画像のパス
        self._batches: Dict[ThumbnailLoadToken, List[str]] = {}
        self._request_timer = QTimer(self)
        self._request_timer.setSingleShot(True)
        self._request_timer.setInterval(THUMBNAIL_REQUEST_DELAY_MS)
        self._request_timer.timeout.connect(self._start_loading)

    # ---------------------------------------------------------------- 中身
    def set_items(self, items: Sequence[ImageItem]) -> None:
        self.cancel_loading()
        self.beginResetModel()
        self._items = list(items)
        self._rows_of_path = {}
        for row, item in enumerate(self._items):
            self._rows_of_path.setdefault(str(item.image_path), []).append(row)
        self.endResetModel()

    def items(self) -> List[ImageItem]:
        return list(self._items)

    def item_at(self, row: int) -> Optional[ImageItem]:
        return self._items[row] if 0 <= row < len(self._items) else None

    def row_of(self, item: ImageItem) -> int:
        """画像の行（なければ -1）。"""
        for row in self._rows_of_path.get(str(item.image_path), []):
            if self._items[row] is item:
                return row
        return -1

    def refresh_rows(self) -> None:
        """タグや txt の有無が変わったので、表示（文字・色）を描き直す。"""
        if self._items:
            self.dataChanged.emit(self.index(0), self.index(len(self._items) - 1))

    # ---------------------------------------------------------------- Qt のモデル
    def rowCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    # flags() は上書きしない（Python で返すと、選択のたびに行の数だけ呼ばれ、1 万行では遅い）。
    # txt のない画像も行としては選べるが、灰色で出し、タグエディタは編集の対象から外す（Q1）

    def data(self, index: Index, role: int = Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        item = self._items[index.row()]
        if role == Qt.DisplayRole:
            text = item.filename if is_editable(item) else tr("{name} (txtなし)", name=item.filename)
            return WORK_DONE_MARK + text if item.is_work_done else text
        if role == Qt.BackgroundRole and item.is_work_done:
            return QBrush(WORK_DONE_COLOR)
        if role == Qt.ToolTipRole:
            if not is_editable(item):
                return tr("{name}\ntxt がないので、編集の対象にしません\nダブルクリックで大きく表示", name=item.filename)
            return tr("{name}\nタグ {count} 個\nダブルクリックで大きく表示", name=item.filename,
                      count=len(item.current_tags))
        if role == Qt.DecorationRole:
            return self._icon(str(item.image_path))
        if role == Qt.ForegroundRole and not is_editable(item):
            return QBrush(DISABLED_TEXT_COLOR)
        if role == ItemRole:
            return item
        return None

    # ---------------------------------------------------------------- サムネイル
    def _icon(self, path: str) -> QIcon:
        cached = self._icon_cache.cached_icon(path)
        if cached is not None:
            return cached
        if path not in self._requested:
            self._requested.add(path)
            self._pending.append(path)
            self._request_timer.start()   # 描画で求められた行の分を、まとめて 1 回で頼む
        return QIcon()

    def _start_loading(self) -> None:
        paths, self._pending = self._pending, []
        if not paths:
            return
        token = get_thumbnail_loader().start(paths, self._icon_cache.box, 1, self._on_image_ready)
        self._batches[token] = paths

    def _on_image_ready(self, token, index: int, image: QImage) -> None:
        paths = self._batches.get(token)
        if paths is None:
            return     # やめた読み込み（一覧を作り直した）の画像
        path = paths[index]
        if index == len(paths) - 1:
            del self._batches[token]
        self._requested.discard(path)
        icon = QIcon(QPixmap.fromImage(image)) if not image.isNull() else QIcon()
        self._icon_cache.put(path, icon)
        for row in self._rows_of_path.get(path, []):
            model_index = self.index(row)
            self.dataChanged.emit(model_index, model_index, [Qt.DecorationRole])

    def cancel_loading(self) -> None:
        """読み込み中・読み込み待ちのサムネイルをやめる（一覧を作り直すとき、部品が消えるとき）。"""
        self._request_timer.stop()
        for token in self._batches:
            token.cancel()
        self._batches.clear()
        self._pending.clear()
        self._requested.clear()

    def loading_count(self) -> int:
        """読み込みを頼んで、まだ届いていないサムネイルの数。"""
        return len(self._requested)


class SelectionTagsModel(QAbstractItemModel):
    """選んだ画像のタグ。親の行 = タグ（表記・訳・件数・カテゴリ）、子の行 = そのタグを持つ画像。

    子の行の internalId は「親の行の番号 + 1」、親の行は 0。1 枚だけ選んだときは件数を出さない。
    """

    COLUMN_TAG, COLUMN_TRANSLATION, COLUMN_COUNT, COLUMN_CATEGORY = range(4)
    COLUMN_TOTAL = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self._usages: List[SelectionTag] = []
        self._selected_count = 0
        self._category_label: Callable[[str], str] = str
        self._added_keys: AbstractSet[str] = frozenset()    # どれかの画像で足して、保存していないタグのキー
        self._added_of: Optional[Callable[[ImageItem], AbstractSet[str]]] = None   # 画像 → その画像の分
        self._translate: Optional[Callable[[str], Tuple[str, str]]] = None   # タグのキー → (訳, 出どころ)

    def set_summary(self, usages: Sequence[SelectionTag], selected_count: int,
                    category_label: Optional[Callable[[str], str]] = None,
                    translate: Optional[Callable[[str], Tuple[str, str]]] = None,
                    added_keys: AbstractSet[str] = frozenset(),
                    added_of: Optional[Callable[[ImageItem], AbstractSet[str]]] = None) -> None:
        self.beginResetModel()
        self._added_keys = added_keys
        self._added_of = added_of
        self._translate = translate         # 訳は、表示する行の分だけ引く
        self._usages = list(usages)
        self._selected_count = selected_count
        if category_label is not None:
            self._category_label = category_label
        self.endResetModel()

    def set_translate(self, translate: Optional[Callable[[str], Tuple[str, str]]]) -> None:
        """訳の引き方を入れ替えて、訳の列だけを描き直す（行の開閉と選択は変えない）。"""
        self._translate = translate
        if self._usages:
            self.dataChanged.emit(self.index(0, self.COLUMN_TRANSLATION),
                                  self.index(len(self._usages) - 1, self.COLUMN_TRANSLATION))

    def usages(self) -> List[SelectionTag]:
        return list(self._usages)

    def usage_at(self, index: Index) -> Optional[SelectionTag]:
        """index の行のタグ（子の行なら親のタグ）。"""
        if not index.isValid():
            return None
        parent_row = index.internalId() - 1 if index.internalId() else index.row()
        return self._usages[parent_row] if 0 <= parent_row < len(self._usages) else None

    def item_at(self, index: Index) -> Optional[ImageItem]:
        """子の行の画像（親の行なら None）。"""
        if not index.isValid() or not index.internalId():
            return None
        usage = self.usage_at(index)
        return usage.items[index.row()] if usage and 0 <= index.row() < len(usage.items) else None

    def row_of_key(self, key: str) -> int:
        return next((row for row, usage in enumerate(self._usages) if usage.key == key), -1)

    # ---------------------------------------------------------------- Qt のモデル
    def index(self, row: int, column: int, parent: Index = QModelIndex()) -> QModelIndex:
        if column < 0 or column >= self.COLUMN_TOTAL or row < 0:
            return QModelIndex()
        if not parent.isValid():
            return self.createIndex(row, column, 0) if row < len(self._usages) else QModelIndex()
        if parent.internalId():
            return QModelIndex()      # 子の行の下には何もない
        usage = self._usages[parent.row()]
        return self.createIndex(row, column, parent.row() + 1) if row < usage.count else QModelIndex()

    def parent(self, index: Index) -> QModelIndex:  # type: ignore[override]
        if not index.isValid() or not index.internalId():
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, 0)

    def rowCount(self, parent: Index = QModelIndex()) -> int:
        if not parent.isValid():
            return len(self._usages)
        if parent.internalId() or parent.column() != 0:
            return 0
        return self._usages[parent.row()].count   # 持っている画像は、行を開いたときに初めて求める

    def columnCount(self, parent: Index = QModelIndex()) -> int:
        return self.COLUMN_TOTAL

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if orientation != Qt.Horizontal or role != Qt.DisplayRole:
            return None
        titles = (tr("タグ"), tr("訳"), tr("件数"), tr("カテゴリ"))
        return titles[section] if 0 <= section < self.COLUMN_TOTAL else None

    def data(self, index: Index, role: int = Qt.DisplayRole):
        usage = self.usage_at(index)
        if usage is None:
            return None
        if index.internalId():                     # 子の行: 画像
            item = self.item_at(index)
            if item is None:
                return None
            if role == Qt.DisplayRole and index.column() == self.COLUMN_TAG:
                return item.filename
            if role == Qt.BackgroundRole:
                return QBrush(IMAGE_ROW_BACKGROUND)
            added = (role in (Qt.ForegroundRole, Qt.ToolTipRole) and self._added_of is not None
                     and usage.key in self._added_of(item))
            if role == Qt.ForegroundRole:
                return QBrush(UNSAVED_TAG_TEXT if added else IMAGE_ROW_TEXT)
            if role == Qt.ToolTipRole and added:
                return tr("保存前に追加したタグ")
            if role == ItemRole:
                return item
            if role == TagKeyRole:
                return usage.key
            return None
        if index.column() == self.COLUMN_TRANSLATION and role != TagKeyRole:
            return self._translation_data(usage.key, role)
        if role == Qt.DisplayRole:
            if index.column() == self.COLUMN_TAG:
                return usage.label
            if index.column() == self.COLUMN_COUNT:
                return f"{usage.count}/{self._selected_count}" if self._selected_count > 1 else ""
            if index.column() == self.COLUMN_CATEGORY:
                return self._category_label(usage.category) if usage.category else ""
        if role == Qt.ToolTipRole and index.column() == self.COLUMN_TAG:
            text = tr("{count} / {total} 枚にあるタグ", count=usage.count, total=self._selected_count)
            return text + "\n" + tr("保存前に追加したタグ") if usage.key in self._added_keys else text
        if role == Qt.ForegroundRole and index.column() == self.COLUMN_TAG and usage.key in self._added_keys:
            return QBrush(UNSAVED_TAG_TEXT)
        if role == Qt.TextAlignmentRole and index.column() == self.COLUMN_COUNT:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == TagKeyRole:
            return usage.key
        return None

    def _translation_data(self, key: str, role: int):
        """訳の列の中身。自動翻訳の訳（まだ確かめていない訳）は、タブ2と同じく琥珀色の斜体にする。"""
        if role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.ForegroundRole, Qt.FontRole):
            return None
        text, source = self._translate(key) if self._translate else ("", "")
        if role == Qt.DisplayRole:
            return text
        if role == Qt.ToolTipRole:
            return translation_tooltip(text, source)
        if source != SOURCE_MACHINE:
            return None
        if role == Qt.ForegroundRole:
            return QBrush(QColor(MACHINE_TRANSLATION_COLOR))
        font = QFont()
        font.setItalic(True)
        return font


# 右の一覧（全タグ／共通タグ）の並べ方（コンボボックスの順）
COUNT_ORDER_DESC, COUNT_ORDER_ASC, COUNT_ORDER_NAME = "count_desc", "count_asc", "name"
COUNT_ORDER_NAME_DESC, COUNT_ORDER_CATEGORY = "name_desc", "category"
COUNT_ORDERS = (COUNT_ORDER_DESC, COUNT_ORDER_ASC, COUNT_ORDER_NAME, COUNT_ORDER_NAME_DESC, COUNT_ORDER_CATEGORY)

# 50音順に並べるとき、カタカナはひらがなとして比べる（ァ〜ヶ → ぁ〜ゖ）
_KATAKANA_TO_HIRAGANA = {code: code - 0x60 for code in range(0x30A1, 0x30F7)}


def _name_key(entry: tuple) -> tuple:
    return entry[1].casefold().translate(_KATAKANA_TO_HIRAGANA), entry[0]


def arrange_entries(entries: Sequence[tuple], text: str = "", order: str = COUNT_ORDER_DESC,
                    category_rank: Optional[Callable[[tuple], int]] = None) -> List[tuple]:
    """右の一覧の行（キー, 表記, 件数）を、文字で絞り込んで並べる。

    絞り込みは、表記かキーに text を含む行（大文字・小文字を区別しない）。並べ方は件数の多い順・少ない順・
    50音順の昇順・降順（英字はアルファベット順。大文字・小文字、ひらがな・カタカナを区別しない）・カテゴリ順。
    カテゴリ順は category_rank（行 → カテゴリの順番）の小さい順で、同じカテゴリの中は件数の多い順。
    比べる値が同じ行は、渡された順のまま（安定な並べ替え）。
    """
    needle = text.strip().casefold()
    if needle:
        entries = [entry for entry in entries
                   if needle in entry[1].casefold() or needle in entry[0].casefold()]
    if order == COUNT_ORDER_ASC:
        return sorted(entries, key=lambda entry: entry[2])
    if order in (COUNT_ORDER_NAME, COUNT_ORDER_NAME_DESC):
        return sorted(entries, key=_name_key, reverse=order == COUNT_ORDER_NAME_DESC)
    if order == COUNT_ORDER_CATEGORY and category_rank is not None:
        return sorted(entries, key=lambda entry: (category_rank(entry), -entry[2]))
    return sorted(entries, key=lambda entry: -entry[2])


class TagCountsModel(QAbstractListModel):
    """全タグ／共通タグの一覧（「タグ（件数）」の 1 列）。行の並びは渡された順（``arrange_entries`` で並べて渡す）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: List[tuple] = []     # (キー, 表示する表記, 件数)
        self._categories: Dict[str, str] = {}   # キー → 行に添えるカテゴリ名（カテゴリ順のときだけ）

    def set_entries(self, entries: Sequence[tuple], categories: Optional[Dict[str, str]] = None) -> None:
        self.beginResetModel()
        self._entries = list(entries)
        self._categories = dict(categories or {})
        self.endResetModel()

    def entry_at(self, row: int) -> Optional[tuple]:
        return self._entries[row] if 0 <= row < len(self._entries) else None

    def rowCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def data(self, index: Index, role: int = Qt.DisplayRole):
        entry = self.entry_at(index.row()) if index.isValid() else None
        if entry is None:
            return None
        key, label, count = entry
        if role == Qt.DisplayRole:
            text = tr("{tag}（{count}）", tag=label, count=count)
            category = self._categories.get(key)
            return f"{text}　[{category}]" if category else text
        if role == TagKeyRole:
            return key
        return None


__all__ = [
    "COUNT_ORDERS",
    "COUNT_ORDER_ASC",
    "COUNT_ORDER_CATEGORY",
    "COUNT_ORDER_DESC",
    "COUNT_ORDER_NAME",
    "COUNT_ORDER_NAME_DESC",
    "DISABLED_TEXT_COLOR",
    "ImageListModel",
    "ItemRole",
    "SelectionTagsModel",
    "TagCountsModel",
    "TagKeyRole",
    "UNSAVED_TAG_TEXT",
    "arrange_entries",
    "is_editable",
]
