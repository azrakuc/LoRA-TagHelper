"""タグセット作成で使う辞書の編集: 感情の辞書と、よく使うセット名（v0.15）。設定の「辞書設定」から開く。"""

from pathlib import Path
from typing import List

from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from core.config_manager import ConfigManager
from core.emotion_dictionary import EmotionRule, merge_rules, parse_expression_text, parse_replacement_json
from core.i18n import tr
from core.tag_parser import format_tags, parse_tags
from ui.style import mark_tag_list

DIALOG_SIZE = (760, 560)


class TagSetDictionaryDialog(QDialog):
    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.setWindowTitle(tr("タグセット作成の辞書"))
        self.resize(*DIALOG_SIZE)
        layout = QVBoxLayout(self)
        tabs = self.tabs = QTabWidget()
        tabs.addTab(self._build_emotion_tab(), tr("感情の辞書"))
        tabs.addTab(self._build_names_tab(), tr("よく使うセット名"))
        layout.addWidget(tabs)
        buttons = QDialogButtonBox()
        self.btn_save = buttons.addButton(tr("💾 保存"), QDialogButtonBox.AcceptRole)
        cancel = buttons.addButton(tr("キャンセル"), QDialogButtonBox.RejectRole)
        self.btn_save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self._set_rules(config_mgr.emotion_rules)

    def _build_emotion_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        help_label = QLabel(tr(
            "プロンプトセット抽出で、条件のタグがすべてある画像は、ファイル名の代わりにこの名前にします。"
            "複数当てはまるときは、タグの多いものを使います。条件が空の行は、名前の（）の中を条件にします。"))
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("名前"), tr("条件のタグ（カンマ区切り）")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 300)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        mark_tag_list(self.table)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        self.btn_add = QPushButton(tr("＋ 追加"))
        self.btn_add.clicked.connect(self.add_rule)
        self.btn_remove = QPushButton(tr("選んだ行を削除"))
        self.btn_remove.clicked.connect(self.remove_selected_rules)
        self.btn_import = QPushButton(tr("ファイルから読み込む..."))
        self.btn_import.setToolTip(tr(
            "テキスト（1 行に「名前 (タグ, タグ)」）か、tag_replacement.json を読み込んで足します"))
        self.btn_import.clicked.connect(self.import_file)
        for button in (self.btn_add, self.btn_remove, self.btn_import):
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.lbl_import = QLabel()
        layout.addWidget(self.lbl_import)
        return page

    def _build_names_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(tr("1 行に 1 つ入力します。タグセットの名前の欄から選べます。")))
        self.edit_names = QPlainTextEdit("\n".join(self.config_mgr.tag_set_names))
        layout.addWidget(self.edit_names)
        return page

    def show_names_tab(self) -> None:
        self.tabs.setCurrentIndex(1)

    # ---------------------------------------------------------------- 感情の辞書
    def _append_row(self, name: str, tags: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(tags))

    def _set_rules(self, rules: List[EmotionRule]) -> None:
        self.table.setRowCount(0)
        for rule in rules:
            self._append_row(rule.name, format_tags(list(rule.tags)))

    def _rows(self) -> List[tuple]:
        """表の行の (名前, タグの組)。両方とも空の行は除く。"""
        rows = []
        for row in range(self.table.rowCount()):
            name, tags = (self.table.item(row, column).text().strip() for column in (0, 1))
            if name or tags:
                condition = tuple(parse_tags(tags))
                if name and not condition:      # 条件が空なら、名前の（）の中を条件にする
                    found, _skipped = parse_expression_text(name)
                    condition = found[0].tags if found else ()
                rows.append((name, condition))
        return rows

    def rules(self) -> List[EmotionRule]:
        return [EmotionRule(name, tags) for name, tags in self._rows() if name and tags]

    def add_rule(self) -> None:
        self._append_row("", "")
        row = self.table.rowCount() - 1
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def remove_selected_rules(self) -> None:
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("ファイルから読み込む..."), "", tr("感情の一覧 (*.txt *.json)"))
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            if Path(path).suffix.lower() == ".json":
                added, skipped = parse_replacement_json(text), 0
            else:
                added, skipped = parse_expression_text(text)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("タグセット作成の辞書"),
                                tr("読み込めませんでした:\n{error}", error=error))
            return
        # 書きかけの行（名前かタグがないもの）は、残したまま足す
        incomplete = [row for row in self._rows() if not (row[0] and row[1])]
        self._set_rules(merge_rules(self.rules(), added))
        for name, tags in incomplete:
            self._append_row(name, format_tags(list(tags)))
        self.lbl_import.setText(tr(
            "{count} 件を読み込みました（条件のタグがなく飛ばした行: {skipped}）。［保存］で確定します。",
            count=len(added), skipped=skipped))

    # ---------------------------------------------------------------- 保存
    def save(self) -> None:
        if any(not (name and tags) for name, tags in self._rows()):
            QMessageBox.warning(self, tr("タグセット作成の辞書"),
                                tr("感情の辞書に、名前か条件のタグがない行があります。入力するか、削除してください。"))
            return
        self.config_mgr.tag_set_names = self.edit_names.toPlainText().splitlines()
        self.config_mgr.emotion_rules = self.rules()
        self.config_mgr.save()
        self.accept()


__all__ = ["TagSetDictionaryDialog"]
