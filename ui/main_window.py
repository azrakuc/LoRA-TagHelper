from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QTabWidget,
    QMessageBox, QStatusBar, QFileDialog, QInputDialog
)

from core.dataset import DatasetModel
from core.tag_cleaner import TagCleaner
from core.config_manager import ConfigManager
from core.history_manager import HistoryManager
from core.backup_manager import BackupManager

from ui.style import DARK_STYLE
from ui.views import (
    DatasetView,
    TagCheckView,
    PreviewView,
    HistoryView,
    SettingsView
)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LoRA-TagHelper - LoRAタグ整理・削除支援ツール")
        self.resize(1200, 850)
        self.setMinimumSize(950, 650)

        # コアマネージャーの初期化
        self.config_mgr = ConfigManager()
        self.dataset = DatasetModel()
        self.cleaner = TagCleaner(self.dataset)
        self.history_mgr = HistoryManager()
        self.backup_mgr = BackupManager()

        self._init_ui()
        self._init_menubar()
        self._update_status_bar()

    def _init_ui(self):
        central_widget = QWidget()
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(4, 4, 4, 4)

        self.tabs = QTabWidget()

        # 各画面ビューの作成
        self.dataset_view = DatasetView(self.dataset, self.config_mgr, parent=self)
        self.dataset_view.folder_loaded.connect(self._on_folder_loaded)
        self.dataset_view.start_cleaning_requested.connect(self.run_auto_clean)

        self.tag_check_view = TagCheckView(
            self.dataset, self.cleaner, self.backup_mgr, self.history_mgr, parent=self
        )
        self.tag_check_view.data_changed.connect(self._on_data_changed)

        self.preview_view = PreviewView(self.dataset, self.backup_mgr, self.config_mgr, parent=self)
        self.preview_view.save_completed.connect(self._on_save_completed)

        self.history_view = HistoryView(
            self.history_mgr,
            self.dataset,
            self.backup_mgr,
            parent=self,
        )
        self.history_view.restore_requested.connect(self._on_history_restore_requested)

        self.settings_view = SettingsView(self.config_mgr, parent=self)
        self.settings_view.settings_saved.connect(self._on_settings_saved)

        # タブへの登録
        self.tabs.addTab(self.dataset_view, "📂 1. データセット選択")
        self.tabs.addTab(self.tag_check_view, "🏷️ 2. タグ整理・削除前確認")
        self.tabs.addTab(self.preview_view, "📋 3. プレビュー & 保存")
        self.tabs.addTab(self.history_view, "📜 4. 削除履歴")
        self.tabs.addTab(self.settings_view, "⚙️ 5. 設定")

        self.tabs.currentChanged.connect(self._on_tab_changed)

        main_layout.addWidget(self.tabs)
        self.setCentralWidget(central_widget)

        # ステータスバー
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

    def _init_menubar(self):
        menubar = self.menuBar()

        # ファイルメニュー
        file_menu = menubar.addMenu("ファイル (&F)")

        act_open = QAction("📂 フォルダを開く...", self)
        act_open.setShortcut(QKeySequence.Open)
        act_open.triggered.connect(self._open_folder_dialog)
        file_menu.addAction(act_open)

        act_save = QAction("💾 プレビュー & 保存...", self)
        act_save.setShortcut(QKeySequence.Save)
        act_save.triggered.connect(lambda: self.tabs.setCurrentIndex(2))
        file_menu.addAction(act_save)

        file_menu.addSeparator()

        act_exit = QAction("終了 (&X)", self)
        act_exit.setShortcut(QKeySequence.Quit)
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        # 編集メニュー (Undo, 重複排除)
        edit_menu = menubar.addMenu("編集 (&E)")

        self.act_undo = QAction("↩️ 直前の変更を元に戻す (Undo)", self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        self.act_undo.triggered.connect(self._undo)
        edit_menu.addAction(self.act_undo)

        edit_menu.addSeparator()

        act_dedup_all = QAction("🔄 全画像の重複タグを整理", self)
        act_dedup_all.triggered.connect(self._deduplicate_all)
        edit_menu.addAction(act_dedup_all)

        # ツールメニュー (バックアップ復元)
        tools_menu = menubar.addMenu("ツール (&T)")

        act_restore = QAction("⏪ バックアップから元の状態を復元...", self)
        act_restore.triggered.connect(self._restore_backup_dialog)
        tools_menu.addAction(act_restore)

    def _open_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "LoRA学習用画像フォルダを選択")
        if folder:
            self.dataset_view.load_folder(folder)

    def _on_folder_loaded(self, folder_path: str):
        self.backup_mgr.clear_undo()
        self.cleaner.tag_summaries.clear()
        self.cleaner.always_removed_count = 0
        self.cleaner.strip_weighted_tags()
        self.tag_check_view.refresh_views()
        self.preview_view.reset_for_dataset()
        self.history_mgr.register_project(folder_path)
        self.history_view.refresh_history()
        self._update_status_bar()
        if self.config_mgr.ui_settings.get("auto_clean_on_load", True):
            self.run_auto_clean()

    def run_auto_clean(self):
        """要件6: 自動整理処理の実行"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            QMessageBox.information(self, "情報", "画像フォルダを読み込んでください。")
            return

        # Undo用スナップショットを積む
        self.backup_mgr.push_undo_state(self.dataset)

        # 自動整理実行（問答無用タグ削除 & 要チェックタグ集計）
        self.cleaner.auto_clean(
            self.config_mgr.always_delete_tags,
            self.config_mgr.check_before_delete_tags
        )

        # 画面更新 & 確認画面へタブ遷移
        self.tag_check_view.refresh_views()
        self.tabs.setCurrentIndex(1)
        self._update_status_bar()

        msg = f"自動整理が完了しました。\n・問答無用削除タグ: 計 {self.cleaner.always_removed_count} 件削除\n"
        msg += f"・要チェックタグ: {len(self.cleaner.tag_summaries)} 種類を検出"
        self.status_bar.showMessage(msg.replace("\n", " "), 6000)

    def _on_data_changed(self):
        self._update_status_bar()

    def _on_save_completed(self):
        self.tag_check_view.refresh_views()
        self.history_view.refresh_history()
        self._update_status_bar()

    def _on_history_restore_requested(self, folder_path: str, backup_path: str):
        project_path = Path(folder_path)
        if not project_path.is_dir():
            QMessageBox.warning(self, "プロジェクトが見つかりません", f"フォルダーが存在しません:\n{project_path}")
            return

        is_active_project = bool(
            self.dataset.folder_path
            and self.dataset.folder_path.resolve() == project_path.resolve()
        )
        target_dataset = self.dataset if is_active_project else DatasetModel(str(project_path))
        success_count, fail_count = self.backup_mgr.restore_from_backup(
            Path(backup_path),
            target_dataset,
        )
        if success_count == 0 and fail_count:
            QMessageBox.critical(
                self,
                "復元できませんでした",
                "選択した復元ポイントを読み込めません。内容と対象プロジェクトを確認してください。",
            )
            return

        if is_active_project:
            check_tags = [
                tag
                for tag in self.config_mgr.check_before_delete_tags
                if tag not in set(self.config_mgr.always_delete_tags)
            ]
            self.cleaner.always_removed_count = 0
            self.cleaner.update_summaries(check_tags)
            self.tag_check_view.refresh_views()
            self.preview_view.refresh_preview()
            self._update_status_bar()

        self.history_view.refresh_history()
        message = f"復元したtxt: {success_count}件"
        if fail_count:
            message += f"\n失敗: {fail_count}件"
        message += "\n復元直前の状態も新しい復元ポイントとして保存しました。"
        QMessageBox.information(self, "復元完了", message)

    def _on_settings_saved(self):
        self.preview_view.refresh_category_order()
        self.status_bar.showMessage("設定を保存しました。", 3000)

    def _on_tab_changed(self, index: int):
        if index == 1:
            self.tag_check_view.refresh_views()
        elif index == 2:
            self.preview_view.refresh_preview()
        elif index == 3:
            self.history_view.refresh_history()
        self._update_status_bar()

    def _undo(self):
        """直前の一括変更を元に戻す (要件17)"""
        if not self.backup_mgr.can_undo:
            QMessageBox.information(self, "Undo", "元に戻せる変更履歴がありません。")
            return

        success = self.backup_mgr.undo(self.dataset)
        if success:
            self.cleaner.update_summaries(self.config_mgr.check_before_delete_tags)
            self.tag_check_view.refresh_views()
            self.preview_view.refresh_preview()
            self._update_status_bar()
            self.status_bar.showMessage("直前の変更を元に戻しました (Undo)。", 4000)

    def _deduplicate_all(self):
        """全画像の重複タグを整理"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            return

        self.backup_mgr.push_undo_state(self.dataset)
        count = self.cleaner.deduplicate_dataset_tags()
        self.tag_check_view.refresh_views()
        self.preview_view.refresh_preview()
        self._update_status_bar()
        QMessageBox.information(self, "重複タグ整理", f"全画像から合計 {count} 個の重複タグを整理しました。")

    def _restore_backup_dialog(self):
        """要件16: バックアップから復元ダイアログ"""
        if not self.dataset.folder_path:
            QMessageBox.information(self, "情報", "まずデータセットフォルダを開いてください。")
            return

        backups = self.backup_mgr.list_backups(self.dataset.folder_path)
        if not backups:
            QMessageBox.information(self, "バックアップなし", "このフォルダには保存されたバックアップ履歴がありません。")
            return

        items = [p.name for p in backups]
        choice, ok = QInputDialog.getItem(
            self,
            "バックアップから復元",
            "復元するタイムスタンプを選択してください:\n(選択したバックアップ時点のtxtファイルに復元されます)",
            items,
            0,
            False
        )
        if ok and choice:
            target_backup = next(p for p in backups if p.name == choice)
            confirm = QMessageBox.warning(
                self,
                "復元の確認",
                f"バックアップ「{choice}」から元のキャプションを復元しますか？\n"
                "現在の変更内容は上書きされます。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if confirm == QMessageBox.Yes:
                succ, fail = self.backup_mgr.restore_from_backup(target_backup, self.dataset)
                self.cleaner.auto_clean(
                    self.config_mgr.always_delete_tags,
                    self.config_mgr.check_before_delete_tags
                )
                self.tag_check_view.refresh_views()
                self.preview_view.refresh_preview()
                self._update_status_bar()
                QMessageBox.information(
                    self,
                    "復元完了",
                    f"バックアップから復元しました。\n・復元成功: {succ} 件\n・失敗: {fail} 件"
                )

    def _update_status_bar(self):
        total = self.dataset.total_images
        with_txt = self.dataset.total_with_txt
        modified = sum(1 for item in self.dataset.items if item.is_modified)
        undo_available = "可" if self.backup_mgr.can_undo else "なし"

        status = f"画像数: {total} | txtあり: {with_txt} | 未保存変更: {modified} 件 | Undo履歴: {undo_available}"
        if self.dataset.folder_path:
            status = f"[{self.dataset.folder_path.name}] " + status
        self.status_bar.showMessage(status)
