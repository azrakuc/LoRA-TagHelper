"""カテゴリ順の一覧の共通処理（タブ3「カテゴリ順」と、設定の「辞書設定」タブで使う）。

どちらも同じ表示にそろえる:
- 項目の文字は「番号. カテゴリ名」（例: ``1. 人数・被写体``）。カテゴリ名は、辞書の label（なければ組み込みの名前）。
- ツールチップにカテゴリID（例: ``subject``）。
- 並べ替えたら番号を振り直す。「その他」（``other``）は動かさず、「その他」と入れ替えもしない。
"""

from typing import Dict, List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem

CATEGORY_ID_ROLE = Qt.UserRole          # 項目のデータ: カテゴリID
CATEGORY_LABEL_ROLE = Qt.UserRole + 1   # 項目のデータ: 番号を付ける前のカテゴリ名
FIXED_CATEGORY_ID = "other"             # いつも末尾で、動かさないカテゴリ


def fill_category_order(list_widget: QListWidget, order: List[str], labels: Dict[str, str]) -> None:
    """order（カテゴリIDの並び）を、labels（ID → カテゴリ名）の名前で一覧に入れる。"""
    list_widget.clear()
    for category_id in order:
        item = QListWidgetItem()
        item.setData(CATEGORY_ID_ROLE, category_id)
        item.setData(CATEGORY_LABEL_ROLE, labels.get(category_id, category_id))
        item.setToolTip(category_id)
        list_widget.addItem(item)
    renumber_category_order(list_widget)


def renumber_category_order(list_widget: QListWidget) -> None:
    for index in range(list_widget.count()):
        item = list_widget.item(index)
        item.setText(f"{index + 1}. {item.data(CATEGORY_LABEL_ROLE)}")


def category_order(list_widget: QListWidget) -> List[str]:
    """一覧のカテゴリIDを、上から（左から）順に返す。"""
    return [list_widget.item(index).data(CATEGORY_ID_ROLE) for index in range(list_widget.count())]


def move_category(list_widget: QListWidget, delta: int) -> bool:
    """選んでいるカテゴリを delta（-1 で前、1 で後ろ）だけ動かす。動かしたら True。"""
    row = list_widget.currentRow()
    target_row = row + delta
    if row < 0 or target_row < 0 or target_row >= list_widget.count():
        return False
    if FIXED_CATEGORY_ID in (list_widget.item(row).data(CATEGORY_ID_ROLE),
                             list_widget.item(target_row).data(CATEGORY_ID_ROLE)):
        return False
    item = list_widget.takeItem(row)
    list_widget.insertItem(target_row, item)
    list_widget.setCurrentRow(target_row)
    renumber_category_order(list_widget)
    return True


__all__ = [
    "CATEGORY_ID_ROLE", "CATEGORY_LABEL_ROLE", "FIXED_CATEGORY_ID",
    "category_order", "fill_category_order", "move_category", "renumber_category_order",
]
