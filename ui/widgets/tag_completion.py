"""Shared comma-separated tag completion for QLineEdit / QTextEdit based widgets."""

from typing import Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QCompleter

from ui.style import mark_tag_list

# 文字の大きさは、ここでは決めない（設定の「全般」のタグの一覧の大きさに従う。#8。mark_tag_list）
COMPLETION_POPUP_STYLE = """
            QListView { background-color: #18181b; border: 1px solid #3f3f46;
                border-radius: 6px; padding: 4px; color: #f4f4f5; outline: none; }
            QListView::item { padding: 5px 8px; border-radius: 4px; }
            QListView::item:hover { background-color: #27272a; color: #ffffff; }
            QListView::item:selected { background-color: #2563eb; color: #ffffff; }
        """


def comma_token_bounds(text: str, cursor: int) -> Tuple[int, int, str]:
    """Return ``(start, end, query)`` of the comma-separated token under the cursor.

    ``start``/``end`` exclude surrounding whitespace; ``query`` is the stripped text
    between the token start and the cursor.
    """
    start = text.rfind(",", 0, cursor) + 1
    next_comma = text.find(",", cursor)
    end = len(text) if next_comma < 0 else next_comma
    while start < cursor and text[start].isspace():
        start += 1
    while end > cursor and text[end - 1].isspace():
        end -= 1
    return start, end, text[start:cursor].strip()


def completion_suffix(text_after_token: str) -> str:
    """Separator to insert after a completed tag (none if a comma already follows)."""
    return "" if text_after_token.lstrip().startswith(",") else ", "


class TagCompletionMixin:
    """Completion popup logic shared by the tag autocomplete widgets.

    The widget class must inherit the Qt widget first, call
    :meth:`_init_tag_completion` from ``__init__`` and implement ``_complete_tag``.
    """

    def _init_tag_completion(self) -> None:
        self.suggester = None
        self._token_start = 0
        self._token_end = 0
        self._model = QStandardItemModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCompletionRole(Qt.UserRole)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchStartsWith)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setWidget(self)
        self._completer.activated[str].connect(self._complete_tag)
        self._completer.popup().setStyleSheet(COMPLETION_POPUP_STYLE)
        mark_tag_list(self._completer.popup())     # 候補の文字の大きさも、設定の「全般」に合わせる（#8）

    def set_suggester(self, suggester) -> None:
        self.suggester = suggester

    def _show_suggestions(self, text: str, cursor: int) -> None:
        """Fill the popup with suggestions for the token at ``cursor`` in ``text``."""
        if not self.suggester:
            return
        start, end, query = comma_token_bounds(text, cursor)
        self._token_start, self._token_end = start, end
        suggestions = self.suggester.suggest(query)
        self._model.clear()
        for suggestion in suggestions:
            label = (
                f"{suggestion.tag}  — {suggestion.translation}"
                if suggestion.translation else suggestion.tag
            )
            item = QStandardItem(label)
            item.setData(suggestion.tag, Qt.UserRole)
            self._model.appendRow(item)
        if suggestions:
            self._completer.setCompletionPrefix(query)
            self._completer.complete()
        else:
            self._completer.popup().hide()

    def _handle_completion_key(self, event) -> bool:
        """Handle Esc / Enter / Tab while the popup is open. Returns True if consumed."""
        popup = self._completer.popup()
        if not popup.isVisible():
            return False
        if event.key() == Qt.Key_Escape:
            popup.hide()
            event.accept()
            return True
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
            index = popup.currentIndex()
            if not index.isValid() and self._model.rowCount():
                index = self._model.index(0, 0)
            if index.isValid():
                self._complete_tag(index.data(Qt.UserRole))
            popup.hide()
            event.accept()
            return True
        return False


__all__ = [
    "COMPLETION_POPUP_STYLE",
    "TagCompletionMixin",
    "comma_token_bounds",
    "completion_suffix",
]
