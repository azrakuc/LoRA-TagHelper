"""プロンプトセット抽出の画面: 除外するタグを選び、1 画像 = 1 行の結果を確かめて登録する（v0.15）。"""

from typing import Collection, Iterable, List, Sequence, Set

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QTableWidgetItem, QVBoxLayout,
)

from core.i18n import tr
from core.tag_set import TagSetEntry
from core.tag_set_extract import ImageTags, build_rows, count_tags
from ui.style import LABEL_HINT, LABEL_MUTED, set_label_role
from ui.views.tag_cleansing_common import make_table
from ui.widgets.tag_chip_area import TagChipArea

DIALOG_SIZE = (900, 640)


class TagSetExtractDialog(QDialog):
    def __init__(self, images: Sequence[ImageTags], excluded: Collection[str],
                 existing_tags: Iterable[str] = (), parent=None):
        """excluded: 最初から除外にするタグ。existing_tags: 登録済みの行のタグ（同じ組は登録しない）。"""
        super().__init__(parent)
        self.setWindowTitle(tr("プロンプトセット抽出"))
        self.resize(*DIALOG_SIZE)
        self._images = list(images)
        self._existing_tags = list(existing_tags)
        self._counts = count_tags(self._images)      # 多い順
        self._excluded = {tag for tag, _count in self._counts if tag in excluded}
        self._entries: List[TagSetEntry] = []

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("除外するタグを × で選びます（多く出る順）")))
        hint = QLabel(tr("枠が黄色のタグは、選んだ画像すべてにあります（キャラや服装など）。"))
        set_label_role(hint, LABEL_HINT)
        layout.addWidget(hint)
        self.chips_active = TagChipArea()
        self.chips_active.chip_clicked.connect(self.exclude)
        layout.addWidget(self.chips_active, stretch=2)
        layout.addWidget(QLabel(tr("除外中（↺ で戻す）")))
        self.chips_excluded = TagChipArea()
        self.chips_excluded.chip_clicked.connect(self.restore)
        layout.addWidget(self.chips_excluded, stretch=1)
        layout.addWidget(QLabel(tr("登録する行")))
        self.table = make_table([tr("名前"), tr("タグ")], rows_by_contents=True)
        self.table.setWordWrap(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.table, stretch=3)
        self.lbl_summary = QLabel()
        set_label_role(self.lbl_summary, LABEL_MUTED)
        layout.addWidget(self.lbl_summary)
        buttons = QDialogButtonBox()
        self.btn_register = buttons.addButton(tr("登録"), QDialogButtonBox.AcceptRole)
        cancel = buttons.addButton(tr("キャンセル"), QDialogButtonBox.RejectRole)
        self.btn_register.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self._update()

    # ---------------------------------------------------------------- 結果
    def entries(self) -> List[TagSetEntry]:
        return list(self._entries)

    def excluded_tags(self) -> Set[str]:
        return set(self._excluded)

    def present_tags(self) -> Set[str]:
        """選んだ画像にあるタグ（覚えている除外タグのうち、今回変えられるもの）。"""
        return {tag for tag, _count in self._counts}

    # ---------------------------------------------------------------- 操作
    def exclude(self, tag: str) -> None:
        self._excluded.add(tag)
        self._update()

    def restore(self, tag: str) -> None:
        self._excluded.discard(tag)
        self._update()

    def _update(self) -> None:
        total = len(self._images)
        self.chips_active.set_chips([
            (tag, f"{tag}  {count}/{total}  ×", total > 1 and count == total)
            for tag, count in self._counts if tag not in self._excluded
        ])
        self.chips_excluded.set_chips([
            (tag, f"{tag}  ↺", False) for tag, _count in self._counts if tag in self._excluded
        ])
        result = build_rows(self._images, self._excluded, self._existing_tags)
        self._entries = result.entries
        self.table.setRowCount(len(result.entries))
        for row, entry in enumerate(result.entries):
            self.table.setItem(row, 0, QTableWidgetItem(entry.name))
            self.table.setItem(row, 1, QTableWidgetItem(entry.tags))
        self.lbl_summary.setText(tr(
            "登録: {rows} 行（同じタグでまとめた画像: {merged} 枚、タグが残らない画像: {empty} 枚）",
            rows=len(result.entries), merged=result.merged, empty=result.empty))
        self.btn_register.setEnabled(bool(result.entries))


__all__ = ["TagSetExtractDialog"]
