from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QTextBrowser, QMessageBox, QGroupBox, QFrame, QSpinBox
)

from core.dataset import DatasetModel, ImageItem
from core.backup_manager import BackupManager
from core.config_manager import ConfigManager
from core.tag_sorter import TagSorter


class PreviewView(QWidget):
    save_completed = Signal()

    def __init__(
        self,
        dataset: DatasetModel,
        backup_mgr: BackupManager,
        config_mgr: Optional[ConfigManager] = None,
        parent=None
    ):
        super().__init__(parent)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.config_mgr = config_mgr
        self.modified_items: List[ImageItem] = []

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # 上部サマリー＆操作フレーム
        summary_frame = QFrame()
        summary_frame.setStyleSheet("background-color: #202026; border-radius: 8px; padding: 10px;")
        summary_layout = QVBoxLayout(summary_frame)
        summary_layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.lbl_summary = QLabel("変更対象画像数: 0 枚 | 削除タグ数: 0 個")
        self.lbl_summary.setStyleSheet("font-size: 15px; font-weight: bold; color: #60a5fa;")
        top_row.addWidget(self.lbl_summary)

        top_row.addStretch()

        self.btn_save = QPushButton("💾 確定して保存 (txtを更新)")
        self.btn_save.setObjectName("successBtn")
        self.btn_save.setStyleSheet("font-size: 14px; padding: 8px 24px;")
        self.btn_save.clicked.connect(self._on_save_clicked)
        top_row.addWidget(self.btn_save)
        summary_layout.addLayout(top_row)

        # オートソート操作行
        sort_row = QHBoxLayout()
        sort_row.setContentsMargins(0, 0, 0, 0)
        sort_row.setSpacing(8)

        lbl_sort_desc = QLabel("タグ整列:")
        lbl_sort_desc.setStyleSheet("font-weight: bold; color: #34d399;")
        sort_row.addWidget(lbl_sort_desc)

        lbl_fixed = QLabel("先頭固定タグ数:")
        lbl_fixed.setStyleSheet("color: #d4d4d8; font-size: 12px;")
        sort_row.addWidget(lbl_fixed)

        self.spin_fixed = QSpinBox()
        self.spin_fixed.setRange(0, 20)
        default_fixed = self.config_mgr.fixed_tag_count if self.config_mgr else 1
        self.spin_fixed.setValue(default_fixed)
        self.spin_fixed.setFixedWidth(60)
        self.spin_fixed.setToolTip("トリガーワードやキャラ名など、並べ替えない先頭タグの個数を指定します")
        sort_row.addWidget(self.spin_fixed)

        lbl_units = QLabel("個")
        lbl_units.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        sort_row.addWidget(lbl_units)

        sort_row.addSpacing(10)

        self.btn_auto_sort = QPushButton("🔀 タグを自動整列 (オートソート)")
        self.btn_auto_sort.setObjectName("primaryBtn")
        self.btn_auto_sort.setStyleSheet("font-size: 12px; padding: 6px 14px;")
        self.btn_auto_sort.setToolTip("設定されたルール (顔パーツ > 衣装 > ポーズ > 表情 > 風景 > その他) に従って並べ替えます")
        self.btn_auto_sort.clicked.connect(self._on_auto_sort_clicked)
        sort_row.addWidget(self.btn_auto_sort)

        sort_row.addStretch()
        summary_layout.addLayout(sort_row)

        main_layout.addWidget(summary_frame)

        # スプリッター（左：変更対象ファイル一覧、右：変更前後の差分詳細）
        splitter = QSplitter(Qt.Horizontal)

        # 左：変更対象ファイル一覧テーブル
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        lbl_files = QLabel("変更対象ファイル一覧")
        lbl_files.setStyleSheet("font-weight: bold; color: #e4e4e7;")
        left_layout.addWidget(lbl_files)

        self.table_files = QTableWidget()
        self.table_files.setColumnCount(3)
        self.table_files.setHorizontalHeaderLabels(["ファイル名", "元タグ数", "新タグ数"])
        self.table_files.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_files.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_files.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_files.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_files.setSelectionMode(QTableWidget.SingleSelection)
        self.table_files.itemSelectionChanged.connect(self._on_file_selected)
        left_layout.addWidget(self.table_files)

        splitter.addWidget(left_widget)

        # 右：差分プレビュー
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        lbl_diff_title = QLabel("キャプション差分 (Diff)")
        lbl_diff_title.setStyleSheet("font-weight: bold; color: #e4e4e7;")
        right_layout.addWidget(lbl_diff_title)

        self.browser_diff = QTextBrowser()
        self.browser_diff.setStyleSheet("font-family: Consolas, monospace; font-size: 13px; background-color: #141418;")
        right_layout.addWidget(self.browser_diff)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        main_layout.addWidget(splitter)

    def refresh_preview(self):
        """現在の変更状況を集計してプレビュー表示を更新"""
        self.modified_items = [
            item for item in self.dataset.items
            if item.is_modified
        ]

        total_deleted_tags = sum(
            len(item.original_tags) - len(item.current_tags)
            for item in self.modified_items
            if len(item.original_tags) > len(item.current_tags)
        )

        self.lbl_summary.setText(
            f"変更対象画像数: {len(self.modified_items)} 枚 | 削除タグ総数: {total_deleted_tags} 個"
        )
        self.btn_save.setEnabled(len(self.modified_items) > 0)

        # テーブル更新
        self.table_files.blockSignals(True)
        self.table_files.setRowCount(len(self.modified_items))

        for row, item in enumerate(self.modified_items):
            item_name = QTableWidgetItem(item.filename)
            item_orig = QTableWidgetItem(str(len(item.original_tags)))
            item_orig.setTextAlignment(Qt.AlignCenter)
            item_new = QTableWidgetItem(str(len(item.current_tags)))
            item_new.setTextAlignment(Qt.AlignCenter)

            self.table_files.setItem(row, 0, item_name)
            self.table_files.setItem(row, 1, item_orig)
            self.table_files.setItem(row, 2, item_new)

        self.table_files.blockSignals(False)

        if self.modified_items:
            self.table_files.selectRow(0)
        else:
            self.browser_diff.setHtml("<p style='color: #71717a;'>変更のある画像はありません。</p>")

    def _on_file_selected(self):
        selected_rows = self.table_files.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        item = self.modified_items[row]
        self._render_diff(item)

    def _render_diff(self, item: ImageItem):
        """変更前後のキャプション差分をHTMLハイライト表示"""
        orig_tags_set = set(item.original_tags)
        new_tags_set = set(item.current_tags)

        # 削除されたタグ
        deleted = [t for t in item.original_tags if t not in new_tags_set]
        # 追加されたタグ
        added = [t for t in item.current_tags if t not in orig_tags_set]

        html = f"""
        <div style="padding: 10px; line-height: 1.6;">
            <h3 style="color: #60a5fa; margin-bottom: 8px;">ファイル: {item.filename}</h3>
            
            <p><b style="color: #ef4444;">【変更前】</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 4px 8px; border-radius: 4px; display: block;">
        """

        # 変更前ハイライト（削除されるタグを赤背景・取り消し線に）
        orig_spans = []
        for t in item.original_tags:
            if t in deleted:
                orig_spans.append(f"<span style='background-color: #7f1d1d; color: #fca5a5; text-decoration: line-through; padding: 2px 4px; border-radius: 3px;'>{t}</span>")
            else:
                orig_spans.append(t)
        html += ", ".join(orig_spans)

        html += f"""
            </span></p>

            <p style="margin-top: 14px;"><b style="color: #10b981;">【変更後】</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 4px 8px; border-radius: 4px; display: block;">
        """

        # 変更後ハイライト（追加されたタグを緑背景に）
        new_spans = []
        for t in item.current_tags:
            if t in added:
                new_spans.append(f"<span style='background-color: #064e3b; color: #6ee7b7; padding: 2px 4px; border-radius: 3px;'>{t}</span>")
            else:
                new_spans.append(t)
        html += ", ".join(new_spans)

        html += f"""
            </span></p>

            <div style="margin-top: 16px; font-size: 11px; color: #a1a1aa;">
                <b>削除タグ:</b> {", ".join(deleted) if deleted else "なし"}<br/>
                <b>追加タグ:</b> {", ".join(added) if added else "なし"}
            </div>
        </div>
        """
        self.browser_diff.setHtml(html)

    def _on_save_clicked(self):
        """確定して保存 (要件15, 16)"""
        if not self.modified_items:
            QMessageBox.information(self, "保存対象なし", "変更されたキャプションはありません。")
            return

        confirm = QMessageBox.question(
            self,
            "保存の確定",
            f"{len(self.modified_items)} 件の txt ファイルを上書き保存します。\n"
            "※ 保存直前に元の txt ファイル群はバックアップフォルダへ安全に退避されます。\n\n"
            "保存を実行してよろしいですか？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes
        )
        if confirm != QMessageBox.Yes:
            return

        result = self.backup_mgr.save_changes(self.dataset)

        msg = f"保存が完了しました。\n\n・成功: {result.success_count} 件\n・失敗: {result.fail_count} 件\n"
        if result.backup_path:
            msg += f"\nバックアップ先:\n{result.backup_path}"

        if result.fail_count > 0:
            error_details = "\n".join([f"{f}: {err}" for f, err in result.failed_files[:5]])
            msg += f"\n\n失敗詳細:\n{error_details}"
            QMessageBox.warning(self, "保存完了 (一部失敗)", msg)
        else:
            QMessageBox.information(self, "保存完了", msg)

        self.refresh_preview()
        self.save_completed.emit()

    def _on_auto_sort_clicked(self):
        """指定されたルールでデータセット内の全画像のタグを自動整列 (オートソート)"""
        if not self.dataset.items:
            QMessageBox.information(self, "情報", "画像データセットが読み込まれていません。")
            return

        fixed_count = self.spin_fixed.value()
        group_order = self.config_mgr.tag_group_order if self.config_mgr else None
        custom_dict = self.config_mgr.get_custom_tag_dict() if self.config_mgr else None

        self.backup_mgr.push_undo_state(self.dataset)
        modified_count = TagSorter.sort_dataset(
            self.dataset,
            fixed_count=fixed_count,
            group_order=group_order,
            custom_dict=custom_dict
        )

        self.refresh_preview()
        if modified_count > 0:
            QMessageBox.information(
                self,
                "オートソート完了",
                f"{modified_count} 枚の画像のタグをルールに従って整列しました。\n"
                f"(先頭 {fixed_count} 個は固定、以降をグループ順に並べ替え)\n\n"
                "※ 差分プレビューで並び順を確認し、「確定して保存」で反映できます。\n"
                "※ Ctrl+Z で直前の状態に戻すことも可能です。"
            )
        else:
            QMessageBox.information(
                self,
                "ソート完了",
                "すべての画像が既に指定ルール通りに整列されていたため、順序の変更はありませんでした。"
            )

