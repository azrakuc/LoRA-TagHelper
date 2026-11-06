"""QTextEdit with comma-token tag completion."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel, QTextCursor
from PySide6.QtWidgets import QCompleter, QTextEdit

from core.tag_suggester import TagSuggester


class TagAutocompleteTextEdit(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.suggester = None
        self._token_start = 0
        self._token_end = 0
        self._setting_text = False
        self._completing = False
        self._model = QStandardItemModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCompletionRole(Qt.UserRole)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchStartsWith)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setWidget(self)
        self._completer.activated[str].connect(self._complete_tag)
        self._completer.popup().setStyleSheet("""
            QListView { background-color: #18181b; border: 1px solid #3f3f46;
                border-radius: 6px; padding: 4px; color: #f4f4f5; font-size: 12px; outline: none; }
            QListView::item { padding: 5px 8px; border-radius: 4px; }
            QListView::item:hover { background-color: #27272a; color: #ffffff; }
            QListView::item:selected { background-color: #2563eb; color: #ffffff; }
        """)
        self.textChanged.connect(self._on_text_changed)

    def set_suggester(self, suggester: TagSuggester):
        self.suggester = suggester

    def setPlainText(self, text):
        self._setting_text = True
        try:
            super().setPlainText(text)
        finally:
            self._setting_text = False
        self._completer.popup().hide()

    def _on_text_changed(self):
        if not self._setting_text and not self._completing and self.hasFocus():
            self._update_suggestions()

    def _update_suggestions(self):
        if not self.suggester:
            return
        text = self.toPlainText()
        cursor_position = self.textCursor().position()
        start = text.rfind(",", 0, cursor_position) + 1
        next_comma = text.find(",", cursor_position)
        end = len(text) if next_comma < 0 else next_comma
        while start < cursor_position and text[start].isspace():
            start += 1
        while end > cursor_position and text[end - 1].isspace():
            end -= 1
        query = text[start:cursor_position].strip()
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

    def _complete_tag(self, tag):
        text = self.toPlainText()
        suffix_text = text[self._token_end:]
        suffix = "" if suffix_text.lstrip().startswith(",") else ", "
        replacement = str(tag) + suffix
        cursor = self.textCursor()
        cursor.setPosition(self._token_start)
        cursor.setPosition(self._token_end, QTextCursor.KeepAnchor)
        self._completing = True
        try:
            cursor.insertText(replacement)
            self.setTextCursor(cursor)
        finally:
            self._completing = False
        self._completer.popup().hide()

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

    def focusOutEvent(self, event):
        self._completer.popup().hide()
        super().focusOutEvent(event)


__all__ = ["TagAutocompleteTextEdit"]
