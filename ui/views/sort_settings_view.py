"""設定画面の「🏷️ タグ自動整列・辞書設定」タブ（Issue #4 で settings_view から分離）。

先頭固定数・個別位置指定・使用するJSON辞書・厳密モード・カテゴリ順・ユーザーカスタム辞書を編集する。
辞書ファイルの読み込みの確認・テンプレート作成・マージは core/dictionary_io.py の関数を使う。
"""

from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,
    QVBoxLayout, QWidget,
)

from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_GROUP_ORDER, DEFAULT_TAG_GROUPS
from core.dictionary_io import (
    create_dictionary_template, load_dictionaries_for_merge, save_merged_dictionary, summarize_dictionary_file,
)
from core.dictionary_merger import collect_tag_locations
from core.tag_dictionary import build_group_order, load_tag_dictionary
from core.tag_sorter import parse_fixed_tag_positions
from ui.style import LABEL_HINT, STATUS_ERROR, STATUS_INFO, STATUS_OK, STATUS_WARNING, set_label_role, set_label_status
from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog
from ui.widgets.tag_list_editor import TagListEditor
from core.i18n import tr


class TagSortSettingsWidget(QWidget):
    changed = Signal()
    dictionary_updated = Signal(str)

    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self.custom_groups_data: Dict[str, List[str]] = {}
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # トップ：先頭固定数設定
        top_box = QGroupBox(tr("基本ソート設定"))
        top_layout = QHBoxLayout(top_box)

        lbl_fixed = QLabel(tr("デフォルト先頭固定タグ数:"))
        lbl_fixed.setStyleSheet("QLabel { font-weight: bold; color: #60a5fa; }")
        top_layout.addWidget(lbl_fixed)

        self.spin_default_fixed = QSpinBox()
        self.spin_default_fixed.setRange(0, 20)
        self.spin_default_fixed.setValue(self.config_mgr.fixed_tag_count)
        self.spin_default_fixed.setFixedWidth(70)
        # valueChanged は新しい値（int）を付けて届くが、changed は値を持たないので、メソッドで受けて捨てる。
        # changed.emit に直接つなぐと、値を変えるたびに TypeError が表示される。
        self.spin_default_fixed.valueChanged.connect(self._on_fixed_count_changed)
        top_layout.addWidget(self.spin_default_fixed)

        lbl_fixed_desc = QLabel(tr("（トリガーワードやキャラ名など、並び順を固定するタグ数）"))
        set_label_role(lbl_fixed_desc, LABEL_HINT)
        top_layout.addWidget(lbl_fixed_desc)

        top_layout.addStretch()

        self.btn_reset = QPushButton(tr("🔄 デフォルト順に戻す"))
        self.btn_reset.clicked.connect(self._reset_to_default)
        top_layout.addWidget(self.btn_reset)

        layout.addWidget(top_box)

        position_box = QGroupBox(tr("タグの個別位置指定"))
        position_layout = QVBoxLayout(position_box)
        position_help = QLabel(
            tr("1始まりの位置を指定します。例: swimsuit = 5。指定したタグは先頭固定数とカテゴリ順より優先されます。")
        )
        position_help.setWordWrap(True)
        set_label_role(position_help, LABEL_HINT)
        position_layout.addWidget(position_help)

        self.txt_fixed_positions = QPlainTextEdit()
        self.txt_fixed_positions.setPlaceholderText(tr("# 1タグにつき1行\nswimsuit = 5\n1girl = 1"))
        self.txt_fixed_positions.setMaximumHeight(82)
        self.txt_fixed_positions.textChanged.connect(self._on_fixed_positions_changed)
        position_layout.addWidget(self.txt_fixed_positions)

        self.lbl_fixed_positions_status = QLabel()
        self.lbl_fixed_positions_status.setWordWrap(True)
        set_label_role(self.lbl_fixed_positions_status, LABEL_HINT)
        position_layout.addWidget(self.lbl_fixed_positions_status)
        layout.addWidget(position_box)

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

        # 厳密モードチェックボックス（JSON辞書設定時のみ有効）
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

        # メインスプリッター（左：グループ優先順位、右：グループ別カスタム辞書）
        self.legacy_controls_splitter = QSplitter(Qt.Horizontal)
        self.legacy_controls_splitter.setMinimumHeight(360)
        splitter = self.legacy_controls_splitter

        # 左：グループ順位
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
        splitter.addWidget(self.group_order_box)

        # 右：グループ別カスタム辞書エディタ
        self.custom_dictionary_box = QGroupBox(tr("ユーザーカスタム辞書登録 (独自タグ・Danbooru外タグの分類)"))
        dict_layout = QVBoxLayout(self.custom_dictionary_box)
        dict_layout.setSpacing(8)

        self.lbl_custom_dictionary_disabled = QLabel(
            tr("JSON選択時はユーザーカスタム辞書は一時無効です。")
        )
        self.lbl_custom_dictionary_disabled.setStyleSheet("QLabel { color: #a1a1aa; font-size: 11px; font-style: italic; }")
        self.lbl_custom_dictionary_disabled.setWordWrap(True)
        self.lbl_custom_dictionary_disabled.hide()
        dict_layout.addWidget(self.lbl_custom_dictionary_disabled)

        grp_select_layout = QHBoxLayout()
        lbl_target_grp = QLabel(tr("編集対象グループ:"))
        lbl_target_grp.setStyleSheet("QLabel { font-weight: bold; color: #34d399; }")
        grp_select_layout.addWidget(lbl_target_grp)

        self.combo_groups = QComboBox()
        self.combo_groups.currentIndexChanged.connect(self._on_group_selected)
        grp_select_layout.addWidget(self.combo_groups, stretch=1)
        dict_layout.addLayout(grp_select_layout)

        self.custom_tag_editor = TagListEditor(
            tr("このグループに登録するタグ一覧"),
            tr("ここに登録されたタグは、Danbooru標準辞書よりも最優先でこのグループとして分類されます。")
        )
        self.custom_tag_editor.tags_changed.connect(self._on_custom_tags_edited)
        dict_layout.addWidget(self.custom_tag_editor)

        splitter.addWidget(self.custom_dictionary_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 7)
        splitter.setSizes([420, 900])

        layout.addWidget(splitter)

    def _on_fixed_count_changed(self, _value: int):
        self.changed.emit()

    def load_data(self):
        saved_positions = self.config_mgr.fixed_tag_positions
        self.txt_fixed_positions.setPlainText(
            "\n".join(
                f"{tag} = {position}"
                for tag, position in sorted(
                    saved_positions.items(), key=lambda entry: (int(entry[1]), entry[0])
                )
            )
        )
        self.validate_fixed_positions()

        self.dictionary_path_edit.setText(self.config_mgr.tag_dictionary_path)
        self._update_dictionary_status()

        # 厳密モードの初期値を設定する（辞書が設定されている場合のみ有効化）
        self.chk_strict_mode.blockSignals(True)
        self.chk_strict_mode.setChecked(self.config_mgr.sort_strict_mode)
        self.chk_strict_mode.blockSignals(False)

        self._populate_group_order(self.config_mgr.tag_group_order)

        # コンボボックスの構築
        self.combo_groups.blockSignals(True)
        self.combo_groups.clear()
        for gid, name, desc in DEFAULT_TAG_GROUPS:
            if gid != "other":
                self.combo_groups.addItem(f"{tr(name)} ({tr(desc)})", gid)
        self.combo_groups.blockSignals(False)

        # カスタム辞書データのコピー
        self.custom_groups_data = {
            gid: list(tags)
            for gid, tags in self.config_mgr.custom_tag_groups.items()
        }

        self._on_group_selected()

    def _populate_group_order(self, group_order: List[str]):
        group_names = {gid: tr(name) for gid, name, _ in DEFAULT_TAG_GROUPS}
        self.list_group_order.clear()
        for gid in group_order:
            name = group_names.get(gid, gid)
            item = QListWidgetItem(f"{name} ({gid})")
            item.setData(Qt.UserRole, gid)
            self.list_group_order.addItem(item)

    def _browse_dictionary(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("タグ辞書JSONを選択"),
            self.dictionary_path_edit.text(),
            tr("JSONファイル (*.json)"),
        )
        if not path:
            return
        self.dictionary_path_edit.setText(path)
        if self._update_dictionary_status():
            current_path = self.config_mgr.tag_dictionary_path
            if current_path and Path(path).resolve() == Path(current_path).resolve():
                order = self.config_mgr.get_tag_dictionary_group_order()
            else:
                order = build_group_order(load_tag_dictionary(path))
            self._populate_group_order(order)
            self.changed.emit()

    def _create_dictionary_template(self):
        current = self.dictionary_path_edit.text().strip()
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

        self.dictionary_path_edit.setText(str(path))
        self._update_dictionary_status()
        self._populate_group_order(build_group_order(load_tag_dictionary(path)))
        self.changed.emit()

    def _clear_dictionary(self):
        self.dictionary_path_edit.clear()
        legacy_order = self.config_mgr.config.get("tag_group_order", DEFAULT_GROUP_ORDER)
        self._populate_group_order(legacy_order)
        self._update_dictionary_status()
        self.changed.emit()

    def _merge_dictionary(self):
        target_text = self.dictionary_path_edit.text().strip()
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

        self._populate_group_order(build_group_order(merged))
        self._update_dictionary_status()
        self.changed.emit()
        self.dictionary_updated.emit(str(target_path))
        QMessageBox.information(
            self, tr("辞書マージ完了"),
            tr("マージしました。\n現在のタグ: {current_count} 件\nマージ後のタグ: {merged_count} 件\nバックアップ: {backup_path}", current_count=len(collect_tag_locations(existing)), merged_count=len(collect_tag_locations(merged)), backup_path=backup_path),
        )

    def _update_dictionary_status(self) -> bool:
        path = self.dictionary_path_edit.text().strip()
        self.group_order_box.setEnabled(True)
        self.btn_move_group_up.setEnabled(True)
        self.btn_move_group_down.setEnabled(True)
        self.btn_reset.setEnabled(True)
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
        if not path:
            set_label_status(self.lbl_dictionary_status, STATUS_INFO)
            self.lbl_dictionary_status.setText(
                tr("辞書未選択: 従来のカテゴリ順とユーザーカスタム分類を使用します。")
            )
            return True

        if not dictionary_exists:
            set_label_status(self.lbl_dictionary_status, STATUS_WARNING)
            self.lbl_dictionary_status.setText(
                tr("辞書ファイルがありません: {path}。従来の組み込み/ユーザーカスタム辞書で起動中です。新規作成・選択・解除ができます。", path=path)
            )
            return True

        try:
            group_order, tag_count = summarize_dictionary_file(path)
        except Exception as error:
            set_label_status(self.lbl_dictionary_status, STATUS_ERROR)
            self.lbl_dictionary_status.setText(tr("辞書を読み込めません: {error}", error=error))
            return False

        set_label_status(self.lbl_dictionary_status, STATUS_OK)
        self.lbl_dictionary_status.setText(
            tr("有効: {group_order_count}カテゴリ / {tag_count}タグ。表示中のカテゴリ順はソートへ反映されます。JSON選択時はユーザーカスタム辞書は一時無効です。", group_order_count=len(group_order), tag_count=tag_count)
        )
        return True

    def validate_dictionary_selection(self) -> bool:
        return self._update_dictionary_status()

    def validate_fixed_positions(self) -> bool:
        try:
            positions = parse_fixed_tag_positions(self.txt_fixed_positions.toPlainText())
        except ValueError as error:
            set_label_status(self.lbl_fixed_positions_status, STATUS_ERROR)
            self.lbl_fixed_positions_status.setText(str(error))
            return False

        set_label_status(self.lbl_fixed_positions_status, STATUS_OK)
        self.lbl_fixed_positions_status.setText(
            tr("位置指定: {positions_count}件。1始まりで設定し、ソート時は固定位置を優先します。", positions_count=len(positions))
            if positions
            else tr("位置指定なし")
        )
        return True

    def _on_fixed_positions_changed(self):
        self.validate_fixed_positions()
        self.changed.emit()

    def _on_strict_mode_changed(self):
        self.changed.emit()

    def get_fixed_tag_positions(self) -> Dict[str, int]:
        return {
            tag: position + 1
            for tag, position in parse_fixed_tag_positions(
                self.txt_fixed_positions.toPlainText()
            ).items()
        }

    def _on_group_selected(self):
        gid = self.combo_groups.currentData()
        if not gid:
            return
        tags = self.custom_groups_data.get(gid, [])
        self.custom_tag_editor.set_tags(tags)

    def _on_custom_tags_edited(self):
        gid = self.combo_groups.currentData()
        if gid:
            self.custom_groups_data[gid] = self.custom_tag_editor.get_tags()
            self.changed.emit()

    def _move_group_up(self):
        row = self.list_group_order.currentRow()
        current_item = self.list_group_order.item(row) if row >= 0 else None
        if row > 0 and current_item and current_item.data(Qt.UserRole) != "other":
            item = self.list_group_order.takeItem(row)
            self.list_group_order.insertItem(row - 1, item)
            self.list_group_order.setCurrentRow(row - 1)
            self.changed.emit()

    def _move_group_down(self):
        row = self.list_group_order.currentRow()
        current_item = self.list_group_order.item(row) if row >= 0 else None
        if (
            0 <= row < self.list_group_order.count() - 2
            and current_item
            and current_item.data(Qt.UserRole) != "other"
        ):
            item = self.list_group_order.takeItem(row)
            self.list_group_order.insertItem(row + 1, item)
            self.list_group_order.setCurrentRow(row + 1)
            self.changed.emit()

    def _reset_to_default(self):
        confirm = QMessageBox.question(
            self,
            tr("デフォルト復元"),
            tr("タグ整列順序およびカスタム辞書をデフォルトに戻しますか？"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm == QMessageBox.Yes:
            dictionary_path = self.dictionary_path_edit.text().strip()
            if dictionary_path:
                self._populate_group_order(build_group_order(load_tag_dictionary(dictionary_path)))
            else:
                self._populate_group_order(DEFAULT_GROUP_ORDER)
                self.config_mgr.custom_tag_groups = {}
                self.custom_groups_data = {}
            self.config_mgr.fixed_tag_count = 1
            self.config_mgr.fixed_tag_positions = {}
            self.txt_fixed_positions.clear()
            self.spin_default_fixed.setValue(1)
            self._on_group_selected()
            self.changed.emit()

    def get_group_order(self) -> List[str]:
        order = []
        for i in range(self.list_group_order.count()):
            item = self.list_group_order.item(i)
            order.append(item.data(Qt.UserRole))
        return order


__all__ = ["TagSortSettingsWidget"]
