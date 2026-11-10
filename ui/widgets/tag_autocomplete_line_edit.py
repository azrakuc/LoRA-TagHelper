"""QLineEdit with comma-token tag completion."""

from PySide6.QtWidgets import QLineEdit

from ui.widgets.tag_completion import TagCompletionMixin, completion_suffix


class TagAutocompleteLineEdit(QLineEdit, TagCompletionMixin):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_tag_completion()
        self.textEdited.connect(self._update_suggestions)

    def _update_suggestions(self, _text):
        self._show_suggestions(self.text(), self.cursorPosition())

    def _complete_tag(self, tag):
        text = self.text()
        before, after = text[:self._token_start], text[self._token_end:]
        replacement = str(tag) + completion_suffix(after)
        self.setText(before + replacement + after)
        self.setCursorPosition(len(before + replacement))

    def keyPressEvent(self, event):
        if self._handle_completion_key(event):
            return
        super().keyPressEvent(event)


__all__ = ["TagAutocompleteLineEdit"]
