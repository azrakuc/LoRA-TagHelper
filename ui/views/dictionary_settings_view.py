"""設定画面の「📚 辞書設定」タブ。

使用するJSON辞書（選択・新規作成・解除・他の辞書のマージ）と、オートコンプリート辞書（Danbooru タグ CSV）を
まとめて設定する。以前は JSON辞書を「タグ自動整列」タブ、CSV を「オートコンプリート辞書」タブに置いていた。

JSON辞書を選び直すと dictionary_selected（辞書のパス、表示するカテゴリ順）を出し、整列タブがカテゴリ順と
ユーザーカスタム辞書・厳密モードの有効／無効を合わせる。辞書ファイルの読み込みの確認・テンプレート作成・
マージは core/dictionary_io.py の関数を使う。
"""

from pathlib import Path
from typing import List

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
    QWidget,
)

from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.dictionary_io import (
    create_dictionary_template, load_dictionaries_for_merge, save_merged_dictionary, summarize_dictionary_file,
)
from core.dictionary_merger import collect_tag_locations
from core.i18n import tr
from core.tag_dictionary import build_group_order, load_tag_dictionary
from ui.style import LABEL_HINT, STATUS_ERROR, STATUS_INFO, STATUS_OK, STATUS_WARNING, set_label_role, set_label_status
from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog


