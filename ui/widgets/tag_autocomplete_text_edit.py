"""QTextEdit with comma-token tag completion."""

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QTextEdit

from ui.widgets.tag_completion import TagCompletionMixin, completion_suffix


class TagAutocompleteTextEdit(QTextEdit, TagCompletionMixin):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._setting_text = False
        self._completing = False
        self._init_tag_completion()
        self.textChanged.connect(self._on_text_changed)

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
        self._show_suggestions(self.toPlainText(), self.textCursor().position())

    def _complete_tag(self, tag):
        text = self.toPlainText()
        replacement = str(tag) + completion_suffix(text[self._token_end:])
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
        if self._handle_completion_key(event):
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        self._completer.popup().hide()
        super().focusOutEvent(event)


__all__ = ["TagAutocompleteTextEdit"]
