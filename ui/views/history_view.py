from typing import Optional, List
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QSplitter, QTextBrowser, QTabWidget, QTreeWidget, QTreeWidgetItem
)

from core.history_manager import HistoryManager, HistoryRecord
from core.dataset import DatasetModel


class HistoryView(QWidget):
    def __init__(self, history_mgr: HistoryManager, dataset: DatasetModel, parent=None):
        super().__init__(parent)
        self.history_mgr = history_mgr
        self.dataset = dataset
        self.current_records: List[HistoryRecord] = []

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # 検索・絞り込みフィルターバー
        filter_layout = QHBoxLayout()

        lbl_filter_tag = QLabel("タグ検索:")
        filter_layout.addWidget(lbl_filter_tag)

        self.txt_search_tag = QLineEdit()
        self.txt_search_tag.setPlaceholderText("削除タグ名で絞り込み...")
        self.txt_search_tag.textChanged.connect(self.refresh_history)
        filter_layout.addWidget(self.txt_search_tag)

        lbl_filter_file = QLabel("ファイル名:")
        filter_layout.addWidget(lbl_filter_file)

        self.txt_search_file = QLineEdit()
        self.txt_search_file.setPlaceholderText("画像ファイル名で絞り込み...")
        self.txt_search_file.textChanged.connect(self.refresh_history)
        filter_layout.addWidget(self.txt_search_file)

        btn_clear = QPushButton("クリア")
        btn_clear.clicked.connect(self._clear_filters)
        filter_layout.addWidget(btn_clear)

        btn_refresh = QPushButton("🔄 更新")
        btn_refresh.clicked.connect(self.refresh_history)
        filter_layout.addWidget(btn_refresh)

        main_layout.addLayout(filter_layout)

        # タブ（「履歴一覧」と「削除タグ別まとめ (要件13)」）
        tabs = QTabWidget()

        # ---- タブ1: 履歴一覧テーブル ----
        tab1 = QWidget()
        tab1_layout = QVBoxLayout(tab1)
        tab1_layout.setContentsMargins(0, 8, 0, 0)

        splitter = QSplitter(Qt.Vertical)

        self.table_history = QTableWidget()
        self.table_history.setColumnCount(5)
        self.table_history.setHorizontalHeaderLabels(["日時", "ファイル名", "削除タグ", "確認状態", "削除前キャプション"])
        self.table_history.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table_history.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_history.setSelectionMode(QTableWidget.SingleSelection)
        self.table_history.itemSelectionChanged.connect(self._on_row_selected)
        splitter.addWidget(self.table_history)

        # 下部詳細表示
        self.browser_detail = QTextBrowser()
        self.browser_detail.setMaximumHeight(150)
        self.browser_detail.setStyleSheet("background-color: #141418; font-size: 12px;")
        splitter.addWidget(self.browser_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        tab1_layout.addWidget(splitter)
        tabs.addTab(tab1, "📋 履歴一覧")

        # ---- タブ2: 削除タグ別まとめ（要件13: 削除後の確認） ----
        tab2 = QWidget()
        tab2_layout = QVBoxLayout(tab2)
        tab2_layout.setContentsMargins(0, 8, 0, 0)

        self.tree_summary = QTreeWidget()
        self.tree_summary.setHeaderLabels(["タグ名 / ファイル名", "確認状態", "削除日時", "削除前キャプション"])
        self.tree_summary.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(3, QHeaderView.Stretch)
        tab2_layout.addWidget(self.tree_summary)

        tabs.addTab(tab2, "🏷️ 削除タグ別まとめ (要件13)")

        main_layout.addWidget(tabs)

    def refresh_history(self):
        """現在のフィルター条件で履歴を読み込み直して表示"""
        folder_str = str(self.dataset.folder_path) if self.dataset.folder_path else None
        tag_query = self.txt_search_tag.text().strip()
        file_query = self.txt_search_file.text().strip()

        # データセットフォルダで絞り込み（該当なしの場合は全体）
        records = self.history_mgr.filter_records(
            folder_path=folder_str,
            tag_query=tag_query,
            file_query=file_query
        )
        self.current_records = list(reversed(records))  # 新しい順

        # テーブル更新
        self.table_history.blockSignals(True)
        self.table_history.setRowCount(len(self.current_records))

        for row, r in enumerate(self.current_records):
            item_date = QTableWidgetItem(r.timestamp)
            item_file = QTableWidgetItem(r.filename)
            item_tag = QTableWidgetItem(r.deleted_tag)
            item_status = QTableWidgetItem("確認済" if r.is_checked else "未確認")
            if r.is_checked:
                item_status.setForeground(Qt.green)
            else:
                item_status.setForeground(Qt.yellow)
            item_caption = QTableWidgetItem(r.before_caption)

            self.table_history.setItem(row, 0, item_date)
            self.table_history.setItem(row, 1, item_file)
            self.table_history.setItem(row, 2, item_tag)
            self.table_history.setItem(row, 3, item_status)
            self.table_history.setItem(row, 4, item_caption)

        self.table_history.blockSignals(False)

        # ツリー更新（要件13: 削除後の確認）
        self.tree_summary.clear()
        grouped = self.history_mgr.get_deleted_tags_summary(folder_path=folder_str)

        for tag, tag_records in grouped.items():
            if tag_query and tag_query.lower() not in tag.lower():
                continue

            tag_item = QTreeWidgetItem([f"🏷️ {tag} ({len(tag_records)} 件)", "", "", ""])
            tag_item.setExpanded(True)
            for r in tag_records:
                if file_query and file_query.lower() not in r.filename.lower():
                    continue
                child = QTreeWidgetItem([
                    r.filename,
                    "確認済" if r.is_checked else "未確認",
                    r.timestamp,
                    r.before_caption
                ])
                if r.is_checked:
                    child.setForeground(1, Qt.green)
                else:
                    child.setForeground(1, Qt.yellow)
                tag_item.addChild(child)

            if tag_item.childCount() > 0:
                self.tree_summary.addTopLevelItem(tag_item)

    def _clear_filters(self):
        self.txt_search_tag.clear()
        self.txt_search_file.clear()
        self.refresh_history()

    def _on_row_selected(self):
        selected_rows = self.table_history.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        r = self.current_records[row]

        html = f"""
        <div style="line-height: 1.5;">
            <b>日時:</b> {r.timestamp} &nbsp;|&nbsp; <b>ファイル:</b> {r.filename} &nbsp;|&nbsp; <b>削除タグ:</b> <span style="color: #ef4444; font-weight: bold;">{r.deleted_tag}</span> &nbsp;|&nbsp; <b>状態:</b> {"確認済" if r.is_checked else "未確認"}<br/>
            <b>削除前キャプション:</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 2px 6px; border-radius: 4px;">{r.before_caption}</span><br/>
            <b style="margin-top: 4px; display: inline-block;">削除後キャプション:</b><br/>
            <span style="color: #6ee7b7; background-color: #27272a; padding: 2px 6px; border-radius: 4px;">{r.after_caption}</span>
        </div>
        """
        self.browser_detail.setHtml(html)