class DictionarySettingsWidget(QWidget):
    changed = Signal()
    # JSON辞書の選択が変わった（パス。解除したときは空）と、そのときに表示するカテゴリ順
    dictionary_selected = Signal(str, list)
    # 選択中の辞書ファイルの中身を書き換えた（マージ）。開いている画面に辞書の読み直しを知らせる
    dictionary_updated = Signal(str)

    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # ---- 使用するJSON辞書 ----
        dictionary_box = QGroupBox(tr("使用するJSON辞書"))
        dictionary_layout = QVBoxLayout(dictionary_box)
        dictionary_path_row = QHBoxLayout()
        self.dictionary_path_edit = QLineEdit()
        self.dictionary_path_edit.setReadOnly(True)
        self.dictionary_path_edit.setPlaceholderText(tr("未選択時は従来の組み込み/カスタム辞書を使用"))
        dictionary_path_row.addWidget(self.dictionary_path_edit, stretch=1)

        self.btn_browse_dictionary = QPushButton(tr("JSONを選択..."))
        self.btn_browse_dictionary.clicked.connect(self._browse_dictionary)
        dictionary_path_row.addWidget(self.btn_browse_dictionary)

        self.btn_create_dictionary = QPushButton(tr("新規辞書を作成..."))
        self.btn_create_dictionary.clicked.connect(self._create_dictionary_template)
        dictionary_path_row.addWidget(self.btn_create_dictionary)

        self.btn_clear_dictionary = QPushButton(tr("解除"))
        self.btn_clear_dictionary.setToolTip(tr("JSON辞書を解除して従来の辞書に戻します"))
        self.btn_clear_dictionary.clicked.connect(self._clear_dictionary)
        dictionary_path_row.addWidget(self.btn_clear_dictionary)
        dictionary_layout.addLayout(dictionary_path_row)

        self.btn_merge_dictionary = QPushButton(tr("他のJSON更新をマージ..."))
        self.btn_merge_dictionary.setToolTip(
            tr("現在選択中の辞書を残し、別のJSON辞書からタグ分類や新しいタグを取り込みます。")
        )
        self.btn_merge_dictionary.clicked.connect(self._merge_dictionary)
        dictionary_layout.addWidget(self.btn_merge_dictionary)

        self.lbl_dictionary_status = QLabel()
        self.lbl_dictionary_status.setWordWrap(True)
        set_label_role(self.lbl_dictionary_status, LABEL_HINT)
        dictionary_layout.addWidget(self.lbl_dictionary_status)
        layout.addWidget(dictionary_box)

        # ---- オートコンプリート辞書（Danbooru タグ CSV） ----
        autocomplete_box = QGroupBox(tr("オートコンプリート辞書"))
        autocomplete_layout = QVBoxLayout(autocomplete_box)
        autocomplete_help = QLabel(
            tr("DanbooruタグのCSVを指定すると、タグ入力欄の候補に使用します。"
               "CSVの1列目をタグ名、2列目を翻訳として読み込みます。言語は問いません。")
        )
        autocomplete_help.setWordWrap(True)
        autocomplete_layout.addWidget(autocomplete_help)
        autocomplete_path_row = QHBoxLayout()
        self.autocomplete_csv_path_edit = QLineEdit()
        self.autocomplete_csv_path_edit.setReadOnly(True)
        self.autocomplete_csv_path_edit.setPlaceholderText(
            tr("未指定時は output/danbooru-machine-jp.csv を使用")
        )
        autocomplete_path_row.addWidget(self.autocomplete_csv_path_edit, 1)
        self.btn_browse_autocomplete_csv = QPushButton(tr("CSVを選択..."))
        self.btn_browse_autocomplete_csv.clicked.connect(self._browse_autocomplete_csv)
        autocomplete_path_row.addWidget(self.btn_browse_autocomplete_csv)
        self.btn_clear_autocomplete_csv = QPushButton(tr("標準に戻す"))
        self.btn_clear_autocomplete_csv.clicked.connect(self.autocomplete_csv_path_edit.clear)
        autocomplete_path_row.addWidget(self.btn_clear_autocomplete_csv)
        autocomplete_layout.addLayout(autocomplete_path_row)
        autocomplete_note = QLabel(
            tr("選択したCSVは初期導入に含まれません。配布元から入手してファイルを選択してください。")
        )
        autocomplete_note.setWordWrap(True)
        autocomplete_layout.addWidget(autocomplete_note)
        layout.addWidget(autocomplete_box)

        layout.addStretch(1)

    # ---------------------------------------------------------------- 読み込み・値
    def load_data(self):
        self.dictionary_path_edit.setText(self.config_mgr.tag_dictionary_path)
        self.autocomplete_csv_path_edit.setText(self.config_mgr.autocomplete_csv_path)
        self._update_dictionary_status()

    def dictionary_path(self) -> str:
        return self.dictionary_path_edit.text().strip()

    def autocomplete_csv_path(self) -> str:
        return self.autocomplete_csv_path_edit.text().strip()

    def validate_dictionary_selection(self) -> bool:
        return self._update_dictionary_status()

    def _select(self, path: str, group_order: List[str]) -> None:
        """選択した辞書を表示し、整列タブにカテゴリ順を渡す。"""
        self.dictionary_path_edit.setText(path)
        self._update_dictionary_status()
        self.dictionary_selected.emit(path, list(group_order))
        self.changed.emit()

    # ---------------------------------------------------------------- JSON辞書
    def _browse_dictionary(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("タグ辞書JSONを選択"),
            self.dictionary_path(),
            tr("JSONファイル (*.json)"),
        )
        if not path:
            return
        self.dictionary_path_edit.setText(path)
        if not self._update_dictionary_status():
            return  # 読めない辞書。状態の表示だけ変え、カテゴリ順は変えない（保存時にも止める）
        current_path = self.config_mgr.tag_dictionary_path
        if current_path and Path(path).resolve() == Path(current_path).resolve():
            order = self.config_mgr.get_tag_dictionary_group_order()
        else:
            order = build_group_order(load_tag_dictionary(path))
        self._select(path, order)

    def _create_dictionary_template(self):
        current = self.dictionary_path()
        default_path = Path(__file__).resolve().parents[2] / "output" / "tag_dictionary.json"
        if current:
            current_path = Path(current)
            initial_path = str(
                current_path.with_name(f"{current_path.stem}_new.json")
                if current_path.exists() else current_path
            )
        else:
            initial_path = str(default_path)
        path_text, _ = QFileDialog.getSaveFileName(
            self,
            tr("新規タグ辞書を作成"),
            initial_path,
            tr("JSONファイル (*.json)"),
        )
        if not path_text:
            return
        path = Path(path_text)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        if path.exists():
            answer = QMessageBox.question(
                self,
                tr("辞書ファイルを上書きしますか？"),
                tr("次のファイルをテンプレートで上書きしますか？\n{path}", path=path),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        try:
            create_dictionary_template(path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(
                self,
                tr("辞書作成エラー"),
                tr("辞書テンプレートを作成できませんでした:\n{error}", error=error),
            )
            return
        self._select(str(path), build_group_order(load_tag_dictionary(path)))

    def _clear_dictionary(self):
        legacy_order = self.config_mgr.config.get("tag_group_order", DEFAULT_GROUP_ORDER)
        self._select("", legacy_order)

    def _merge_dictionary(self):
        target_text = self.dictionary_path()
        if not target_text or not Path(target_text).is_file():
            QMessageBox.information(
                self, tr("マージ先の辞書がありません"),
                tr("先に現在使用するJSON辞書を選択または作成してください。"),
            )
            return
        target_path = Path(target_text)
        incoming_text, _ = QFileDialog.getOpenFileName(
            self,
            tr("取り込むJSON辞書を選択"),
            str(target_path.parent),
            tr("JSONファイル (*.json)"),
        )
        if not incoming_text:
            return
        incoming_path = Path(incoming_text)
        try:
            existing, incoming = load_dictionaries_for_merge(target_path, incoming_path)
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.critical(
                self, tr("辞書を読み込めません"),
                tr("マージ元またはマージ先のJSON辞書を読み込めませんでした。\n\n{error}", error=error),
            )
            return

        dialog = DictionaryMergeDialog(existing, incoming, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            merged, backup_path = save_merged_dictionary(target_path, existing, incoming, dialog.selected_choices())
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(
                self, tr("辞書マージエラー"),
                tr("辞書をマージできませんでした。元の辞書をバックアップしています。\n\n{error}", error=error),
            )
            return

        self._select(str(target_path), build_group_order(merged))
        self.dictionary_updated.emit(str(target_path))
        QMessageBox.information(
            self, tr("辞書マージ完了"),
            tr("マージしました。\n現在のタグ: {current_count} 件\nマージ後のタグ: {merged_count} 件\nバックアップ: {backup_path}", current_count=len(collect_tag_locations(existing)), merged_count=len(collect_tag_locations(merged)), backup_path=backup_path),
        )

    def _update_dictionary_status(self) -> bool:
        """辞書の状態を表示する。選んだ辞書が読めないときだけ False。"""
        path = self.dictionary_path()
        if not path:
            set_label_status(self.lbl_dictionary_status, STATUS_INFO)
            self.lbl_dictionary_status.setText(
                tr("辞書未選択: 従来のカテゴリ順とユーザーカスタム分類を使用します。")
            )
            return True

        if not Path(path).is_file():
            set_label_status(self.lbl_dictionary_status, STATUS_WARNING)
            self.lbl_dictionary_status.setText(
                tr("辞書ファイルがありません: {path}。従来の組み込み/ユーザーカスタム辞書で起動中です。新規作成・選択・解除ができます。", path=path)
            )
            return True

        try:
            group_order, tag_count = summarize_dictionary_file(path)
        except Exception as error:  # noqa: BLE001 - 読めない理由をそのまま表示する
            set_label_status(self.lbl_dictionary_status, STATUS_ERROR)
            self.lbl_dictionary_status.setText(tr("辞書を読み込めません: {error}", error=error))
            return False

        set_label_status(self.lbl_dictionary_status, STATUS_OK)
        self.lbl_dictionary_status.setText(
            tr("有効: {group_order_count}カテゴリ / {tag_count}タグ。表示中のカテゴリ順はソートへ反映されます。JSON選択時はユーザーカスタム辞書は一時無効です。", group_order_count=len(group_order), tag_count=tag_count)
        )
        return True

    # ---------------------------------------------------------------- オートコンプリート辞書
    def _browse_autocomplete_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("オートコンプリート用Danbooru CSVを選択"),
            self.autocomplete_csv_path(),
            tr("CSVファイル (*.csv);;すべてのファイル (*.*)"),
        )
        if path:
            self.autocomplete_csv_path_edit.setText(path)


__all__ = ["DictionarySettingsWidget"]
