import json
import shutil
from pathlib import Path
from datetime import datetime
from typing import List, Optional, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QLineEdit, QFileDialog,
    QMessageBox, QGroupBox, QSplitter, QInputDialog, QFrame,
    QTabWidget, QSpinBox, QComboBox, QPlainTextEdit, QCheckBox, QFormLayout, QDialog,
    QScrollArea,
)

from core.config_manager import ConfigManager
from core.dictionary_merger import (
    collect_tag_locations, merge_tag_dictionaries, validate_merge_dictionary,
)
from core.default_tag_dict import DEFAULT_TAG_GROUPS, DEFAULT_GROUP_ORDER
from core.tag_dictionary import (
    build_custom_tag_dict, build_empty_dictionary_template,
    build_group_order, load_tag_dictionary,
)
from core.tag_sorter import parse_fixed_tag_positions
from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog


class TagListEditor(QGroupBox):
    tags_changed = Signal()

    def __init__(self, title: str, description: str, parent=None):
        super().__init__(title, parent)
        self.description = description
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        lbl_desc = QLabel(self.description)
        lbl_desc.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        lbl_desc.setWordWrap(True)
        layout.addWidget(lbl_desc)

        # 追加用入力欄
        add_layout = QHBoxLayout()
        self.txt_new_tag = TagAutocompleteLineEdit()
        self.txt_new_tag.setPlaceholderText("タグ名を入力 (カンマ区切りで複数可)...")
        self.txt_new_tag.returnPressed.connect(self._add_tag)
        add_layout.addWidget(self.txt_new_tag)

        btn_add = QPushButton("➕ 追加")
        btn_add.setObjectName("primaryBtn")
        btn_add.clicked.connect(self._add_tag)
        add_layout.addWidget(btn_add)
        layout.addLayout(add_layout)

        # タグリスト
        self.list_tags = QListWidget()
        self.list_tags.itemDoubleClicked.connect(self._edit_tag)
        layout.addWidget(self.list_tags)

        # 操作ボタン行
        btn_layout = QHBoxLayout()

        btn_edit = QPushButton("✏️ 編集")
        btn_edit.clicked.connect(self._edit_selected_tag)
        btn_layout.addWidget(btn_edit)

        btn_remove = QPushButton("🗑️ 削除")
        btn_remove.setObjectName("dangerBtn")
        btn_remove.clicked.connect(self._remove_tag)
        btn_layout.addWidget(btn_remove)

        btn_clear = QPushButton("全消去")
        btn_clear.clicked.connect(self._clear_all)
        btn_layout.addWidget(btn_clear)

        layout.addLayout(btn_layout)

        # インポート/エクスポート
        io_layout = QHBoxLayout()
        btn_import = QPushButton("📂 txtから読込")
        btn_import.clicked.connect(self._import_from_txt)
        io_layout.addWidget(btn_import)

        btn_export = QPushButton("💾 txtへ保存")
        btn_export.clicked.connect(self._export_to_txt)
        io_layout.addWidget(btn_export)
        layout.addLayout(io_layout)

    def set_tags(self, tags: List[str]):
        self.list_tags.clear()
        for tag in tags:
            self.list_tags.addItem(tag)

    def set_suggester(self, suggester):
        self.txt_new_tag.set_suggester(suggester)

    def get_tags(self) -> List[str]:
        return [self.list_tags.item(i).text() for i in range(self.list_tags.count())]

    def _add_tag(self):
        text = self.txt_new_tag.text().strip()
        if not text:
            return

        new_tags = [t.strip() for t in text.split(",") if t.strip()]
        current = set(self.get_tags())

        added = False
        for tag in new_tags:
            if tag not in current:
                self.list_tags.addItem(tag)
                current.add(tag)
                added = True

        if added:
            self.txt_new_tag.clear()
            self.tags_changed.emit()

    def _edit_selected_tag(self):
        item = self.list_tags.currentItem()
        if item:
            self._edit_tag(item)

    def _edit_tag(self, item: QListWidgetItem):
        new_text, ok = QInputDialog.getText(self, "タグ編集", "新しいタグ名:", text=item.text())
        if ok and new_text.strip():
            item.setText(new_text.strip())
            self.tags_changed.emit()

    def _remove_tag(self):
        item = self.list_tags.currentItem()
        if item:
            self.list_tags.takeItem(self.list_tags.row(item))
            self.tags_changed.emit()

    def _clear_all(self):
        if self.list_tags.count() == 0:
            return
        if QMessageBox.question(self, "確認", "すべてのタグを消去しますか？") == QMessageBox.Yes:
            self.list_tags.clear()
            self.tags_changed.emit()

    def _import_from_txt(self):
        path, _ = QFileDialog.getOpenFileName(self, "タグリストをインポート", "", "テキストファイル (*.txt);;すべてのファイル (*.*)")
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8")
            raw_tags = content.replace("\n", ",").split(",")
            current = set(self.get_tags())
            added_count = 0
            for t in raw_tags:
                tag = t.strip()
                if tag and tag not in current:
                    self.list_tags.addItem(tag)
                    current.add(tag)
                    added_count += 1
            if added_count > 0:
                self.tags_changed.emit()
            QMessageBox.information(self, "インポート完了", f"{added_count} 件のタグを追加しました。")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"ファイルの読み込みに失敗しました:\n{e}")

    def _export_to_txt(self):
        path, _ = QFileDialog.getSaveFileName(self, "タグリストをエクスポート", "tags.txt", "テキストファイル (*.txt)")
        if not path:
            return
        try:
            tags = self.get_tags()
            Path(path).write_text("\n".join(tags), encoding="utf-8")
            QMessageBox.information(self, "エクスポート完了", f"{len(tags)} 件のタグを保存しました。")
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"保存に失敗しました:\n{e}")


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
        top_box = QGroupBox("基本ソート設定")
        top_layout = QHBoxLayout(top_box)

        lbl_fixed = QLabel("デフォルト先頭固定タグ数:")
        lbl_fixed.setStyleSheet("font-weight: bold; color: #60a5fa;")
        top_layout.addWidget(lbl_fixed)

        self.spin_default_fixed = QSpinBox()
        self.spin_default_fixed.setRange(0, 20)
        self.spin_default_fixed.setValue(self.config_mgr.fixed_tag_count)
        self.spin_default_fixed.setFixedWidth(70)
        self.spin_default_fixed.valueChanged.connect(self.changed.emit)
        top_layout.addWidget(self.spin_default_fixed)

        lbl_fixed_desc = QLabel("（トリガーワードやキャラ名など、並び順を固定するタグ数）")
        lbl_fixed_desc.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        top_layout.addWidget(lbl_fixed_desc)

        top_layout.addStretch()

        self.btn_reset = QPushButton("🔄 デフォルト順に戻す")
        self.btn_reset.clicked.connect(self._reset_to_default)
        top_layout.addWidget(self.btn_reset)

        layout.addWidget(top_box)

        position_box = QGroupBox("タグの個別位置指定")
        position_layout = QVBoxLayout(position_box)
        position_help = QLabel(
            "1始まりの位置を指定します。例: swimsuit = 5。指定したタグは先頭固定数とカテゴリ順より優先されます。"
        )
        position_help.setWordWrap(True)
        position_help.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        position_layout.addWidget(position_help)

        self.txt_fixed_positions = QPlainTextEdit()
        self.txt_fixed_positions.setPlaceholderText("# 1タグにつき1行\nswimsuit = 5\n1girl = 1")
        self.txt_fixed_positions.setMaximumHeight(82)
        self.txt_fixed_positions.textChanged.connect(self._on_fixed_positions_changed)
        position_layout.addWidget(self.txt_fixed_positions)

        self.lbl_fixed_positions_status = QLabel()
        self.lbl_fixed_positions_status.setWordWrap(True)
        self.lbl_fixed_positions_status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        position_layout.addWidget(self.lbl_fixed_positions_status)
        layout.addWidget(position_box)

        dictionary_box = QGroupBox("使用するJSON辞書")
        dictionary_layout = QVBoxLayout(dictionary_box)
        dictionary_path_row = QHBoxLayout()
        self.dictionary_path_edit = QLineEdit()
        self.dictionary_path_edit.setReadOnly(True)
        self.dictionary_path_edit.setPlaceholderText("未選択時は従来の組み込み/カスタム辞書を使用")
        dictionary_path_row.addWidget(self.dictionary_path_edit, stretch=1)

        self.btn_browse_dictionary = QPushButton("JSONを選択...")
        self.btn_browse_dictionary.clicked.connect(self._browse_dictionary)
        dictionary_path_row.addWidget(self.btn_browse_dictionary)

        self.btn_create_dictionary = QPushButton("新規辞書を作成...")
        self.btn_create_dictionary.clicked.connect(self._create_dictionary_template)
        dictionary_path_row.addWidget(self.btn_create_dictionary)

        self.btn_clear_dictionary = QPushButton("解除")
        self.btn_clear_dictionary.setToolTip("JSON辞書を解除して従来の辞書に戻します")
        self.btn_clear_dictionary.clicked.connect(self._clear_dictionary)
        dictionary_path_row.addWidget(self.btn_clear_dictionary)
        dictionary_layout.addLayout(dictionary_path_row)

        self.btn_merge_dictionary = QPushButton("他のJSON更新をマージ...")
        self.btn_merge_dictionary.setToolTip(
            "現在選択中の辞書を残し、別のJSON辞書からタグ分類や新しいタグを取り込みます。"
        )
        self.btn_merge_dictionary.clicked.connect(self._merge_dictionary)
        dictionary_layout.addWidget(self.btn_merge_dictionary)

        self.lbl_dictionary_status = QLabel()
        self.lbl_dictionary_status.setWordWrap(True)
        self.lbl_dictionary_status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        dictionary_layout.addWidget(self.lbl_dictionary_status)
        layout.addWidget(dictionary_box)

        # 厳密モードチェックボックス（JSON辞書設定時のみ有効）
        self.chk_strict_mode = QCheckBox(
            "JSON辞書にないタグを 'その他' に送る（厳密モード）"
        )
        self.chk_strict_mode.setToolTip(
            "有効にすると、JSON辞書に登録されていないタグを組み込み辞書やルール判定に"
            "フォールバックさせず、強制的に 'その他' カテゴリへ送ります。\n"
            "辞書の意図通りのカテゴリ順に整列したい場合に推奨します。"
        )
        self.chk_strict_mode.setStyleSheet("color: #d4d4d8; font-size: 12px; padding: 2px 0;")
        self.chk_strict_mode.stateChanged.connect(self._on_strict_mode_changed)
        layout.addWidget(self.chk_strict_mode)

        # メインスプリッター（左：グループ優先順位、右：グループ別カスタム辞書）
        self.legacy_controls_splitter = QSplitter(Qt.Horizontal)
        self.legacy_controls_splitter.setMinimumHeight(360)
        splitter = self.legacy_controls_splitter

        # 左：グループ順位
        self.group_order_box = QGroupBox("カテゴリ順 (上から順にソート)")
        order_layout = QVBoxLayout(self.group_order_box)

        self.list_group_order = QListWidget()
        order_layout.addWidget(self.list_group_order)

        order_btn_layout = QHBoxLayout()
        self.btn_move_group_up = QPushButton("▲ 上へ")
        self.btn_move_group_up.clicked.connect(self._move_group_up)
        order_btn_layout.addWidget(self.btn_move_group_up)

        self.btn_move_group_down = QPushButton("▼ 下へ")
        self.btn_move_group_down.clicked.connect(self._move_group_down)
        order_btn_layout.addWidget(self.btn_move_group_down)

        order_layout.addLayout(order_btn_layout)
        splitter.addWidget(self.group_order_box)

        # 右：グループ別カスタム辞書エディタ
        self.custom_dictionary_box = QGroupBox("ユーザーカスタム辞書登録 (独自タグ・Danbooru外タグの分類)")
        dict_layout = QVBoxLayout(self.custom_dictionary_box)
        dict_layout.setSpacing(8)

        self.lbl_custom_dictionary_disabled = QLabel(
            "JSON選択時はユーザーカスタム辞書は一時無効です。"
        )
        self.lbl_custom_dictionary_disabled.setStyleSheet(
            "color: #a1a1aa; font-size: 11px; font-style: italic;"
        )
        self.lbl_custom_dictionary_disabled.setWordWrap(True)
        self.lbl_custom_dictionary_disabled.hide()
        dict_layout.addWidget(self.lbl_custom_dictionary_disabled)

        grp_select_layout = QHBoxLayout()
        lbl_target_grp = QLabel("編集対象グループ:")
        lbl_target_grp.setStyleSheet("font-weight: bold; color: #34d399;")
        grp_select_layout.addWidget(lbl_target_grp)

        self.combo_groups = QComboBox()
        self.combo_groups.currentIndexChanged.connect(self._on_group_selected)
        grp_select_layout.addWidget(self.combo_groups, stretch=1)
        dict_layout.addLayout(grp_select_layout)

        self.custom_tag_editor = TagListEditor(
            "このグループに登録するタグ一覧",
            "ここに登録されたタグは、Danbooru標準辞書よりも最優先でこのグループとして分類されます。"
        )
        self.custom_tag_editor.tags_changed.connect(self._on_custom_tags_edited)
        dict_layout.addWidget(self.custom_tag_editor)

        splitter.addWidget(self.custom_dictionary_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 7)
        splitter.setSizes([420, 900])

        layout.addWidget(splitter)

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
                self.combo_groups.addItem(f"{name} ({desc})", gid)
        self.combo_groups.blockSignals(False)

        # カスタム辞書データのコピー
        self.custom_groups_data = {
            gid: list(tags)
            for gid, tags in self.config_mgr.custom_tag_groups.items()
        }

        self._on_group_selected()

    def _populate_group_order(self, group_order: List[str]):
        group_names = {gid: name for gid, name, _ in DEFAULT_TAG_GROUPS}
        self.list_group_order.clear()
        for gid in group_order:
            name = group_names.get(gid, gid)
            item = QListWidgetItem(f"{name} ({gid})")
            item.setData(Qt.UserRole, gid)
            self.list_group_order.addItem(item)

    def _browse_dictionary(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "タグ辞書JSONを選択",
            self.dictionary_path_edit.text(),
            "JSONファイル (*.json)",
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
            "新規タグ辞書を作成",
            initial_path,
            "JSONファイル (*.json)",
        )
        if not path_text:
            return
        path = Path(path_text)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        if path.exists():
            answer = QMessageBox.question(
                self,
                "辞書ファイルを上書きしますか？",
                f"次のファイルをテンプレートで上書きしますか？\n{path}",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        temporary_path = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with temporary_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(build_empty_dictionary_template(), handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            temporary_path.replace(path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(
                self,
                "辞書作成エラー",
                f"辞書テンプレートを作成できませんでした:\n{error}",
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
                self, "マージ先の辞書がありません",
                "先に現在使用するJSON辞書を選択または作成してください。",
            )
            return
        target_path = Path(target_text)
        incoming_text, _ = QFileDialog.getOpenFileName(
            self,
            "取り込むJSON辞書を選択",
            str(target_path.parent),
            "JSONファイル (*.json)",
        )
        if not incoming_text:
            return
        incoming_path = Path(incoming_text)
        try:
            if incoming_path.resolve() == target_path.resolve():
                raise ValueError("マージ元に現在の辞書と同じファイルは選択できません")
            existing = validate_merge_dictionary(load_tag_dictionary(target_path))
            incoming = validate_merge_dictionary(load_tag_dictionary(incoming_path))
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.critical(
                self, "辞書を読み込めません",
                f"マージ元またはマージ先のJSON辞書を読み込めませんでした。\n\n{error}",
            )
            return

        dialog = DictionaryMergeDialog(existing, incoming, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            merged = merge_tag_dictionaries(existing, incoming, dialog.selected_choices())
            backup_dir = target_path.parent / ".lora_taghelper_backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_path = backup_dir / (
                f"{target_path.name}.{datetime.now():%Y%m%d-%H%M%S-%f}.bak"
            )
            shutil.copy2(target_path, backup_path)
            temporary_path = target_path.with_name(target_path.name + ".tmp")
            with temporary_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(merged, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            temporary_path.replace(target_path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(
                self, "辞書マージエラー",
                f"辞書をマージできませんでした。元の辞書をバックアップしています。\n\n{error}",
            )
            return

        self._populate_group_order(build_group_order(merged))
        self._update_dictionary_status()
        self.changed.emit()
        self.dictionary_updated.emit(str(target_path))
        QMessageBox.information(
            self, "辞書マージ完了",
            f"マージしました。\n"
            f"現在のタグ: {len(collect_tag_locations(existing))} 件\n"
            f"マージ後のタグ: {len(collect_tag_locations(merged))} 件\n"
            f"バックアップ: {backup_path}",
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
            self.lbl_dictionary_status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
            self.lbl_dictionary_status.setText(
                "辞書未選択: 従来のカテゴリ順とユーザーカスタム分類を使用します。"
            )
            return True

        if not dictionary_exists:
            self.lbl_dictionary_status.setStyleSheet("color: #fbbf24; font-size: 11px;")
            self.lbl_dictionary_status.setText(
                f"辞書ファイルがありません: {path}。従来の組み込み/ユーザーカスタム辞書で起動中です。"
                "新規作成・選択・解除ができます。"
            )
            return True

        try:
            dictionary = load_tag_dictionary(path)
            if not isinstance(dictionary.get("categories"), dict):
                raise ValueError("categories オブジェクトがありません")
            if not isinstance(dictionary.get("category_order"), list):
                raise ValueError("category_order 配列がありません")
            group_order = build_group_order(dictionary)
            tag_mapping = build_custom_tag_dict(dictionary)
        except Exception as error:
            self.lbl_dictionary_status.setStyleSheet("color: #f87171; font-size: 11px;")
            self.lbl_dictionary_status.setText(f"辞書を読み込めません: {error}")
            return False

        self.lbl_dictionary_status.setStyleSheet("color: #34d399; font-size: 11px;")
        self.lbl_dictionary_status.setText(
            f"有効: {len(group_order)}カテゴリ / {len(tag_mapping)}タグ。"
            "表示中のカテゴリ順はソートへ反映されます。"
            "JSON選択時はユーザーカスタム辞書は一時無効です。"
        )
        return True

    def validate_dictionary_selection(self) -> bool:
        return self._update_dictionary_status()

    def validate_fixed_positions(self) -> bool:
        try:
            positions = parse_fixed_tag_positions(self.txt_fixed_positions.toPlainText())
        except ValueError as error:
            self.lbl_fixed_positions_status.setStyleSheet("color: #f87171; font-size: 11px;")
            self.lbl_fixed_positions_status.setText(str(error))
            return False

        self.lbl_fixed_positions_status.setStyleSheet("color: #34d399; font-size: 11px;")
        self.lbl_fixed_positions_status.setText(
            f"位置指定: {len(positions)}件。1始まりで設定し、ソート時は固定位置を優先します。"
            if positions
            else "位置指定なし"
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
            "デフォルト復元",
            "タグ整列順序およびカスタム辞書をデフォルトに戻しますか？",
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


class SettingsView(QWidget):
    settings_saved = Signal()
    dictionary_updated = Signal(str)

    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._init_ui()
        self.sort_settings_tab.dictionary_updated.connect(self.dictionary_updated.emit)
        self.load_from_config()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(12)

        # 重複警告バー（要件5: 重複登録を警告する）
        self.warning_frame = QFrame()
        self.warning_frame.setStyleSheet("""
            QFrame {
                background-color: #451a03;
                border: 1px solid #f59e0b;
                border-radius: 6px;
                padding: 8px;
            }
        """)
        warning_layout = QHBoxLayout(self.warning_frame)
        self.lbl_warning = QLabel()
        self.lbl_warning.setStyleSheet("color: #fef3c7; font-weight: bold;")
        self.lbl_warning.setWordWrap(True)
        warning_layout.addWidget(self.lbl_warning)
        self.warning_frame.hide()
        main_layout.addWidget(self.warning_frame)

        # タブウィジェット
        tabs = QTabWidget()

        # ---- タブ1: 自動削除 & 要チェックタグ設定 ----
        tab_cleaner = QWidget()
        cleaner_layout = QVBoxLayout(tab_cleaner)
        cleaner_layout.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Horizontal)

        # 1. 問答無用の削除タグエディタ (要件3)
        self.editor_always = TagListEditor(
            "1. 問答無用の削除タグ (確認なしで自動削除)",
            "ここに登録されたタグはフォルダ読込時に確認なしで自動的に削除されます（完全一致判定）。"
        )
        self.editor_always.tags_changed.connect(self._on_tags_changed)
        splitter.addWidget(self.editor_always)

        # 2. 削除前要チェックタグエディタ (要件4)
        self.editor_check = TagListEditor(
            "2. 削除前要チェックタグ (確認後に処理)",
            "ここに登録されたタグはすぐには削除されず、該当画像を一覧化して確認画面に表示されます。"
        )
        self.editor_check.tags_changed.connect(self._on_tags_changed)
        splitter.addWidget(self.editor_check)

        cleaner_layout.addWidget(splitter)
        tabs.addTab(tab_cleaner, "🗑️ 自動削除・要チェックタグ")

        # ---- タブ2: タグ自動整列・辞書設定 ----
        self.sort_settings_tab = TagSortSettingsWidget(self.config_mgr)
        self.sort_settings_scroll = QScrollArea()
        self.sort_settings_scroll.setWidgetResizable(True)
        self.sort_settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sort_settings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.sort_settings_tab.setMinimumWidth(0)
        self.sort_settings_tab.setMinimumHeight(900)
        self.sort_settings_scroll.setWidget(self.sort_settings_tab)
        tabs.addTab(self.sort_settings_scroll, "🏷️ タグ自動整列・辞書設定")

        autocomplete_tab = QWidget()
        autocomplete_layout = QVBoxLayout(autocomplete_tab)
        autocomplete_layout.addWidget(QLabel(
            "DanbooruタグのCSVを指定すると、タグ入力欄の候補に使用します。"
            "CSVの1列目をタグ名、2列目を翻訳として読み込みます。言語は問いません。"
        ))
        autocomplete_path_row = QHBoxLayout()
        self.autocomplete_csv_path_edit = QLineEdit()
        self.autocomplete_csv_path_edit.setReadOnly(True)
        self.autocomplete_csv_path_edit.setPlaceholderText(
            "未指定時は output/danbooru-machine-jp.csv を使用"
        )
        autocomplete_path_row.addWidget(self.autocomplete_csv_path_edit, 1)
        self.btn_browse_autocomplete_csv = QPushButton("CSVを選択...")
        self.btn_browse_autocomplete_csv.clicked.connect(self._browse_autocomplete_csv)
        autocomplete_path_row.addWidget(self.btn_browse_autocomplete_csv)
        self.btn_clear_autocomplete_csv = QPushButton("標準に戻す")
        self.btn_clear_autocomplete_csv.clicked.connect(self.autocomplete_csv_path_edit.clear)
        autocomplete_path_row.addWidget(self.btn_clear_autocomplete_csv)
        autocomplete_layout.addLayout(autocomplete_path_row)
        autocomplete_layout.addWidget(QLabel(
            "選択したCSVは初期導入に含まれません。配布元から入手してファイルを選択してください。"
        ))
        autocomplete_layout.addStretch(1)
        tabs.addTab(autocomplete_tab, "🔤 オートコンプリート辞書")

        ai_tab = QWidget()
        ai_layout = QVBoxLayout(ai_tab)
        ai_layout.addWidget(QLabel("AIタグチェック（OpenAI互換API・任意）"))
        self.ai_warning = QLabel(
            "⚠ AIチェックではタグ名のテキストが設定先サーバーへ送信されます。送信先のプライバシーポリシーを確認してください。\n"
            "ローカルLLM（Ollama等）を使う場合は外部送信されません。画像データはこの機能から送信しません。"
        )
        self.ai_warning.setWordWrap(True)
        self.ai_warning.setStyleSheet("QLabel { background: #451a03; color: #fef3c7; border: 1px solid #f59e0b; border-radius: 6px; padding: 8px; }")
        ai_layout.addWidget(self.ai_warning)
        ai_form = QFormLayout()
        self.ai_base_url_edit = QLineEdit(); self.ai_base_url_edit.setPlaceholderText("例: https://api.openai.com/v1 または http://localhost:11434/v1")
        self.ai_api_key_edit = QLineEdit(); self.ai_api_key_edit.setEchoMode(QLineEdit.Password); self.ai_api_key_edit.setPlaceholderText("ローカルLLMでは空欄可")
        self.ai_model_edit = QLineEdit(); self.ai_model_edit.setPlaceholderText("モデル名")
        self.ai_base_url_edit.textChanged.connect(self._update_ai_warning)
        self.ai_api_key_edit.textChanged.connect(self._update_ai_warning)
        ai_form.addRow("Base URL", self.ai_base_url_edit); ai_form.addRow("APIキー", self.ai_api_key_edit); ai_form.addRow("モデル", self.ai_model_edit)
        ai_layout.addLayout(ai_form); ai_layout.addStretch()
        tabs.addTab(ai_tab, "🧪 AIチェック設定")
        main_layout.addWidget(tabs)

        editor_box = QGroupBox("外部編集エディタ")
        editor_layout = QHBoxLayout(editor_box)
        self.external_editor_path_edit = QLineEdit()
        self.external_editor_path_edit.setPlaceholderText("エディタの実行ファイルを指定")
        self.external_editor_path_edit.setToolTip(
            "4. タグコピペ・保存から、現在のデータセットフォルダを渡して起動します。"
        )
        editor_layout.addWidget(self.external_editor_path_edit, 1)
        self.btn_browse_external_editor = QPushButton("参照...")
        self.btn_browse_external_editor.clicked.connect(self._browse_external_editor)
        editor_layout.addWidget(self.btn_browse_external_editor)
        main_layout.addWidget(editor_box)

        # 下部ボタングループ
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()

        self.btn_save_config = QPushButton("💾 設定を保存")
        self.btn_save_config.setObjectName("successBtn")
        self.btn_save_config.clicked.connect(self.save_to_config)
        bottom_layout.addWidget(self.btn_save_config)

        main_layout.addLayout(bottom_layout)

    def load_from_config(self):
        self.editor_always.set_tags(self.config_mgr.always_delete_tags)
        self.editor_check.set_tags(self.config_mgr.check_before_delete_tags)
        self.autocomplete_csv_path_edit.setText(self.config_mgr.autocomplete_csv_path)
        self.external_editor_path_edit.setText(self.config_mgr.external_editor_path)
        self.ai_base_url_edit.setText(self.config_mgr.ai_base_url)
        self.ai_api_key_edit.setText(self.config_mgr.ai_api_key)
        self.ai_model_edit.setText(self.config_mgr.ai_model)
        self._update_ai_warning()
        self.sort_settings_tab.load_data()
        self._check_duplicates()

    def _update_ai_warning(self):
        self.ai_warning.setVisible(bool(
            self.ai_base_url_edit.text().strip() or self.ai_api_key_edit.text().strip()
        ))

    def _browse_external_editor(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "外部編集エディタを選択",
            self.external_editor_path_edit.text().strip(),
            "実行ファイル (*.exe);;すべてのファイル (*.*)",
        )
        if path:
            self.external_editor_path_edit.setText(path)

    def _browse_autocomplete_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "オートコンプリート用Danbooru CSVを選択",
            self.autocomplete_csv_path_edit.text().strip(),
            "CSVファイル (*.csv);;すべてのファイル (*.*)",
        )
        if path:
            self.autocomplete_csv_path_edit.setText(path)

    def set_suggester(self, suggester):
        for editor in (self.editor_always, self.editor_check,
                       self.sort_settings_tab.custom_tag_editor):
            editor.set_suggester(suggester)

    def _on_tags_changed(self):
        self._check_duplicates()

    def _check_duplicates(self):
        """要件5: 同じタグが両方のリストにある場合、問答無用タグを優先＆警告表示"""
        always_set = set(self.editor_always.get_tags())
        check_set = set(self.editor_check.get_tags())
        duplicates = sorted(list(always_set & check_set))

        if duplicates:
            self.lbl_warning.setText(
                f"⚠️ 【警告】以下のタグが両方のリストに重複登録されています:\n"
                f"「{', '.join(duplicates)}」\n"
                f"※ 実行時は『問答無用の削除タグ』が最優先され、自動削除されます。"
            )
            self.warning_frame.show()
        else:
            self.warning_frame.hide()

    def save_to_config(self):
        if not self.sort_settings_tab.validate_fixed_positions():
            QMessageBox.critical(
                self,
                "位置指定エラー",
                "タグ位置の書式または重複を確認してください。設定は保存されませんでした。",
            )
            return
        if not self.sort_settings_tab.validate_dictionary_selection():
            QMessageBox.critical(
                self,
                "辞書設定エラー",
                "選択したJSON辞書を読み込めません。ファイルを確認するか、辞書選択を解除してください。",
            )
            return

        selected_dictionary_path = self.sort_settings_tab.dictionary_path_edit.text().strip()
        autocomplete_csv_path = self.autocomplete_csv_path_edit.text().strip()
        if autocomplete_csv_path:
            csv_path = Path(autocomplete_csv_path)
            if not csv_path.is_file() or csv_path.suffix.lower() != ".csv":
                QMessageBox.critical(
                    self,
                    "CSV辞書設定エラー",
                    "選択したオートコンプリート辞書CSVが見つかりません。ファイルを選び直すか、標準設定に戻してください。",
                )
                return
        self.config_mgr.always_delete_tags = self.editor_always.get_tags()
        self.config_mgr.check_before_delete_tags = self.editor_check.get_tags()
        self.config_mgr.fixed_tag_count = self.sort_settings_tab.spin_default_fixed.value()
        self.config_mgr.fixed_tag_positions = self.sort_settings_tab.get_fixed_tag_positions()
        self.config_mgr.tag_dictionary_path = selected_dictionary_path
        self.config_mgr.autocomplete_csv_path = autocomplete_csv_path
        dictionary_available = bool(
            selected_dictionary_path and Path(selected_dictionary_path).is_file()
        )
        self.config_mgr.tag_dictionary_mode = "json" if dictionary_available else "legacy"
        if dictionary_available:
            self.config_mgr.tag_dictionary_group_order = self.sort_settings_tab.get_group_order()
        else:
            self.config_mgr.tag_group_order = self.sort_settings_tab.get_group_order()
            self.config_mgr.custom_tag_groups = self.sort_settings_tab.custom_groups_data
        self.config_mgr.sort_strict_mode = self.sort_settings_tab.chk_strict_mode.isChecked()
        self.config_mgr.external_editor_path = self.external_editor_path_edit.text()
        self.config_mgr.ai_base_url = self.ai_base_url_edit.text()
        self.config_mgr.ai_api_key = self.ai_api_key_edit.text()
        self.config_mgr.ai_model = self.ai_model_edit.text()
        self.config_mgr.save()
        self._check_duplicates()

        QMessageBox.information(self, "保存完了", "設定とタグリストを保存しました。")
        self.settings_saved.emit()
