"""タグクレンジング（タブ6）のサブタブで共有する部品（Issue #4 で tag_cleansing_view から分離）。"""

from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget

from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.tag_dictionary import build_category_labels
from core.tag_sorter import TagSorter
from ui.style import mark_tag_list
from ui.views.image_detail_view import ImageDetailDialog


def category_classifier(config_mgr):
    """タグ → カテゴリID（タブ3・4の整列と同じ判定。カテゴリ順にないものは other）。"""
    if config_mgr:
        return config_mgr.get_sort_category_classifier()
    classify_group = TagSorter.build_group_classifier()

    def classify(tag):
        group = classify_group(tag)
        return group if group in DEFAULT_GROUP_ORDER else "other"
    return classify


def category_labels(config_mgr):
    """カテゴリID → 表示名。タブ3・4と同じ表示名（Task013）。label のない辞書カテゴリは ID のまま。"""
    return config_mgr.get_category_labels() if config_mgr else build_category_labels(None)


def make_table(headers, rows_by_contents=False):
    """行単位で選ぶ、編集できない表（タグの一覧。文字の大きさは設定の「全般」で変える）。

    rows_by_contents: 行の高さを中身（複数行のセルなど）から決める表。文字の大きさが変わったら、測り直す。
    """
    table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
    mark_tag_list(table, rows_by_contents=rows_by_contents)
    table.setSelectionBehavior(QAbstractItemView.SelectRows); table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers); table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return table


def open_image_detail(parent, dataset, undo_stack, item) -> bool:
    """画像の詳細画面を開く。開いている間の変更をまとめて1回の Undo にし、変わったら True を返す。"""
    dialog = ImageDetailDialog(item, all_items=dataset.items, parent=parent)
    with undo_stack.record(dataset) as record:
        dialog.exec()
    return record.changed


__all__ = ["category_classifier", "category_labels", "make_table", "open_image_detail"]
