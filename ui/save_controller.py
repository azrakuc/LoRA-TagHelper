"""txt の保存（確認・進捗表示・ワーカースレッドでの保存・結果表示）（Issue #4 で MainWindow から分離）。"""

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from core.backup_manager import PHASE_BACKUP
from ui.dataset_events import Change
from ui.workers import FunctionWorker, finished_thread_is_current, start_worker
from core.i18n import tr


def _save_dataset(report_progress, backup_manager, dataset):
    """Worker-thread body of the txt save."""
    return backup_manager.save_changes(dataset, progress_callback=report_progress)


class SaveController(QObject):
    """保存を1つずつ実行する。結果は変更通知（Change.SAVED）で各タブへ伝える。

    window はダイアログの親と、保存中に操作を止めるタブ（tabs）を持つ MainWindow。
    """

    def __init__(self, window, dataset, backup_mgr, events, tabs):
        super().__init__(window)
        self.dataset = dataset
        self.backup_mgr = backup_mgr
        self.events = events
        self.tabs = tabs
        self._save_thread = None
        self._save_worker = None
        self._save_progress_dialog = None
        self._save_backup_count = 0

    @property
    def window(self):
        """ダイアログの親（MainWindow）。属性で持つと循環ができて MainWindow が消えなくなるので、親から取る（#23）。"""
        return self.parent()

    @property
    def running(self) -> bool:
        return self._save_thread is not None

    def request_save(self):
        if self._save_thread is not None:
            return
        modified_count = self.dataset.total_modified
        if not modified_count:
            QMessageBox.information(self.window, tr("保存対象なし"), tr("変更されたキャプションはありません。"))
            return

        confirm = QMessageBox.question(
            self.window,
            tr("txt保存の確認"),
            tr("変更された {modified_count} 件の txt ファイルを保存します。\n保存前に、既存の txt をバックアップします。\n\n保存を実行してよろしいですか？", modified_count=modified_count),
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
        progress = QProgressDialog(tr("保存準備中…"), "", 0, total_steps, self.window)
        progress.setWindowTitle(tr("txt保存中"))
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
        progress.setLabelText(tr("{phase}中… {current} / {phase_total}", phase=tr(phase), current=current, phase_total=phase_total))
        progress.setValue(min(done, progress.maximum()))

    def _finish_save(self, result, error: str):
        progress = self._save_progress_dialog
        if progress:
            progress.setValue(progress.maximum())
            progress.close()
        self._save_progress_dialog = None
        self.tabs.setEnabled(True)
        if error:
            QMessageBox.critical(self.window, tr("保存エラー"), tr("txtの保存中にエラーが発生しました:\n{error}", error=error))
            return

        message = (
            tr("保存が完了しました。\n\n・成功: {success_count} 件\n・失敗: {fail_count} 件\n", success_count=result.success_count, fail_count=result.fail_count)
        )
        if result.backup_path:
            message += tr("\nバックアップ先:\n{backup_path}", backup_path=result.backup_path)
        if result.fail_count:
            details = "\n".join(
                f"{filename}: {reason}" for filename, reason in result.failed_files[:5]
            )
            message += tr("\n\n失敗詳細:\n{details}", details=details)
            QMessageBox.warning(self.window, tr("保存完了 (一部失敗)"), message)
        else:
            QMessageBox.information(self.window, tr("保存完了"), message)
        # 保存に失敗した画像があれば、タグコピペの貼り付け印は残す
        self.events.notify(Change.SAVED, clear_copy=True, all_saved=result.fail_count == 0)

    def _clear_save_worker(self):
        if not finished_thread_is_current(self, self._save_thread):
            return  # 前の保存の後片付けが、次の保存の開始後に届いた場合は消さない
        self._save_thread = None
        self._save_worker = None


__all__ = ["SaveController"]
