"""バックアップからの復元と、ディスクからの再読み込み（Issue #4 で MainWindow から分離）。"""

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QInputDialog, QMessageBox

from core.dataset import DatasetModel
from ui.dataset_events import Change
from ui.dialogs import confirm_with_unsaved_changes, inform_dataset_not_loaded, warn_failed_txt_creations
from core.i18n import tr


class RestoreController(QObject):
    """ディスク上の txt からデータセットを読み込み直す操作（削除履歴・メニューからの復元、再読み込み）。

    show_status(message, msec) は MainWindow から受け取る（ステータスバーのメソッド）。要チェックタグの集計の
    作り直しは、シグナル rebuild_requested(reset_removed_count) で MainWindow に頼む。
    結果は変更通知（Change.LOADED）で各タブへ伝える。
    """

    rebuild_requested = Signal(bool)  # reset_removed_count

    def __init__(self, window, dataset, cleaner, config_mgr, backup_mgr, undo_stack, events, show_status):
        super().__init__(window)
        self.dataset = dataset
        self.cleaner = cleaner
        self.config_mgr = config_mgr
        self.backup_mgr = backup_mgr
        self.undo_stack = undo_stack
        self.events = events
        self._show_status = show_status

    @property
    def window(self):
        """ダイアログの親（MainWindow）。属性で持つと循環ができて MainWindow が消えなくなるので、親から取る（#23）。"""
        return self.parent()

    def restore_from_backup(self, backup_dir: Path, dataset: DatasetModel):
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

    def restore_from_history(self, folder_path: str, backup_path: str):
        """削除履歴タブの［選択したポイントへ復元］。"""
        project_path = Path(folder_path)
        if not project_path.is_dir():
            QMessageBox.warning(self.window, tr("プロジェクトが見つかりません"), tr("フォルダーが存在しません:\n{project_path}", project_path=project_path))
            return

        is_active_project = bool(
            self.dataset.folder_path
            and self.dataset.folder_path.resolve() == project_path.resolve()
        )
        target_dataset = (
            self.dataset if is_active_project
            else DatasetModel(str(project_path), depth=self.config_mgr.dataset_scan_depth)
        )
        success_count, fail_count = self.restore_from_backup(Path(backup_path), target_dataset)
        if success_count == 0 and fail_count:
            QMessageBox.critical(
                self.window,
                tr("復元できませんでした"),
                tr("選択した復元ポイントを読み込めません。内容と対象プロジェクトを確認してください。"),
            )
            return

        if is_active_project:
            self.rebuild_requested.emit(True)
            self.events.notify(Change.LOADED, clear_copy=True)

        message = tr("復元したtxt: {success_count}件", success_count=success_count)
        if fail_count:
            message += tr("\n失敗: {fail_count}件", fail_count=fail_count)
        message += tr("\n復元直前の状態も新しい復元ポイントとして保存しました。")
        QMessageBox.information(self.window, tr("復元完了"), message)

    def restore_backup_dialog(self):
        """要件16: メニュー「バックアップから元の状態を復元...」"""
        if not self.dataset.folder_path:
            QMessageBox.information(self.window, tr("情報"), tr("まずデータセットフォルダを開いてください。"))
            return

        backups = self.backup_mgr.list_backups(self.dataset.folder_path)
        if not backups:
            QMessageBox.information(self.window, tr("バックアップなし"), tr("このフォルダには保存されたバックアップ履歴がありません。"))
            return

        items = [p.name for p in backups]
        choice, ok = QInputDialog.getItem(
            self.window,
            tr("バックアップから復元"),
            tr("復元するタイムスタンプを選択してください:\n(選択したバックアップ時点のtxtファイルに復元されます)"),
            items,
            0,
            False
        )
        if ok and choice:
            target_backup = next(p for p in backups if p.name == choice)
            confirm = QMessageBox.warning(
                self.window,
                tr("復元の確認"),
                tr("バックアップ「{choice}」から元のキャプションを復元しますか？\n現在の変更内容は上書きされます。", choice=choice),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if confirm == QMessageBox.Yes:
                succ, fail = self.restore_from_backup(target_backup, self.dataset)
                self.cleaner.auto_clean(
                    self.config_mgr.effective_always_delete_tags(),
                    self.config_mgr.check_before_delete_tags
                )
                # ディスク上の状態に戻したため、削除履歴タブからの復元と同じくコピー状態も解除する
                self.events.notify(Change.LOADED, clear_copy=True)
                QMessageBox.information(
                    self.window,
                    tr("復元完了"),
                    tr("バックアップから復元しました。\n・復元成功: {success_count} 件\n・失敗: {fail_count} 件", success_count=succ, fail_count=fail)
                )

    def reload_dataset_from_disk(self):
        """タグコピペタブの［ディスクから再読み込み］。"""
        folder = self.dataset.folder_path
        if not folder or not folder.is_dir():
            inform_dataset_not_loaded(self.window)
            return

        dirty_count = self.dataset.total_modified
        if dirty_count and not confirm_with_unsaved_changes(
            self.window, tr("未保存の変更を破棄しますか？"), dirty_count,
            tr("再読み込みすると、これらの変更を破棄してディスク上の最新ファイルを読み込みます。\n"
            "続行しますか？"),
        ):
            return

        try:
            creation_backup = self.backup_mgr.create_backup_before_empty_txt_creation(
                folder, depth=self.dataset.depth
            )
        except OSError as error:
            QMessageBox.critical(
                self.window,
                tr("txtバックアップエラー"),
                tr("既存txtのバックアップに失敗したため、再読み込みを中止しました。\n\n{error}", error=error),
            )
            return

        self.undo_stack.clear()
        self.dataset.load(str(folder), create_missing_txt=True)
        self.cleaner.tag_summaries.clear()
        self.rebuild_requested.emit(True)
        self.events.notify(Change.LOADED, clear_copy=True)
        message = tr("ディスクから最新のキャプションを {items_count} 枚分読み込みました。", items_count=len(self.dataset.items))
        if self.dataset.created_txt_count:
            message += tr(" 空txtを {created_txt_count} 件作成しました。", created_txt_count=self.dataset.created_txt_count)
        if creation_backup:
            message += tr(" 作成前バックアップ: {name}", name=creation_backup.name)
        self._show_status(message, 5000)
        if self.dataset.failed_txt_creations:
            warn_failed_txt_creations(self.window, self.dataset.failed_txt_creations)


__all__ = ["RestoreController"]
