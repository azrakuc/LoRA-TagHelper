from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFileDialog, QComboBox, QGroupBox, QFrame, QMessageBox,
    QProgressBar,
)

from core.dataset import DatasetModel
from core.config_manager import ConfigManager
from core.backup_manager import BackupManager
from ui.dialogs import warn_failed_txt_creations
from ui.workers import FunctionWorker, finished_thread_is_current, start_worker
from ui.style import LABEL_MUTED, set_label_role
from core.i18n import tr


def _throttled_progress(report_progress):
    """Forward progress only about every 1% (plus phase changes and the last step)."""
    last_progress = {"phase": None, "current": 0}

    def callback(phase, current, total):
        step = max(1, total // 100) if total > 0 else 1
        if (
            phase != last_progress["phase"]
            or current - last_progress["current"] >= step
            or current >= total
        ):
            report_progress(phase, current, total)
            last_progress["phase"] = phase
            last_progress["current"] = current

    return callback


def _load_dataset_folder(report_progress, dataset, backup_mgr, folder_path: Path):
    """Worker-thread body: back up existing txt, then load and create missing txt."""
    callback = _throttled_progress(report_progress)
    backup_path = backup_mgr.create_backup_before_empty_txt_creation(
        folder_path, progress_callback=callback
    )
    dataset.load(str(folder_path), create_missing_txt=True, progress_callback=callback)
    return backup_path


class DatasetView(QWidget):
    folder_loaded = Signal(str)       # folder_path
    start_cleaning_requested = Signal()
    loading_changed = Signal(bool)

    def __init__(self, dataset: DatasetModel, config_mgr: ConfigManager,
                 parent=None, backup_mgr: Optional[BackupManager] = None):
        super().__init__(parent)
        self.dataset = dataset
        self.config_mgr = config_mgr
        self.backup_mgr = backup_mgr or BackupManager()
        self.last_empty_txt_backup_path: Optional[Path] = None
        self._load_thread = None
        self._load_worker = None
        self._loading_folder_path = ""

        self.setAcceptDrops(True)
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        # ドロップエリア風のフォルダ選択パネル
        self.drop_frame = QFrame()
        self.drop_frame.setStyleSheet("""
            QFrame {
                background-color: #1a1a20;
                border: 2px dashed #3f3f46;
                border-radius: 12px;
                padding: 30px;
            }
            QFrame:hover {
                border-color: #3b82f6;
            }
        """)
        drop_layout = QVBoxLayout(self.drop_frame)
        drop_layout.setAlignment(Qt.AlignCenter)
        drop_layout.setSpacing(12)

        lbl_icon = QLabel("📁")
        lbl_icon.setStyleSheet("QLabel { font-size: 48px; }")
        lbl_icon.setAlignment(Qt.AlignCenter)
        drop_layout.addWidget(lbl_icon)

        lbl_prompt = QLabel(tr("LoRA学習用画像フォルダを選択してください\n(またはフォルダをここにドラッグ＆ドロップ)"))
        lbl_prompt.setStyleSheet("QLabel { font-size: 15px; font-weight: bold; color: #e4e4e7; }")
        lbl_prompt.setAlignment(Qt.AlignCenter)
        drop_layout.addWidget(lbl_prompt)

        btn_select = QPushButton(tr("📂 フォルダを選択..."))
        btn_select.setObjectName("primaryBtn")
        btn_select.setFixedWidth(200)
        btn_select.setStyleSheet("QPushButton { font-size: 14px; padding: 10px; }")
        btn_select.clicked.connect(self._select_folder)
        drop_layout.addWidget(btn_select, alignment=Qt.AlignCenter)

        main_layout.addWidget(self.drop_frame)

        # 最近開いたフォルダ
        recent_layout = QHBoxLayout()
        lbl_recent = QLabel(tr("最近開いたフォルダ:"))
        set_label_role(lbl_recent, LABEL_MUTED)
        recent_layout.addWidget(lbl_recent)

        self.combo_recent = QComboBox()
        self.combo_recent.setMinimumWidth(400)
        self.combo_recent.activated.connect(self._on_recent_selected)
        recent_layout.addWidget(self.combo_recent)

        self.btn_clear_recent = QPushButton(tr("履歴を消去"))
        self.btn_clear_recent.clicked.connect(self._clear_recent_folders)
        recent_layout.addWidget(self.btn_clear_recent)
        self._update_recent_combo()

        recent_layout.addStretch()
        main_layout.addLayout(recent_layout)

        # データセット概要グループ
        self.info_group = QGroupBox(tr("データセット概要"))
        info_layout = QVBoxLayout(self.info_group)
        info_layout.setSpacing(8)

        self.lbl_current_path = QLabel(tr("選択フォルダ: なし"))
        self.lbl_current_path.setStyleSheet("QLabel { color: #60a5fa; font-weight: bold; }")
        info_layout.addWidget(self.lbl_current_path)

        self.lbl_stats = QLabel(tr("画像総数: 0 枚 | キャプション(txt)あり: 0 枚 | txtなし: 0 枚"))
        self.lbl_stats.setStyleSheet("QLabel { font-size: 13px; color: #d4d4d8; }")
        info_layout.addWidget(self.lbl_stats)

        main_layout.addWidget(self.info_group)

        self.loading_progress_widget = QWidget()
        progress_layout = QVBoxLayout(self.loading_progress_widget)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        self.loading_progress_label = QLabel(tr("読み込み準備中..."))
        self.loading_progress_bar = QProgressBar()
        self.loading_progress_bar.setTextVisible(True)
        progress_layout.addWidget(self.loading_progress_label)
        progress_layout.addWidget(self.loading_progress_bar)
        self.loading_progress_widget.hide()
        main_layout.addWidget(self.loading_progress_widget)

        # 開始ボタン
        self.btn_start = QPushButton(tr("🚀 自動整理を実行して確認画面へ進む ▶"))
        self.btn_start.setObjectName("primaryBtn")
        self.btn_start.setEnabled(False)
        self.btn_start.setFixedHeight(45)
        self.btn_start.setStyleSheet("QPushButton { font-size: 15px; font-weight: bold; }")
        self.btn_start.clicked.connect(self.start_cleaning_requested.emit)
        main_layout.addWidget(self.btn_start)

        main_layout.addStretch()

    def _select_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("LoRA学習用画像フォルダを選択"))
        if folder:
            self.load_folder(folder)

    def _on_recent_selected(self, index: int):
        path_str = self.combo_recent.itemText(index)
        if path_str and Path(path_str).is_dir():
            self.load_folder(path_str)

    def _update_recent_combo(self):
        self.combo_recent.clear()
        self.combo_recent.addItem(tr("-- 履歴から選択 --"))
        for p in self.config_mgr.recent_folders:
            self.combo_recent.addItem(p)
        self.btn_clear_recent.setEnabled(bool(self.config_mgr.recent_folders))

    def _clear_recent_folders(self):
        if not self.config_mgr.recent_folders:
            return
        answer = QMessageBox.question(
            self,
            tr("最近フォルダー履歴を消去"),
            tr("最近開いたフォルダーの一覧をすべて消去しますか？"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.config_mgr.clear_recent_folders()
        self._update_recent_combo()

    def load_folder(self, folder_path: str):
        path = Path(folder_path)
        if not path.is_dir():
            return
        if self._load_thread and self._load_thread.isRunning():
            return

        self.lbl_stats.setToolTip("")
        self.last_empty_txt_backup_path = None
        self.loading_progress_label.setText(tr("読み込み準備中..."))
        self.loading_progress_bar.setRange(0, 0)
        self.loading_progress_widget.show()
        self.drop_frame.setEnabled(False)
        self.combo_recent.setEnabled(False)
        self.btn_clear_recent.setEnabled(False)
        self.btn_start.setEnabled(False)
        self.loading_changed.emit(True)

        self._loading_folder_path = str(path)
        self._load_worker = FunctionWorker(_load_dataset_folder, self.dataset, self.backup_mgr, path)
        self._load_thread = start_worker(
            self,
            self._load_worker,
            on_finished=self._on_load_worker_finished,
            on_progress=self._update_load_progress,
            on_thread_finished=self._clear_load_worker,
        )

    def _on_load_worker_finished(self, backup_path, error: str):
        self._on_folder_load_finished(self._loading_folder_path, backup_path, error)

    def _on_folder_load_finished(self, folder_path: str, backup_path, error: str):
        self.drop_frame.setEnabled(True)
        self.combo_recent.setEnabled(True)
        self.btn_clear_recent.setEnabled(bool(self.config_mgr.recent_folders))
        if error:
            self.btn_start.setEnabled(self.dataset.total_images > 0)
            self._hide_load_progress()
            self.loading_changed.emit(False)
            QMessageBox.critical(
                self,
                "データ読み込みエラー",
                "バックアップまたはデータ読み込みに失敗しました。\n"
                "空txtの作成はバックアップ完了後に行われます。\n\n"
                f"{error}",
            )
            return

        path = Path(folder_path)
        self.last_empty_txt_backup_path = backup_path
        self.config_mgr.add_recent_folder(str(path))
        self._update_recent_combo()

        # UI更新
        self.lbl_current_path.setText(tr("選択フォルダ: {path}", path=path))
        total = self.dataset.total_images
        with_txt = self.dataset.total_with_txt
        without_txt = total - with_txt
        self.lbl_stats.setText(
            tr("画像総数: {total} 枚 | txtあり: {with_txt} 枚 | txtなし: {without_txt} 枚 | 空txt新規作成: {created_txt_count} 枚", total=total, with_txt=with_txt, without_txt=without_txt, created_txt_count=self.dataset.created_txt_count)
        )
        if backup_path:
            self.lbl_stats.setToolTip(tr("空txt作成前のバックアップ:\n{backup_path}", backup_path=backup_path))
        self.btn_start.setEnabled(total > 0)
        self.folder_loaded.emit(str(path))
        # Keep the activity indicator visible while connected views finish
        # refreshing and the dataset summary is shown.
        self._hide_load_progress()
        self.loading_changed.emit(False)
        if self.dataset.failed_txt_creations:
            warn_failed_txt_creations(
                self, self.dataset.failed_txt_creations,
                note=tr("該当画像はタグコピペの適用先として使えません。"),
            )

    def _update_load_progress(self, phase: str, current: int, total: int):
        self.loading_progress_label.setText(tr(phase))
        if total > 0:
            self.loading_progress_bar.setRange(0, total)
            self.loading_progress_bar.setValue(current)
            self.loading_progress_bar.setFormat(f"%p% ({current}/{total})")
        else:
            self.loading_progress_bar.setRange(0, 0)

    def _hide_load_progress(self):
        self.loading_progress_widget.hide()

    def _clear_load_worker(self):
        if not finished_thread_is_current(self, self._load_thread):
            return  # 前の読み込みの後片付けが、次の読み込みの開始後に届いた場合は消さない
        self._load_thread = None
        self._load_worker = None

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(Path(url.toLocalFile()).is_dir() for url in urls):
                event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            local_path = Path(url.toLocalFile())
            if local_path.is_dir():
                self.load_folder(str(local_path))
                break
