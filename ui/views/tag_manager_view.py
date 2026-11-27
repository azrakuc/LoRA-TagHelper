"""タブ4「タグマネージャー」（v0.15 段階 3）: 「タグコピペ」と「タグ編集」を切り替える入れ物。

- 「タグコピペ」は、今までのタブ4（``TagSetEqualizerView``）を中身を変えずに入れる。
- データセットの変更（``ui.dataset_events``）は、この入れ物が受け取り、表示中の画面にはすぐ届ける。
  隠れている画面の分は溜めておき、切り替えたときにまとめて 1 回だけ届ける（タブと同じ考え方）。
- 切り替えるとき、選んだ画像を引き継ぐ（タグ編集の選択 ⇄ タグコピペの「適用先」）。
- 最後に開いていた画面を設定に覚え、次に開くときもその画面にする（初めては「タグコピペ」）。
"""

from typing import Dict, List, Optional, Sequence

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from core.config_manager import TAG_MANAGER_PAGES, ConfigManager
from core.dataset import DatasetModel, ImageItem
from core.i18n import tr
from core.undo_stack import UndoStack
from ui.views.tag_editor_view import TagEditorView
from ui.views.tag_set_equalizer_view import TagSetEqualizerView

PAGE_COPY, PAGE_EDIT = TAG_MANAGER_PAGES


class TagManagerView(QWidget):
    def __init__(self, dataset: DatasetModel, undo_stack: UndoStack, config_mgr: Optional[ConfigManager] = None,
                 parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.config_mgr = config_mgr
        self.copy_view = TagSetEqualizerView(dataset, undo_stack, config_mgr)
        # サムネイルのキャッシュは、タグコピペと同じものを使う（同じ画像を 2 回読まない）
        self.editor_view = TagEditorView(dataset, undo_stack, config_mgr,
                                         icon_cache=self.copy_view._thumbnail_cache)
        self._pending: Dict[str, object] = {}     # 画面 → 隠れている間に溜まった変更

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        switch = QHBoxLayout()
        self.btn_copy_page = QPushButton(tr("🔁 タグコピペ"))
        self.btn_edit_page = QPushButton(tr("✏️ タグ編集"))
        self._page_buttons = QButtonGroup(self)
        for page_id, button in enumerate((self.btn_copy_page, self.btn_edit_page)):
            button.setCheckable(True)
            self._page_buttons.addButton(button, page_id)
            switch.addWidget(button)
        switch.addStretch()
        layout.addLayout(switch)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.copy_view)
        self.stack.addWidget(self.editor_view)
        layout.addWidget(self.stack, stretch=1)

        first = config_mgr.tag_manager_page if config_mgr else PAGE_COPY
        self._set_page_index(TAG_MANAGER_PAGES.index(first))
        self._page_buttons.idClicked.connect(self._on_page_clicked)

    # ================================================================ 画面の切り替え
    @property
    def current_page(self) -> str:
        return TAG_MANAGER_PAGES[self.stack.currentIndex()]

    def show_page(self, page: str) -> None:
        """page（PAGE_COPY / PAGE_EDIT）に切り替える。選んだ画像を引き継ぎ、設定に覚える。"""
        index = TAG_MANAGER_PAGES.index(page)
        if index == self.stack.currentIndex():
            return
        carried = self._selected_items(self.current_page)
        self._set_page_index(index)
        self._deliver_pending(page)
        self._select_items(page, carried)
        if self.config_mgr is not None:
            self.config_mgr.tag_manager_page = page
            self.config_mgr.save()

    def _on_page_clicked(self, page_id: int) -> None:
        self.show_page(TAG_MANAGER_PAGES[page_id])

    def _set_page_index(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self._page_buttons.button(index).setChecked(True)

    def _view(self, page: str):
        return self.copy_view if page == PAGE_COPY else self.editor_view

    # ================================================================ 選択の引き継ぎ（Q3）
    def _selected_items(self, page: str) -> List[ImageItem]:
        if page == PAGE_EDIT:
            return self.editor_view.selected_items()
        table = self.copy_view.table_targets
        rows = sorted(index.row() for index in table.selectionModel().selectedRows())
        by_path = {str(item.image_path): item for item in self.dataset.items}
        items = (by_path.get(_row_path(table, row)) for row in rows)
        return [item for item in items if item is not None]

    def _select_items(self, page: str, items: Sequence[ImageItem]) -> None:
        if page == PAGE_EDIT:
            self.editor_view.select_items(items)
            return
        table = self.copy_view.table_targets
        wanted = {str(item.image_path) for item in items}
        selection = QItemSelection()
        for row in range(table.rowCount()):
            if _row_path(table, row) in wanted:
                selection.select(table.model().index(row, 0), table.model().index(row, table.columnCount() - 1))
        table.selectionModel().select(selection, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    # ================================================================ データセットの変更
    def apply_dataset_change(self, change) -> None:
        """表示中の画面にはすぐ届け、隠れている画面の分は溜める（ui.dataset_events から呼ばれる）。"""
        self._view(self.current_page).apply_dataset_change(change)
        hidden = PAGE_EDIT if self.current_page == PAGE_COPY else PAGE_COPY
        pending = self._pending.get(hidden)
        self._pending[hidden] = change if pending is None else pending.merged(change)

    def _deliver_pending(self, page: str) -> None:
        change = self._pending.pop(page, None)
        if change is not None:
            self._view(page).apply_dataset_change(change)


def _row_path(table, row: int) -> Optional[str]:
    """タグコピペの表の行の画像のパス（ファイル名の列に入っている）。"""
    cell = table.item(row, 1)
    return cell.data(Qt.UserRole) if cell is not None else None


__all__ = ["PAGE_COPY", "PAGE_EDIT", "TagManagerView"]
