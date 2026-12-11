"""設定画面の「📚 辞書設定」タブ。

上から、オートコンプリート辞書（Danbooru タグ CSV）、使用するJSON辞書（選択・新規作成・解除・他の辞書の
マージ）、厳密モード、カテゴリ順、ユーザーカスタム辞書を設定する（#29）。以前は、JSON辞書・厳密モード・
カテゴリ順・ユーザーカスタム辞書を「タグ自動整列」タブ、CSV を「オートコンプリート辞書」タブに置いていた。

JSON辞書を選び直すと、カテゴリ順を選んだ辞書のものに入れ替え、ユーザーカスタム辞書と厳密モードの
有効／無効を合わせる。辞書ファイルの読み込みの確認・テンプレート作成・マージは core/dictionary_io.py の
関数を使う。
"""

from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from core.app_paths import data_dir
from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_GROUP_ORDER, DEFAULT_TAG_GROUPS
from core.dictionary_io import (
    create_dictionary_template, dictionary_path_from_zip, extract_dictionary_from_zip, is_zip_path,
    load_dictionaries_for_merge, save_merged_dictionary, summarize_dictionary_file,
)
from core.dictionary_merger import collect_tag_locations
from core.i18n import tr
from core.tag_dictionary import build_category_labels, build_group_order, load_tag_dictionary
from ui.style import LABEL_HINT, STATUS_ERROR, STATUS_INFO, STATUS_OK, STATUS_WARNING, set_label_role, set_label_status
from ui.widgets.category_order_list import category_order, fill_category_order, move_category
from ui.widgets.dictionary_category_dialog import DictionaryCategoryDialog
from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog
from ui.widgets.tag_list_editor import TagListEditor
from ui.widgets.tag_set_dictionary_dialog import TagSetDictionaryDialog


def _dictionary_file_filter() -> str:
    """JSON 辞書を選ぶダイアログの種類（ZIP も選べる。中の JSON は 1 つだけ。v0.14.5）。"""
    return tr("辞書ファイル (*.json *.zip);;JSONファイル (*.json);;ZIPファイル (*.zip)")


