from pathlib import Path
from typing import List, Optional, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QLineEdit, QFileDialog,
    QMessageBox, QGroupBox, QSplitter, QInputDialog, QFrame,
    QTabWidget, QSpinBox, QComboBox
)

from core.config_manager import ConfigManager
from core.default_tag_dict import DEFAULT_TAG_GROUPS, DEFAULT_GROUP_ORDER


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
        self.txt_new_tag = QLineEdit()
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

        btn_reset = QPushButton("🔄 デフォルト順に戻す")
        btn_reset.clicked.connect(self._reset_to_default)
        top_layout.addWidget(btn_reset)

        layout.addWidget(top_box)

        # メインスプリッター（左：グループ優先順位、右：グループ別カスタム辞書）
        splitter = QSplitter(Qt.Horizontal)

        # 左：グループ順位
        group_order_box = QGroupBox("グルーピング優先順位 (上から順に整列)")
        order_layout = QVBoxLayout(group_order_box)

        self.list_group_order = QListWidget()
        order_layout.addWidget(self.list_group_order)

        order_btn_layout = QHBoxLayout()
        btn_up = QPushButton("▲ 上へ")
        btn_up.clicked.connect(self._move_group_up)
        order_btn_layout.addWidget(btn_up)

        btn_down = QPushButton("▼ 下へ")
        btn_down.clicked.connect(self._move_group_down)
        order_btn_layout.addWidget(btn_down)

        order_layout.addLayout(order_btn_layout)
        splitter.addWidget(group_order_box)

        # 右：グループ別カスタム辞書エディタ
        dict_box = QGroupBox("ユーザーカスタム辞書登録 (独自タグ・Danbooru外タグの分類)")
        dict_layout = QVBoxLayout(dict_box)
        dict_layout.setSpacing(8)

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

        splitter.addWidget(dict_box)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        layout.addWidget(splitter)

    def load_data(self):
        # グループ名マッピング
        group_names = {gid: name for gid, name, _ in DEFAULT_TAG_GROUPS}

        # 順序リストの構築
        self.list_group_order.clear()
        for gid in self.config_mgr.tag_group_order:
            name = group_names.get(gid, gid)
            item = QListWidgetItem(f"{name} ({gid})")
            item.setData(Qt.UserRole, gid)
            self.list_group_order.addItem(item)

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
        if row > 0:
            item = self.list_group_order.takeItem(row)
            self.list_group_order.insertItem(row - 1, item)
            self.list_group_order.setCurrentRow(row - 1)
            self.changed.emit()

    def _move_group_down(self):
        row = self.list_group_order.currentRow()
        if 0 <= row < self.list_group_order.count() - 1:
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
            self.config_mgr.tag_group_order = DEFAULT_GROUP_ORDER
            self.config_mgr.custom_tag_groups = {}
            self.config_mgr.fixed_tag_count = 1
            self.load_data()
            self.spin_default_fixed.setValue(1)
            self.changed.emit()

    def get_group_order(self) -> List[str]:
        order = []
        for i in range(self.list_group_order.count()):
            item = self.list_group_order.item(i)
            order.append(item.data(Qt.UserRole))
        return order


class SettingsView(QWidget):
    settings_saved = Signal()

    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._init_ui()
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
        tabs.addTab(self.sort_settings_tab, "🏷️ タグ自動整列・辞書設定")

        main_layout.addWidget(tabs)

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
        self.sort_settings_tab.load_data()
        self._check_duplicates()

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
        self.config_mgr.always_delete_tags = self.editor_always.get_tags()
        self.config_mgr.check_before_delete_tags = self.editor_check.get_tags()
        self.config_mgr.fixed_tag_count = self.sort_settings_tab.spin_default_fixed.value()
        self.config_mgr.tag_group_order = self.sort_settings_tab.get_group_order()
        self.config_mgr.custom_tag_groups = self.sort_settings_tab.custom_groups_data
        self.config_mgr.save()
        self._check_duplicates()

        QMessageBox.information(self, "保存完了", "設定とタグリストを保存しました。")
        self.settings_saved.emit()
