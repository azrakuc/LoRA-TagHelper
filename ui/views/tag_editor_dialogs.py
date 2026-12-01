"""タグエディタ（タブ4「タグ編集」、v0.15 段階 5）の小さなダイアログ。

- ``ReplaceTagDialog``: 全画像でタグを置き換える（置き換える前・後のタグを入れる）。
- ``ask_set_to_all_mode``: 1 枚の画像のタグを、ほかの画像に設定する範囲を聞く（BDTM の「全画像に設定」）。
"""

from typing import Callable, Optional, Tuple

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QMessageBox, QVBoxLayout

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


# 「全画像に設定」の範囲
SET_EMPTY_ONLY = "empty"   # タグが空の画像だけ
SET_REPLACE_ALL = "all"    # 全画像（今のタグを置き換える）


def ask_set_to_all_mode(parent, name: str, tag_count: int, empty_count: int, total: int) -> Optional[str]:
    """name の画像のタグ（tag_count 個）を設定する範囲を聞く。SET_EMPTY_ONLY・SET_REPLACE_ALL か、やめたら None。"""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(tr("タグを全画像に設定"))
    box.setText(tr("「{name}」のタグ（{tags} 個）を、ほかの画像に設定します。", name=name, tags=tag_count))
    box.setInformativeText(tr(
        "タグが空の画像だけ: {empty} 枚\n全画像を置き換え: {total} 枚（今のタグは消えます）\n\nどちらも、1 回の Undo で元に戻せます。",
        empty=empty_count, total=total))
    empty_button = box.addButton(tr("タグが空の画像だけ"), QMessageBox.AcceptRole)
    all_button = box.addButton(tr("全画像を置き換え"), QMessageBox.DestructiveRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(QMessageBox.Cancel)
    empty_button.setEnabled(empty_count > 0)
    try:
        box.exec()
        clicked = box.clickedButton()
        if clicked is empty_button:
            return SET_EMPTY_ONLY
        if clicked is all_button:
            return SET_REPLACE_ALL
        return None
    finally:
        box.deleteLater()


__all__ = ["ReplaceTagDialog", "SET_EMPTY_ONLY", "SET_REPLACE_ALL", "ask_set_to_all_mode"]
