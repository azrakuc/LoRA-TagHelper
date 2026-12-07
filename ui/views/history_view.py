from typing import Dict, List, Optional
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QSplitter, QTextBrowser, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QListWidget, QListWidgetItem, QMessageBox, QGroupBox
)

from core.history_manager import HistoryManager, HistoryRecord
from core.dataset import DatasetModel
from core.backup_manager import BACKUP_TIMESTAMP_FORMAT, BackupManager
from ui.style import LABEL_HINT, LABEL_SECTION_TITLE, mark_tag_list, set_label_role
from core.i18n import tr


# 絞り込みの入力欄は、打ち終わってこの時間が過ぎてから表示を作り直す（1 文字ごとに作り直すと、履歴が多いと入力が止まる）
FILTER_DELAY_MS = 250


class HistoryView(QWidget):
    restore_requested = Signal(str, str)

    def __init__(
        self,
        history_mgr: HistoryManager,
        dataset: DatasetModel,
        backup_mgr: BackupManager,
        parent=None,
    ):
        super().__init__(parent)
        self.history_mgr = history_mgr
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.current_records: List[HistoryRecord] = []
        self.current_project_path: Optional[str] = None
        self.current_restore_points: List[Path] = []
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DELAY_MS)
        self._filter_timer.timeout.connect(self._refresh_project_details)

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(8)

        root_splitter = QSplitter(Qt.Horizontal)

        project_box = QGroupBox(tr("プロジェクト"))
        project_layout = QVBoxLayout(project_box)
        self.list_projects = QListWidget()
        self.list_projects.itemSelectionChanged.connect(self._on_project_selected)
        project_layout.addWidget(self.list_projects)
        root_splitter.addWidget(project_box)

        detail_widget = QWidget()
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)

        self.lbl_project_title = QLabel(tr("プロジェクトを選択してください"))
        set_label_role(self.lbl_project_title, LABEL_SECTION_TITLE)
        self.lbl_project_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        detail_layout.addWidget(self.lbl_project_title)

        restore_box = QGroupBox(tr("復元ポイント"))
        restore_layout = QVBoxLayout(restore_box)
        restore_layout.setSpacing(6)
        self.table_restore_points = QTableWidget()
        self.table_restore_points.setColumnCount(2)
        self.table_restore_points.setHorizontalHeaderLabels([tr("保存日時"), tr("対象txt")])
        self.table_restore_points.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_restore_points.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_restore_points.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_restore_points.setSelectionMode(QTableWidget.SingleSelection)
        self.table_restore_points.itemSelectionChanged.connect(self._update_restore_button)
        restore_layout.addWidget(self.table_restore_points)

        restore_action_row = QHBoxLayout()
        self.lbl_restore_help = QLabel(tr("プロジェクトの実行時点を選択して復元します"))
        set_label_role(self.lbl_restore_help, LABEL_HINT)
        restore_action_row.addWidget(self.lbl_restore_help, stretch=1)
        self.btn_restore_point = QPushButton(tr("選択したポイントへ復元"))
        self.btn_restore_point.setObjectName("warningBtn")
        self.btn_restore_point.setEnabled(False)
        self.btn_restore_point.clicked.connect(self._restore_selected_point)
        restore_action_row.addWidget(self.btn_restore_point)
        restore_layout.addLayout(restore_action_row)
        detail_layout.addWidget(restore_box, stretch=2)

        # 履歴検索は選択中プロジェクト内に限定する。
        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel(tr("タグ:")))
        self.txt_search_tag = QLineEdit()
        self.txt_search_tag.setPlaceholderText(tr("削除タグを絞り込み"))
        self.txt_search_tag.textChanged.connect(self._filter_timer.start)
        filter_layout.addWidget(self.txt_search_tag)
        filter_layout.addWidget(QLabel(tr("ファイル:")))
        self.txt_search_file = QLineEdit()
        self.txt_search_file.setPlaceholderText(tr("ファイル名を絞り込み"))
        self.txt_search_file.textChanged.connect(self._filter_timer.start)
        filter_layout.addWidget(self.txt_search_file)
        btn_clear = QPushButton(tr("クリア"))
        btn_clear.clicked.connect(self._clear_filters)
        filter_layout.addWidget(btn_clear)
        btn_refresh = QPushButton(tr("更新"))
        btn_refresh.clicked.connect(self.refresh_history)
        filter_layout.addWidget(btn_refresh)
        detail_layout.addLayout(filter_layout)

        self.tabs = QTabWidget()

        # プロジェクト内の削除履歴
        tab1 = QWidget()
        tab1_layout = QVBoxLayout(tab1)
        tab1_layout.setContentsMargins(0, 4, 0, 0)

        splitter = QSplitter(Qt.Vertical)

        self.table_history = QTableWidget()
        mark_tag_list(self.table_history)
        self.table_history.setColumnCount(5)
        self.table_history.setHorizontalHeaderLabels([tr("日時"), tr("ファイル名"), tr("削除タグ"), tr("確認状態"), tr("削除前キャプション")])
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
        self.browser_detail.setStyleSheet("QTextBrowser { background-color: #141418; font-size: 12px; }")
        splitter.addWidget(self.browser_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        tab1_layout.addWidget(splitter)
        self.tabs.addTab(tab1, tr("削除履歴"))

        # プロジェクト内の削除タグ別集計
        tab2 = QWidget()
        tab2_layout = QVBoxLayout(tab2)
        tab2_layout.setContentsMargins(0, 4, 0, 0)

        self.tree_summary = QTreeWidget()
        mark_tag_list(self.tree_summary)
        self.tree_summary.setHeaderLabels([tr("タグ名 / ファイル名"), tr("確認状態"), tr("削除日時"), tr("削除前キャプション")])
        self.tree_summary.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree_summary.header().setSectionResizeMode(3, QHeaderView.Stretch)
        tab2_layout.addWidget(self.tree_summary)

        self.tabs.addTab(tab2, tr("タグ別まとめ"))

        detail_layout.addWidget(self.tabs, stretch=3)
        root_splitter.addWidget(detail_widget)
        root_splitter.setStretchFactor(0, 1)
        root_splitter.setStretchFactor(1, 4)
        root_splitter.setSizes([250, 850])
        main_layout.addWidget(root_splitter)

    def refresh_history(self):
        """Show history only for the folder currently selected in the dataset tab."""
        active_path = (
            str(self.dataset.folder_path.resolve())
            if self.dataset.folder_path and self.dataset.folder_path.is_dir()
            else None
        )
        ordered_paths = [active_path] if active_path else []
        self.list_projects.blockSignals(True)
        self.list_projects.clear()
        for path in ordered_paths:
            records = self.history_mgr.get_project_records(path)
            project_name = Path(path).name or path
            item = QListWidgetItem(tr("{project_name}  ({records_count}件)", project_name=project_name, records_count=len(records)))
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            self.list_projects.addItem(item)
        if active_path:
            # 選択のシグナルを止めたまま選ぶ（シグナルからも読み込むと、同じ読み込みが 2 回になる）
            self.list_projects.setCurrentRow(0)
        self.list_projects.blockSignals(False)

        if active_path:
            self._load_project_details(active_path)
        else:
            self.current_project_path = None
            self._clear_project_details()

    def _on_project_selected(self):
        item = self.list_projects.currentItem()
        if item:
            self._load_project_details(item.data(Qt.UserRole))

    def _load_project_details(self, folder_path: str):
        self._filter_timer.stop()  # 今の入力欄の内容で作り直すので、待っている更新は要らない
        self.current_project_path = folder_path
        all_records = self.history_mgr.get_project_records(folder_path)
        tag_query = self.txt_search_tag.text().strip()
        file_query = self.txt_search_file.text().strip()
        records = [
            record
            for record in all_records
            if (not tag_query or tag_query.casefold() in record.deleted_tag.casefold())
            and (not file_query or file_query.casefold() in record.filename.casefold())
        ]
        self.current_records = list(reversed(records))

        self.lbl_project_title.setText(
            tr("{folder_path}    |    削除記録 {all_records_count}件", folder_path=folder_path, all_records_count=len(all_records))
        )
        self._populate_history_table()
        self._populate_tag_summary(records)
        self._populate_restore_points(Path(folder_path))

    def _clear_project_details(self):
        self.lbl_project_title.setText(tr("プロジェクトを選択してください"))
        self.current_records = []
        self.table_history.setRowCount(0)
        self.tree_summary.clear()
        self.browser_detail.clear()
        self.table_restore_points.setRowCount(0)
        self.current_restore_points = []
        self.btn_restore_point.setEnabled(False)
        self.lbl_restore_help.setText(tr("このプロジェクトに復元ポイントはありません"))

    def _populate_history_table(self):
        self.table_history.blockSignals(True)
        self.table_history.setRowCount(len(self.current_records))

        for row, record in enumerate(self.current_records):
            item_date = QTableWidgetItem(record.timestamp)
            item_file = QTableWidgetItem(record.filename)
            item_tag = QTableWidgetItem(record.deleted_tag)
            item_status = QTableWidgetItem(tr("確認済") if record.is_checked else tr("未確認"))
            item_status.setForeground(Qt.green if record.is_checked else Qt.yellow)
            item_caption = QTableWidgetItem(record.before_caption)
            for column, item in enumerate((item_date, item_file, item_tag, item_status, item_caption)):
                self.table_history.setItem(row, column, item)

        self.table_history.blockSignals(False)
        if self.current_records:
            self.table_history.selectRow(0)
        else:
            self.browser_detail.clear()

    def _populate_tag_summary(self, records: List[HistoryRecord]):
        """絞り込み済みの records（古い順）を、削除したタグごとにまとめて出す。

        タグは最初に削除した順、タグの中は古い順（``get_deleted_tags_summary`` を絞り込んだ結果と同じ並び）。
        """
        self.tree_summary.clear()
        grouped: Dict[str, List[HistoryRecord]] = {}
        for record in records:
            grouped.setdefault(record.deleted_tag, []).append(record)
        for tag, matching_records in grouped.items():
            tag_item = QTreeWidgetItem([tr("{tag} ({matching_records_count}件)", tag=tag, matching_records_count=len(matching_records)), "", "", ""])
            tag_item.setExpanded(True)
            for record in matching_records:
                child = QTreeWidgetItem(
                    [
                        record.filename,
                        tr("確認済") if record.is_checked else tr("未確認"),
                        record.timestamp,
                        record.before_caption,
                    ]
                )
                child.setForeground(1, Qt.green if record.is_checked else Qt.yellow)
                tag_item.addChild(child)
            self.tree_summary.addTopLevelItem(tag_item)

    def _populate_restore_points(self, folder_path: Path):
        self.current_restore_points = self.backup_mgr.list_backups(folder_path)
        self.table_restore_points.blockSignals(True)
        self.table_restore_points.setRowCount(len(self.current_restore_points))
        for row, backup_path in enumerate(self.current_restore_points):
            display_time = backup_path.name
            try:
                timestamp = datetime.strptime(backup_path.name, BACKUP_TIMESTAMP_FORMAT)
                display_time = timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            except ValueError:
                pass
            time_item = QTableWidgetItem(display_time)
            time_item.setData(Qt.UserRole, str(backup_path))
            file_count = len(list(backup_path.glob("*.txt")))
            self.table_restore_points.setItem(row, 0, time_item)
            self.table_restore_points.setItem(row, 1, QTableWidgetItem(tr("{file_count}件", file_count=file_count)))
        self.table_restore_points.blockSignals(False)

        if self.current_restore_points:
            self.table_restore_points.selectRow(0)
            self.lbl_restore_help.setText(
                tr("{current_restore_points_count}個の復元ポイント。復元前の状態も新しいポイントとして保存します。", current_restore_points_count=len(self.current_restore_points))
            )
        else:
            self.lbl_restore_help.setText(tr("このプロジェクトに復元ポイントはありません"))
        self._update_restore_button()

    def _update_restore_button(self):
        has_selection = bool(self.table_restore_points.selectionModel().selectedRows())
        self.btn_restore_point.setEnabled(has_selection and bool(self.current_project_path))

    def _restore_selected_point(self):
        selected_rows = self.table_restore_points.selectionModel().selectedRows()
        if not selected_rows or not self.current_project_path:
            return
        row = selected_rows[0].row()
        backup_path = self.current_restore_points[row]
        answer = QMessageBox.question(
            self,
            tr("復元の確認"),
            tr("プロジェクト内のtxtを選択した復元ポイントへ戻します。\n\nプロジェクト: {current_project_path}\n復元ポイント: {name}\n\n現在のtxt状態も別の復元ポイントとして保存します。続行しますか？", current_project_path=self.current_project_path, name=backup_path.name),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.restore_requested.emit(self.current_project_path, str(backup_path))
            # 復元の前の状態が新しい復元ポイントとして増えるので、表示を更新する
            # （別のプロジェクトの復元では、開いているデータセットの変更通知は出ない）
            self.refresh_history()

    def apply_dataset_change(self, change):
        """データセットの変更を表示に反映する（削除の記録・復元ポイントが増えている場合がある）。"""
        self.refresh_history()

    def _refresh_project_details(self):
        if self.current_project_path:
            self._load_project_details(self.current_project_path)

    def _clear_filters(self):
        self.txt_search_tag.clear()
        self.txt_search_file.clear()
        self._refresh_project_details()  # すぐに作り直す（入力欄の変化で始まった待ちは、ここで止まる）

    def _on_row_selected(self):
        selected_rows = self.table_history.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        record = self.current_records[row]

        # 見出しの語だけを訳す（HTML は翻訳ファイルに入れない）
        state = tr("確認済") if record.is_checked else tr("未確認")
        html = f"""
        <div style="line-height: 1.5;">
            <b>{tr("日時:")}</b> {record.timestamp} &nbsp;|&nbsp; <b>{tr("ファイル:")}</b> {record.filename} &nbsp;|&nbsp; <b>{tr("削除タグ:")}</b> <span style="color: #ef4444; font-weight: bold;">{record.deleted_tag}</span> &nbsp;|&nbsp; <b>{tr("状態:")}</b> {state}<br/>
            <b>{tr("削除前キャプション:")}</b><br/>
            <span style="color: #d4d4d8; background-color: #27272a; padding: 2px 6px; border-radius: 4px;">{record.before_caption}</span><br/>
            <b style="margin-top: 4px; display: inline-block;">{tr("削除後キャプション:")}</b><br/>
            <span style="color: #6ee7b7; background-color: #27272a; padding: 2px 6px; border-radius: 4px;">{record.after_caption}</span>
        </div>
        """
        self.browser_detail.setHtml(html)
