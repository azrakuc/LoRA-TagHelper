import time
from pathlib import Path

from PySide6.QtCore import Qt, QEventLoop, QProcess
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QTabWidget,
    QMessageBox, QStatusBar, QFileDialog, QInputDialog, QProgressDialog
)

from core.dataset import DatasetModel
from core.tag_cleaner import TagCleaner
from core.config_manager import ConfigManager
from core.history_manager import HistoryManager
from core.backup_manager import BackupManager, PHASE_BACKUP
from core.undo_stack import UndoStack
from ui.dataset_events import Change, DatasetEvents
from core.tag_suggester import TagSuggester
from ui.views.tag_set_equalizer_view import TagSetEqualizerView
from ui.views.tag_cleansing_view import TagCleansingView
from ui.dialogs import (
    confirm_with_unsaved_changes,
    inform_dataset_not_loaded,
    warn_failed_txt_creations,
)
from ui.workers import FunctionWorker, finished_thread_is_current, start_worker
from core.ai_assist import AIAssistService, migrate_legacy_settings

from ui.views import (
    DatasetView,
    TagCheckView,
    PreviewView,
    HistoryView,
    SettingsView
)


def _save_dataset(report_progress, backup_manager, dataset):
    """Worker-thread body of the txt save."""
    return backup_manager.save_changes(dataset, progress_callback=report_progress)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LoRA-TagHelper - LoRAタグ整理・削除支援ツール")
        self.resize(1200, 850)
        self.setMinimumSize(950, 650)

        # コアマネージャーの初期化
        self.config_mgr = ConfigManager()
        # 廃止した「AIチェック」の設定（平文のAPIキーなど）を AIタグ補完へ移す
        self._ai_migration_messages = migrate_legacy_settings(self.config_mgr.config)
        if self._ai_migration_messages:
            self.config_mgr.save()
        self.ai_service = AIAssistService(self.config_mgr)
        self.tag_suggester = TagSuggester(
            csv_path=self.config_mgr.autocomplete_csv_path or None,
            dictionary_path=self.config_mgr.tag_dictionary_path or None,
        )
        self.dataset = DatasetModel()
        self.cleaner = TagCleaner(self.dataset)
        self.history_mgr = HistoryManager()
        self.backup_mgr = BackupManager()
        self.undo_stack = UndoStack()
        self._save_thread = None
        self._save_worker = None
        self._save_progress_dialog = None
        self._save_backup_count = 0

        self._init_ui()
        self._init_menubar()
        self._update_status_bar()
        if self._ai_migration_messages:
            self.status_bar.showMessage(" ".join(self._ai_migration_messages), 10000)

    def _init_ui(self):
        central_widget = QWidget()
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(4, 4, 4, 4)

        self.tabs = QTabWidget()

        # 各画面ビューの作成
        self.dataset_view = DatasetView(
            self.dataset, self.config_mgr, parent=self, backup_mgr=self.backup_mgr
        )
        self.dataset_view.folder_loaded.connect(self._on_folder_loaded)
        self.dataset_view.loading_changed.connect(self._on_dataset_loading_changed)
        self.dataset_view.start_cleaning_requested.connect(self.run_auto_clean)

        self.tag_check_view = TagCheckView(
            self.dataset, self.cleaner, self.undo_stack, self.history_mgr, parent=self
        )
        self.tag_check_view.txt_add_tag.set_suggester(self.tag_suggester)
        self.tag_check_view.data_changed.connect(self._on_tag_check_data_changed)

        self.preview_view = PreviewView(self.dataset, self.undo_stack, self.config_mgr, parent=self)
        self.preview_view.data_changed.connect(self._on_preview_data_changed)
        self.preview_view.dictionary_saved.connect(self._on_preview_dictionary_saved)
        self.preview_view.save_requested.connect(self._request_save)

        self.tag_set_equalizer_view = TagSetEqualizerView(
            self.dataset, self.undo_stack, self.config_mgr, parent=self
        )
        self.tag_set_equalizer_view.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.data_changed.connect(self._on_equalizer_data_changed)
        self.tag_set_equalizer_view.save_requested.connect(self._request_save)
        self.tag_set_equalizer_view.external_editor_requested.connect(self._launch_external_editor)
        self.tag_set_equalizer_view.reload_requested.connect(self._reload_dataset_from_disk)
        self.tag_set_equalizer_view.btn_open_external_editor.setEnabled(
            bool(self.config_mgr.external_editor_path)
        )

        self.history_view = HistoryView(
            self.history_mgr,
            self.dataset,
            self.backup_mgr,
            parent=self,
        )
        self.history_view.restore_requested.connect(self._on_history_restore_requested)

        self.tag_cleansing_view = TagCleansingView(
            self.dataset, self.undo_stack, self.config_mgr, self.tag_suggester, parent=self,
            ai_service=self.ai_service,
        )
        self.tag_cleansing_view.data_changed.connect(self._on_cleansing_data_changed)
        self.tag_cleansing_view.save_requested.connect(self._request_save)
        self.tag_cleansing_view.dictionary_saved.connect(self._on_cleansing_dictionary_saved)

        self.settings_view = SettingsView(self.config_mgr, parent=self, ai_service=self.ai_service)
        self.settings_view.set_suggester(self.tag_suggester)
        self.settings_view.settings_saved.connect(self._on_settings_saved)
        self.settings_view.dictionary_updated.connect(self._on_settings_dictionary_updated)

        # タブへの登録
        self.tabs.addTab(self.dataset_view, "📂 1. データセット選択")
        self.tabs.addTab(self.tag_check_view, "🏷️ 2. タグ整理・削除前確認")
        self.tabs.addTab(self.preview_view, "📋 3. タグソート・保存")
        self.tabs.addTab(self.tag_set_equalizer_view, "🔁 4. タグコピペ・保存")
        self.tabs.addTab(self.history_view, "📜 5. 削除履歴")
        self.tabs.addTab(self.tag_cleansing_view, "🧹 6. タグクレンジング")
        self.tabs.addTab(self.settings_view, "⚙️ 7. 設定")

        # データセットの変更通知（Issue #3）。表示中のタブはすぐ、それ以外は表示されたときに更新する
        self.events = DatasetEvents(is_active=lambda view: self.tabs.currentWidget() is view, parent=self)
        for view in (self.tag_check_view, self.preview_view, self.tag_set_equalizer_view,
                     self.history_view, self.tag_cleansing_view):
            self.events.register(view)
        self.events.changed.connect(self._on_dataset_event)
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

        act_save = QAction("💾 タグソート・保存...", self)
        act_save.setShortcut(QKeySequence.Save)
        act_save.triggered.connect(lambda: self.tabs.setCurrentWidget(self.preview_view))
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

    def _on_dataset_loading_changed(self, loading: bool):
        for index in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(index, not loading)
        self.menuBar().setEnabled(not loading)

    # ---------------- 画面更新の共通処理 ----------------

    def _rebuild_check_summaries(self, reset_removed_count: bool = False):
        """要チェックタグ集計を現在のタグ状態から作り直す（問答無用タグは除外）。"""
        if reset_removed_count:
            self.cleaner.always_removed_count = 0
        self.cleaner.update_summaries(self.config_mgr.effective_check_tags())

    def _on_dataset_event(self, change):
        """どの変更のあとも、ステータスバー（未保存の件数・Undo の有無）を更新する。"""
        self._update_status_bar()

    def _on_folder_loaded(self, folder_path: str):
        self.undo_stack.clear()
        self.cleaner.tag_summaries.clear()
        self.cleaner.always_removed_count = 0
        self.cleaner.strip_weighted_tags()
        self.history_mgr.register_project(folder_path)
        self.events.notify(Change.LOADED, clear_copy=True)
        if self.dataset_view.last_empty_txt_backup_path:
            self.status_bar.showMessage(
                f"空txt作成前のバックアップを作成しました: "
                f"{self.dataset_view.last_empty_txt_backup_path}",
                8000,
            )
        if self.config_mgr.ui_settings.get("auto_clean_on_load", True):
            self.run_auto_clean()

    def run_auto_clean(self):
        """要件6: 自動整理処理の実行"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            QMessageBox.information(self, "情報", "画像フォルダを読み込んでください。")
            return

        # 自動整理実行（問答無用タグ削除 & 要チェックタグ集計）。タグが変わったときだけ Undo に積む
        with self.undo_stack.record(self.dataset):
            self.cleaner.auto_clean(
                self.config_mgr.always_delete_tags,
                self.config_mgr.check_before_delete_tags
            )

        # 変更を通知してから確認画面へ移る（タグ整理タブは表示されたときに更新される）
        self.events.notify(Change.TAGS)
        self.tabs.setCurrentWidget(self.tag_check_view)

        msg = f"自動整理が完了しました。\n・問答無用削除タグ: 計 {self.cleaner.always_removed_count} 件削除\n"
        msg += f"・要チェックタグ: {len(self.cleaner.tag_summaries)} 種類を検出"
        self.status_bar.showMessage(msg.replace("\n", " "), 6000)

    def _on_tag_check_data_changed(self):
        self.events.notify(Change.TAGS, source=self.tag_check_view)

    def _on_preview_data_changed(self):
        self.events.notify(Change.TAGS, source=self.preview_view)

    def _on_preview_dictionary_saved(self):
        self.events.notify(Change.DICTIONARY, source=self.preview_view)

    def _request_save(self):
        if self._save_thread is not None:
            return
        modified_count = self.dataset.total_modified
        if not modified_count:
            QMessageBox.information(self, "保存対象なし", "変更されたキャプションはありません。")
            return

        confirm = QMessageBox.question(
            self,
            "txt保存の確認",
            f"変更された {modified_count} 件の txt ファイルを保存します。\n"
            "保存前に、既存の txt をバックアップします。\n\n"
            "保存を実行してよろしいですか？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if confirm != QMessageBox.Yes:
            return

        backup_count = sum(
            item.has_txt and item.txt_path.exists() for item in self.dataset.items
        )
        self._save_backup_count = backup_count
        total_steps = max(1, backup_count + modified_count)
        progress = QProgressDialog("保存準備中…", "", 0, total_steps, self)
        progress.setWindowTitle("txt保存中")
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setWindowModality(Qt.WindowModal)
        progress.show()
        self.tabs.setEnabled(False)
        self._save_progress_dialog = progress

        self._save_worker = FunctionWorker(_save_dataset, self.backup_mgr, self.dataset)
        self._save_thread = start_worker(
            self,
            self._save_worker,
            on_finished=self._finish_save,
            on_progress=self._update_save_progress,
            on_thread_finished=self._clear_save_worker,
        )

    def _update_save_progress(self, phase: str, current: int, phase_total: int):
        progress = self._save_progress_dialog
        if progress is None:
            return
        done = current if phase == PHASE_BACKUP else self._save_backup_count + current
        progress.setLabelText(f"{phase}中… {current} / {phase_total}")
        progress.setValue(min(done, progress.maximum()))

    def _finish_save(self, result, error: str):
        progress = self._save_progress_dialog
        if progress:
            progress.setValue(progress.maximum())
            progress.close()
        self._save_progress_dialog = None
        self.tabs.setEnabled(True)
        if error:
            QMessageBox.critical(self, "保存エラー", f"txtの保存中にエラーが発生しました:\n{error}")
            return

        message = (
            f"保存が完了しました。\n\n・成功: {result.success_count} 件\n"
            f"・失敗: {result.fail_count} 件\n"
        )
        if result.backup_path:
            message += f"\nバックアップ先:\n{result.backup_path}"
        if result.fail_count:
            details = "\n".join(
                f"{filename}: {reason}" for filename, reason in result.failed_files[:5]
            )
            message += f"\n\n失敗詳細:\n{details}"
            QMessageBox.warning(self, "保存完了 (一部失敗)", message)
        else:
            QMessageBox.information(self, "保存完了", message)
        # 保存に失敗した画像があれば、タグコピペの貼り付け印は残す
        self.events.notify(Change.SAVED, clear_copy=True, all_saved=result.fail_count == 0)

    def _clear_save_worker(self):
        if not finished_thread_is_current(self, self._save_thread):
            return  # 前の保存の後片付けが、次の保存の開始後に届いた場合は消さない
        self._save_thread = None
        self._save_worker = None

    def _on_equalizer_data_changed(self, changed_count: int, skipped_count: int):
        if changed_count:
            # 発信元のタグコピペタブは自身で表示を更新済み（貼り付け印などを保つ）
            self.events.notify(Change.TAGS, source=self.tag_set_equalizer_view)
        else:
            self._update_status_bar()

    def _on_cleansing_data_changed(self):
        self._rebuild_check_summaries()
        self.events.notify(Change.TAGS, source=self.tag_cleansing_view)

    def _launch_external_editor(self):
        if not self.dataset.folder_path or not self.dataset.folder_path.is_dir():
            inform_dataset_not_loaded(self)
            return
        editor_path = Path(self.config_mgr.external_editor_path)
        if not editor_path.is_file():
            QMessageBox.warning(
                self, "エディタが見つかりません",
                "設定画面で外部編集エディタの実行ファイルを指定してください。",
            )
            return

        dirty_count = self.dataset.total_modified
        if dirty_count and not confirm_with_unsaved_changes(
            self, "未保存の変更があります", dirty_count,
            "外部エディタにはディスク上のファイルが読み込まれます。起動しますか？",
        ):
            return

        started, _process_id = QProcess.startDetached(
            str(editor_path),
            [str(self.dataset.folder_path)],
            str(self.dataset.folder_path),
        )
        if not started:
            QMessageBox.critical(
                self, "起動エラー",
                f"外部エディタを起動できませんでした。\n{editor_path}",
            )

    def _reload_dataset_from_disk(self):
        folder = self.dataset.folder_path
        if not folder or not folder.is_dir():
            inform_dataset_not_loaded(self)
            return

        dirty_count = self.dataset.total_modified
        if dirty_count and not confirm_with_unsaved_changes(
            self, "未保存の変更を破棄しますか？", dirty_count,
            "再読み込みすると、これらの変更を破棄してディスク上の最新ファイルを読み込みます。\n"
            "続行しますか？",
        ):
            return

        try:
            creation_backup = self.backup_mgr.create_backup_before_empty_txt_creation(folder)
        except OSError as error:
            QMessageBox.critical(
                self,
                "txtバックアップエラー",
                "既存txtのバックアップに失敗したため、再読み込みを中止しました。\n\n"
                f"{error}",
            )
            return

        self.undo_stack.clear()
        self.dataset.load(str(folder), create_missing_txt=True)
        self.cleaner.tag_summaries.clear()
        self._rebuild_check_summaries(reset_removed_count=True)
        self.events.notify(Change.LOADED, clear_copy=True)
        message = f"ディスクから最新のキャプションを {len(self.dataset.items)} 枚分読み込みました。"
        if self.dataset.created_txt_count:
            message += f" 空txtを {self.dataset.created_txt_count} 件作成しました。"
        if creation_backup:
            message += f" 作成前バックアップ: {creation_backup.name}"
        self.status_bar.showMessage(message, 5000)
        if self.dataset.failed_txt_creations:
            warn_failed_txt_creations(self, self.dataset.failed_txt_creations)

    def _restore_from_backup(self, backup_dir: Path, dataset: DatasetModel):
        """バックアップから txt を戻す。開いているデータセットを読み込み直したときは Undo 履歴を消す。

        restore_from_backup は、復元したときだけ dataset.load() で items を作り直す
        （バックアップが不正なときは何もしない）。別のプロジェクトの復元では、
        開いているデータセットの Undo 履歴は残す。
        """
        items_before = dataset.items
        result = self.backup_mgr.restore_from_backup(backup_dir, dataset)
        if dataset is self.dataset and dataset.items is not items_before:
            self.undo_stack.clear()
        return result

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
        success_count, fail_count = self._restore_from_backup(Path(backup_path), target_dataset)
        if success_count == 0 and fail_count:
            QMessageBox.critical(
                self,
                "復元できませんでした",
                "選択した復元ポイントを読み込めません。内容と対象プロジェクトを確認してください。",
            )
            return

        if is_active_project:
            self._rebuild_check_summaries(reset_removed_count=True)
            self.events.notify(Change.LOADED, clear_copy=True)

        message = f"復元したtxt: {success_count}件"
        if fail_count:
            message += f"\n失敗: {fail_count}件"
        message += "\n復元直前の状態も新しい復元ポイントとして保存しました。"
        QMessageBox.information(self, "復元完了", message)

    def _on_settings_saved(self):
        self.tag_suggester = TagSuggester(
            csv_path=self.config_mgr.autocomplete_csv_path or None,
            dictionary_path=self.config_mgr.tag_dictionary_path or None,
        )
        self.tag_check_view.txt_add_tag.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.set_suggester(self.tag_suggester)
        self.tag_cleansing_view.set_suggester(self.tag_suggester)
        self.settings_view.set_suggester(self.tag_suggester)
        self.tag_set_equalizer_view.btn_open_external_editor.setEnabled(
            bool(self.config_mgr.external_editor_path)
        )
        # AIタグ補完の接続設定・タグ辞書CSVを読み直す。カテゴリ（辞書・カテゴリ順・問答無用タグ）は
        # 辞書変更の通知で、各タブ（AIタグ補完を含む）が作り直す
        self.ai_service.reload_settings()
        self.events.notify(Change.DICTIONARY, source=self.settings_view)
        self.status_bar.showMessage("設定を保存しました。", 3000)

    def _on_settings_dictionary_updated(self, dictionary_path: str):
        configured_path = self.config_mgr.tag_dictionary_path
        if not configured_path:
            return
        try:
            if Path(configured_path).resolve() != Path(dictionary_path).resolve():
                return
        except OSError:
            return
        self.events.notify(Change.DICTIONARY, source=self.settings_view)
        self.status_bar.showMessage("タグ辞書を更新しました。", 4000)

    def _on_cleansing_dictionary_saved(self):
        self.events.notify(Change.DICTIONARY, source=self.tag_cleansing_view)
        self.status_bar.showMessage("タグ辞書を更新しました。", 4000)

    def _on_tab_changed(self, index: int):
        # 表示されたタブに、表示していない間の変更をまとめて反映する
        self.events.activate(self.tabs.widget(index))
        self._update_status_bar()

    def _undo(self):
        """直前の一括変更を元に戻す (要件17)"""
        if not self.undo_stack.can_undo:
            QMessageBox.information(self, "Undo", "元に戻せる変更履歴がありません。")
            return

        success = self.undo_stack.undo(self.dataset)
        if success:
            self._rebuild_check_summaries()
            self.events.notify(Change.TAGS, clear_copy=True)
            self.status_bar.showMessage("直前の変更を元に戻しました (Undo)。", 4000)

    def _deduplicate_all(self):
        """全画像の重複タグを整理"""
        if not self.dataset.folder_path or self.dataset.total_images == 0:
            return

        with self.undo_stack.record(self.dataset):
            count = self.cleaner.deduplicate_dataset_tags()
        # タグコピペタブはタグ数表示を更新する（コピー中のタグセットは保持）
        self.events.notify(Change.TAGS)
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
                succ, fail = self._restore_from_backup(target_backup, self.dataset)
                self.cleaner.auto_clean(
                    self.config_mgr.always_delete_tags,
                    self.config_mgr.check_before_delete_tags
                )
                # ディスク上の状態に戻したため、削除履歴タブからの復元と同じくコピー状態も解除する
                self.events.notify(Change.LOADED, clear_copy=True)
                QMessageBox.information(
                    self,
                    "復元完了",
                    f"バックアップから復元しました。\n・復元成功: {succ} 件\n・失敗: {fail} 件"
                )

    def _update_status_bar(self):
        total = self.dataset.total_images
        with_txt = self.dataset.total_with_txt
        modified = self.dataset.total_modified
        undo_available = "可" if self.undo_stack.can_undo else "なし"

        status = f"画像数: {total} | txtあり: {with_txt} | 未保存変更: {modified} 件 | Undo履歴: {undo_available}"
        if self.dataset.folder_path:
            status = f"[{self.dataset.folder_path.name}] " + status
        self.status_bar.showMessage(status)

    def _background_work_running(self) -> bool:
        ai_view = self.tag_cleansing_view.ai_view
        return (
            self._save_thread is not None
            or self.dataset_view._load_thread is not None
            or (ai_view is not None and ai_view.has_running_work())
        )

    def closeEvent(self, event):
        # 実行中のスレッドを残したまま終了すると異常終了し、txt の保存が途中で止まる恐れもある。
        # スレッドの終了通知は GUI スレッドで処理されるため、イベントを処理しながら待つ。
        if self._background_work_running():
            self.status_bar.showMessage("実行中の処理（保存・読み込み・AIの応答）の完了を待っています…")
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                while self._background_work_running():
                    QApplication.processEvents(QEventLoop.AllEvents, 50)
                    time.sleep(0.01)
            finally:
                QApplication.restoreOverrideCursor()
        if self.tag_cleansing_view.ai_view is not None:
            self.tag_cleansing_view.ai_view.shutdown()
        super().closeEvent(event)