class DictionarySettingsWidget(QWidget):
    changed = Signal()
    # 選択中の辞書ファイルの中身を書き換えた（マージ）。開いている画面に辞書の読み直しを知らせる
    dictionary_updated = Signal(str)

    def __init__(self, config_mgr: ConfigManager, parent=None, dataset=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.dataset = dataset     # 分類の編集で、画像にある未登録のタグを出すために読む
        self.custom_groups_data: Dict[str, List[str]] = {}
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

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
        edit_row = QHBoxLayout()
        self.btn_edit_categories = QPushButton(tr("🗂 タグの分類を編集..."))
        self.btn_edit_categories.setToolTip(tr("辞書のタグと未登録のタグを一覧にして、分類先のカテゴリを指定します。"))
        self.btn_edit_categories.clicked.connect(self._edit_categories)
        edit_row.addWidget(self.btn_edit_categories, stretch=1)
        edit_row.addWidget(self.btn_merge_dictionary, stretch=1)
        dictionary_layout.addLayout(edit_row)

        self.lbl_dictionary_status = QLabel()
        self.lbl_dictionary_status.setWordWrap(True)
        set_label_role(self.lbl_dictionary_status, LABEL_HINT)
        dictionary_layout.addWidget(self.lbl_dictionary_status)
        layout.addWidget(dictionary_box)

        # ---- タグセット作成（タブ6）の辞書: 感情の辞書とよく使うセット名 ----
        tag_set_box = QGroupBox(tr("タグセット作成の辞書"))
        tag_set_layout = QHBoxLayout(tag_set_box)
        tag_set_help = QLabel(tr("タブ6の「タグセット作成」で使う、感情の辞書とよく使うセット名を登録します。"))
        tag_set_help.setWordWrap(True)
        tag_set_layout.addWidget(tag_set_help, 1)
        self.btn_edit_tag_set_dictionary = QPushButton(tr("🎭 感情の辞書・セット名を編集..."))
        self.btn_edit_tag_set_dictionary.clicked.connect(self._edit_tag_set_dictionary)
        tag_set_layout.addWidget(self.btn_edit_tag_set_dictionary)
        layout.addWidget(tag_set_box)

        # ---- 厳密モード（JSON辞書を設定しているときだけ有効） ----
        self.chk_strict_mode = QCheckBox(
            tr("JSON辞書にないタグを 'その他' に送る（厳密モード）")
        )
        self.chk_strict_mode.setToolTip(
            tr("有効にすると、JSON辞書に登録されていないタグを組み込み辞書やルール判定に"
            "フォールバックさせず、強制的に 'その他' カテゴリへ送ります。\n"
            "辞書の意図通りのカテゴリ順に整列したい場合に推奨します。")
        )
        self.chk_strict_mode.setStyleSheet("QCheckBox { color: #d4d4d8; font-size: 12px; padding: 2px 0; }")
        self.chk_strict_mode.stateChanged.connect(self._on_strict_mode_changed)
        layout.addWidget(self.chk_strict_mode)

        # ---- カテゴリ順（左）とユーザーカスタム辞書（右） ----
        self.legacy_controls_splitter = QSplitter(Qt.Horizontal)
        self.legacy_controls_splitter.setMinimumHeight(360)
        splitter = self.legacy_controls_splitter

        self.group_order_box = QGroupBox(tr("カテゴリ順 (上から順にソート)"))
        order_layout = QVBoxLayout(self.group_order_box)

        self.list_group_order = QListWidget()
        order_layout.addWidget(self.list_group_order)

        order_btn_layout = QHBoxLayout()
        self.btn_move_group_up = QPushButton(tr("▲ 上へ"))
        self.btn_move_group_up.clicked.connect(self._move_group_up)
        order_btn_layout.addWidget(self.btn_move_group_up)

        self.btn_move_group_down = QPushButton(tr("▼ 下へ"))
        self.btn_move_group_down.clicked.connect(self._move_group_down)
        order_btn_layout.addWidget(self.btn_move_group_down)
        order_layout.addLayout(order_btn_layout)

        self.btn_reset_categories = QPushButton(tr("🔄 カテゴリ順を初期に戻す"))
        self.btn_reset_categories.setToolTip(
            tr("カテゴリ順を最初の状態に戻します。JSON辞書を使っていないときは、ユーザーカスタム辞書も空にします。")
        )
        self.btn_reset_categories.clicked.connect(self._reset_categories)
        order_layout.addWidget(self.btn_reset_categories)
        splitter.addWidget(self.group_order_box)

        self.custom_dictionary_box = QGroupBox(tr("ユーザーカスタム辞書登録 (独自タグ・Danbooru外タグの分類)"))
        custom_layout = QVBoxLayout(self.custom_dictionary_box)
        custom_layout.setSpacing(8)

        self.lbl_custom_dictionary_disabled = QLabel(
            tr("JSON選択時はユーザーカスタム辞書は一時無効です。")
        )
        self.lbl_custom_dictionary_disabled.setStyleSheet("QLabel { color: #a1a1aa; font-size: 11px; font-style: italic; }")
        self.lbl_custom_dictionary_disabled.setWordWrap(True)
        self.lbl_custom_dictionary_disabled.hide()
        custom_layout.addWidget(self.lbl_custom_dictionary_disabled)

        grp_select_layout = QHBoxLayout()
        lbl_target_grp = QLabel(tr("編集対象グループ:"))
        lbl_target_grp.setStyleSheet("QLabel { font-weight: bold; color: #34d399; }")
        grp_select_layout.addWidget(lbl_target_grp)

        self.combo_groups = QComboBox()
        self.combo_groups.currentIndexChanged.connect(self._on_group_selected)
        grp_select_layout.addWidget(self.combo_groups, stretch=1)
        custom_layout.addLayout(grp_select_layout)

        self.custom_tag_editor = TagListEditor(
            tr("このグループに登録するタグ一覧"),
            tr("ここに登録されたタグは、Danbooru標準辞書よりも最優先でこのグループとして分類されます。")
        )
        self.custom_tag_editor.tags_changed.connect(self._on_custom_tags_edited)
        custom_layout.addWidget(self.custom_tag_editor)

        splitter.addWidget(self.custom_dictionary_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 7)
        splitter.setSizes([420, 900])
        layout.addWidget(splitter)

    # ---------------------------------------------------------------- 読み込み・値
    def load_data(self):
        self.dictionary_path_edit.setText(self.config_mgr.tag_dictionary_path)
        self.autocomplete_csv_path_edit.setText(self.config_mgr.autocomplete_csv_path)
        self._update_dictionary_status()
        self._update_dictionary_state(self.config_mgr.tag_dictionary_path)

        # 厳密モードの初期値を設定する（辞書が設定されている場合のみ有効化）
        self.chk_strict_mode.blockSignals(True)
        self.chk_strict_mode.setChecked(self.config_mgr.sort_strict_mode)
        self.chk_strict_mode.blockSignals(False)

        self._populate_group_order(self.config_mgr.tag_group_order)

        self.combo_groups.blockSignals(True)
        self.combo_groups.clear()
        for gid, name, desc in DEFAULT_TAG_GROUPS:
            if gid != "other":
                self.combo_groups.addItem(f"{tr(name)} ({tr(desc)})", gid)
        self.combo_groups.blockSignals(False)

        self.custom_groups_data = {
            gid: list(tags)
            for gid, tags in self.config_mgr.custom_tag_groups.items()
        }
        self._on_group_selected()

    def dictionary_path(self) -> str:
        return self.dictionary_path_edit.text().strip()

    def autocomplete_csv_path(self) -> str:
        return self.autocomplete_csv_path_edit.text().strip()

    def validate_dictionary_selection(self) -> bool:
        return self._update_dictionary_status()

    def _select(self, path: str, group_order: List[str]) -> None:
        """選択した辞書を表示し、カテゴリ順と、ユーザーカスタム辞書・厳密モードの有効／無効を合わせる。"""
        self.dictionary_path_edit.setText(path)
        self._update_dictionary_status()
        self._populate_group_order(group_order)
        self._update_dictionary_state(path)
        self.changed.emit()

    # ---------------------------------------------------------------- JSON辞書
    def _browse_dictionary(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("タグ辞書JSONを選択"),
            self.dictionary_path(),
            _dictionary_file_filter(),
        )
        if path and is_zip_path(path):
            path = self._extract_zip_dictionary(path)   # 中の JSON を取り出して、それを使う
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

    def _extract_zip_dictionary(self, zip_path: str) -> str:
        """ZIP の中の JSON 辞書を、ZIP と同じフォルダに取り出す。取り出したパス（やめた・失敗したら空）を返す。"""
        try:
            target = dictionary_path_from_zip(zip_path)
            overwrite = False
            if target.exists():
                answer = QMessageBox.question(
                    self, tr("同じ名前の辞書があります"),
                    tr("{path} があります。ZIP の中身で上書きしますか？\n（元のファイルは、辞書のバックアップに残します）",
                       path=target),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if answer != QMessageBox.Yes:
                    return ""
                overwrite = True
            return str(extract_dictionary_from_zip(zip_path, overwrite=overwrite))
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, tr("辞書を読み込めません"),
                                 tr("ZIP から JSON 辞書を取り出せませんでした。\n\n{error}", error=error))
            return ""

    def _create_dictionary_template(self):
        current = self.dictionary_path()
        default_path = data_dir() / "output" / "tag_dictionary.json"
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

    def _edit_tag_set_dictionary(self):
        """保存は画面の［保存］ですぐに行う（［設定を保存］は要らない）。"""
        dialog = TagSetDictionaryDialog(self.config_mgr, self)
        dialog.exec()
        dialog.deleteLater()

    def _edit_categories(self):
        path = self.dictionary_path()
        if not path or not Path(path).is_file():
            QMessageBox.information(
                self, tr("JSON辞書が利用できません"), tr("先に現在使用するJSON辞書を選択または作成してください。"))
            return
        items = self.dataset.items if self.dataset is not None else []
        try:
            dialog = DictionaryCategoryDialog(path, self, [tag for item in items for tag in item.current_tags])
        except Exception as error:  # noqa: BLE001 - 読めない理由をそのまま表示する
            QMessageBox.critical(self, tr("辞書を読み込めません"), tr("辞書を読み込めません: {error}", error=error))
            return
        if dialog.exec() == QDialog.Accepted and dialog.model.moves():
            self.dictionary_updated.emit(path)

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
            _dictionary_file_filter(),   # ZIP なら、中の JSON（1 つだけ）を読む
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

    # ---------------------------------------------------------------- 厳密モード・カテゴリ順・ユーザーカスタム辞書
    def _category_labels(self) -> Dict[str, str]:
        """今選んでいる JSON辞書のカテゴリ名（辞書がないときは組み込みの名前）。

        保存する前に選び直した辞書の名前も出す。タブ3と同じ名前で表示するため、辞書の label を使う。
        """
        path = self.dictionary_path()
        dictionary = None
        if path and Path(path).is_file():
            try:
                dictionary = load_tag_dictionary(path)
            except (OSError, ValueError):
                dictionary = None  # 読めない辞書は、状態の欄でエラーを出す。ここは組み込みの名前で表示する
        return build_category_labels(dictionary)

    def _populate_group_order(self, group_order: List[str]):
        """カテゴリ順を、タブ3と同じ「番号. カテゴリ名」（ツールチップにID）で表示する。"""
        fill_category_order(self.list_group_order, group_order, self._category_labels())

    def _update_dictionary_state(self, path: str) -> None:
        """JSON辞書があるときは、ユーザーカスタム辞書を無効にし、厳密モードを有効にする。"""
        path = path.strip()
        dictionary_exists = bool(path and Path(path).is_file())
        custom_dictionary_enabled = not dictionary_exists
        self.custom_dictionary_box.setEnabled(custom_dictionary_enabled)
        self.lbl_custom_dictionary_disabled.setVisible(not custom_dictionary_enabled)
        self.custom_dictionary_box.setStyleSheet(
            "" if custom_dictionary_enabled else """
                QGroupBox {
                    background-color: #27272a;
                    color: #71717a;
                    border: 1px solid #52525b;
                    border-radius: 6px;
                    margin-top: 8px;
                    padding-top: 8px;
                }
                QGroupBox::title { color: #71717a; left: 10px; padding: 0 4px; }
            """
        )
        # 厳密モードは JSON辞書が設定されている場合のみ有効化する
        self.chk_strict_mode.setEnabled(dictionary_exists)

    def _on_strict_mode_changed(self):
        self.changed.emit()

    def _on_group_selected(self):
        gid = self.combo_groups.currentData()
        if not gid:
            return
        self.custom_tag_editor.set_tags(self.custom_groups_data.get(gid, []))

    def _on_custom_tags_edited(self):
        gid = self.combo_groups.currentData()
        if gid:
            self.custom_groups_data[gid] = self.custom_tag_editor.get_tags()
            self.changed.emit()

    def _move_group_up(self):
        if move_category(self.list_group_order, -1):
            self.changed.emit()

    def _move_group_down(self):
        if move_category(self.list_group_order, 1):
            self.changed.emit()

    def _reset_categories(self):
        confirm = QMessageBox.question(
            self,
            tr("デフォルト復元"),
            tr("カテゴリ順およびカスタム辞書をデフォルトに戻しますか？"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return
        dictionary_path = self.dictionary_path()
        if dictionary_path and Path(dictionary_path).is_file():
            self._populate_group_order(build_group_order(load_tag_dictionary(dictionary_path)))
        else:
            self._populate_group_order(DEFAULT_GROUP_ORDER)
            self.config_mgr.custom_tag_groups = {}
            self.custom_groups_data = {}
        self._on_group_selected()
        self.changed.emit()

    def get_group_order(self) -> List[str]:
        return category_order(self.list_group_order)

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
