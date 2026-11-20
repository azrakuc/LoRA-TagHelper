"""設定画面の「🏷️ タグ自動整列・自動削除設定」タブ（Issue #4 で settings_view から分離）。

先頭固定数・個別位置指定・重み記号の除去のオン／オフ・重み除去の誤削除から除外するタグを編集する。
JSON辞書・厳密モード・カテゴリ順・ユーザーカスタム辞書は「📚 辞書設定」タブ（dictionary_settings_view.py）にある（#29）。
"""

from typing import Dict, List

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
    QWidget,
)

from core.config_manager import ConfigManager
from core.tag_sorter import parse_fixed_tag_positions
from ui.style import LABEL_HINT, STATUS_ERROR, STATUS_OK, set_label_role, set_label_status
from ui.widgets.tag_list_editor import TagListEditor
from core.i18n import tr


class TagSortSettingsWidget(QWidget):
    changed = Signal()

    def __init__(self, config_mgr: ConfigManager, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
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
        self.btn_reset.setToolTip(tr("先頭固定タグ数と、タグの個別位置指定を、最初の状態に戻します。"))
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

        # 読み込み時の重み記号の除去のオン／オフ（初期値はオン）
        weight_box = QGroupBox(tr("重み記号の除去"))
        weight_layout = QVBoxLayout(weight_box)
        self.chk_strip_weights = QCheckBox(tr("読み込み時にタグの重み記号を自動で除去する"))
        self.chk_strip_weights.setChecked(self.config_mgr.strip_weights_on_load)
        self.chk_strip_weights.toggled.connect(self._on_strip_weights_toggled)
        weight_layout.addWidget(self.chk_strip_weights)
        weight_help = QLabel(
            tr("オンにすると、フォルダ読込時に (tag:1.2) や smile:1.2 のような重み記号を外して、普通のタグに直します"
               "（例: smile:1.2 → smile）。オフにすると、重み記号付きのタグはそのまま残ります。"
               "次に読み込むフォルダから反映されます。")
        )
        weight_help.setWordWrap(True)
        set_label_role(weight_help, LABEL_HINT)
        weight_layout.addWidget(weight_help)
        layout.addWidget(weight_box)

        # 重み除去の誤削除から除外するタグ（読み込み時の重み記号の除去で、誤って消されないようにする。
        # 問答無用の削除タグより優先する）
        self.protected_tag_editor = TagListEditor(
            tr("重み除去の誤削除から除外"),
            tr("フォルダ読込時に行う「重み記号の除去」（例: smile:1.2 → smile、(tag) → tag）で、"
               "誤って削除・変更されないタグを登録します。"
               "重み指定と見分けにくい :3 や 0:00 などの Danbooru タグが対象です。"
               "同じタグが「問答無用の削除タグ」にもあるときは、こちらを優先して削除しません。"),
        )
        self.protected_tag_editor.setMinimumHeight(220)
        self.protected_tag_editor.tags_changed.connect(self._on_protected_tags_edited)
        layout.addWidget(self.protected_tag_editor)

        layout.addStretch(1)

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
        self.protected_tag_editor.set_tags(self.config_mgr.protected_tags)
        self.chk_strip_weights.blockSignals(True)
        self.chk_strip_weights.setChecked(self.config_mgr.strip_weights_on_load)
        self.chk_strip_weights.blockSignals(False)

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

    def _on_protected_tags_edited(self):
        self.changed.emit()

    def _on_strip_weights_toggled(self, _checked: bool):
        self.changed.emit()

    def strip_weights_enabled(self) -> bool:
        return self.chk_strip_weights.isChecked()

    def get_protected_tags(self) -> List[str]:
        return self.protected_tag_editor.get_tags()

    def get_fixed_tag_positions(self) -> Dict[str, int]:
        return {
            tag: position + 1
            for tag, position in parse_fixed_tag_positions(
                self.txt_fixed_positions.toPlainText()
            ).items()
        }

    def _reset_to_default(self):
        confirm = QMessageBox.question(
            self,
            tr("デフォルト復元"),
            tr("先頭固定タグ数と、タグの個別位置指定をデフォルトに戻しますか？"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm == QMessageBox.Yes:
            self.config_mgr.fixed_tag_count = 1
            self.config_mgr.fixed_tag_positions = {}
            self.txt_fixed_positions.clear()
            self.spin_default_fixed.setValue(1)
            self.changed.emit()


__all__ = ["TagSortSettingsWidget"]
