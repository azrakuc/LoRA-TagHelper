"""QLineEdit with comma-token tag completion."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QCompleter, QLineEdit

from core.tag_suggester import TagSuggester


class TagAutocompleteLineEdit(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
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
        self._completer.activated[ str ].connect(self._complete_tag)
        popup = self._completer.popup()
        popup.setStyleSheet("""
            QListView { background-color: #18181b; border: 1px solid #3f3f46;
                border-radius: 6px; padding: 4px; color: #f4f4f5; font-size: 12px; outline: none; }
            QListView::item { padding: 5px 8px; border-radius: 4px; }
            QListView::item:hover { background-color: #27272a; color: #ffffff; }
            QListView::item:selected { background-color: #2563eb; color: #ffffff; }
        """)
        self.textEdited.connect(self._update_suggestions)

    def set_suggester(self, suggester: TagSuggester):
        self.suggester = suggester

    def _token_bounds(self):
        text = self.text()
        cursor = self.cursorPosition()
        start = text.rfind(",", 0, cursor) + 1
        next_comma = text.find(",", cursor)
        end = len(text) if next_comma < 0 else next_comma
        while start < cursor and text[start].isspace():
            start += 1
        while end > cursor and text[end - 1].isspace():
            end -= 1
        return start, end, text[start:cursor].strip()

    def _update_suggestions(self, _text):
        if not self.suggester:
            return
        start, end, query = self._token_bounds()
        self._token_start, self._token_end = start, end
        suggestions = self.suggester.suggest(query)
        self._model.clear()
        for suggestion in suggestions:
            label = f"{suggestion.tag}  — {suggestion.translation}" if suggestion.translation else suggestion.tag
            item = QStandardItem(label)
            item.setData(suggestion.tag, Qt.UserRole)
            self._model.appendRow(item)
        if suggestions:
            self._completer.setCompletionPrefix(query)
            self._completer.complete()
        else:
            self._completer.popup().hide()

    def _complete_tag(self, tag):
        text = self.text()
        before, after = text[:self._token_start], text[self._token_end:]
        suffix = "" if after.lstrip().startswith(",") else ", "
        replacement = str(tag) + suffix
        self.setText(before + replacement + after)
        self.setCursorPosition(len(before + replacement))

    def keyPressEvent(self, event):
        popup = self._completer.popup()
        if popup.isVisible():
            if event.key() == Qt.Key_Escape:
                popup.hide()
                event.accept()
                return
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
                index = popup.currentIndex()
                if not index.isValid() and self._model.rowCount():
                    index = self._model.index(0, 0)
                if index.isValid():
                    self._complete_tag(index.data(Qt.UserRole))
                popup.hide()
                event.accept()
                return
        super().keyPressEvent(event)


__all__ = ["TagAutocompleteLineEdit"]
