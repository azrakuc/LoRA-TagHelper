"""タグエディタ（タブ4「タグ編集」、v0.15 段階 5）の小さなダイアログ。

- ``ReplaceTagDialog``: 全画像でタグを置き換える（置き換える前・後のタグを入れる）。
"""

from typing import Callable, Optional, Tuple

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from core.i18n import tr
from core.tag_parser import parse_tags
from ui.style import LABEL_MUTED, set_label_role
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit


class ReplaceTagDialog(QDialog):
    """全画像で、タグ 1 つを別のタグ 1 つに置き換える。置き換える前のタグがある画像の数を出す。

    count_images: タグ → そのタグがある画像の数（表記ゆれも同じタグとして数える）。部品のメソッドを
    渡さない（#23）。
    """

    def __init__(self, count_images: Callable[[str], int], old_tag: str = "", suggester=None, parent=None):
        super().__init__(parent)
        self._count_images = count_images
        self.setWindowTitle(tr("全画像でタグを置き換え"))
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.edit_old = TagAutocompleteLineEdit()
        self.edit_new = TagAutocompleteLineEdit()
        if suggester is not None:
            self.edit_old.set_suggester(suggester)
            self.edit_new.set_suggester(suggester)
        form.addRow(tr("置き換える前のタグ:"), self.edit_old)
        form.addRow(tr("置き換えた後のタグ:"), self.edit_new)
        layout.addLayout(form)
        self.lbl_count = QLabel()
        set_label_role(self.lbl_count, LABEL_MUTED)
        layout.addWidget(self.lbl_count)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("置き換える"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.edit_old.textChanged.connect(self._update)
        self.edit_new.textChanged.connect(self._update)
        self.edit_old.setText(old_tag)
        self._update()
        (self.edit_new if old_tag else self.edit_old).setFocus()

    def tags(self) -> Optional[Tuple[str, str]]:
        """（置き換える前, 後）のタグ。どちらかが 1 つのタグでなければ None。"""
        old, new = parse_tags(self.edit_old.text()), parse_tags(self.edit_new.text())
        if len(old) != 1 or len(new) != 1:
            return None
        return old[0], new[0]

    def _update(self, *_args) -> None:
        tags = self.tags()
        old = parse_tags(self.edit_old.text())
        count = self._count_images(old[0]) if len(old) == 1 else 0
        if len(old) > 1 or len(parse_tags(self.edit_new.text())) > 1:
            self.lbl_count.setText(tr("タグは 1 つずつ入れてください（カンマは使えません）"))
        elif len(old) == 1:
            self.lbl_count.setText(tr("置き換える前のタグがある画像: {count} 枚", count=count))
        else:
            self.lbl_count.setText("")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(tags is not None and count > 0 and tags[0] != tags[1])


__all__ = ["ReplaceTagDialog"]
