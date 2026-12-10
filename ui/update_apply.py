"""exe にまとめた版の入れ替え（Dev #4）。展開した新しい版の exe が、``--apply-update`` を付けて起動される。

1. 古いアプリ（--wait-pid）が終わるのを待つ。
2. 自分のフォルダ（--new-root）のファイルで、アプリのフォルダ（--app-dir）を入れ替える（``core.updater.apply_update``。
   上書き・削除の前のファイルは ``update_backups/`` に直前の 1 回分を残し、途中で失敗したら元に戻す）。
3. 入れ替えた exe を起動する。作業用フォルダは、自分が中にいて消せないので、起動した exe が消す。

経過はアプリのフォルダの ``update.log`` に書く。ソースから動かす版の入れ替えは ``tools/apply_update.py``。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import List

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.i18n import current_language, tr
from core.update_process import UpdateLog, use_app_language, wait_for_process
from core.updater import EXE_BACKUP_KEEP, EXE_NAME, LOG_NAME, REMOVE_WORK_DIR_FLAG, UpdateError, apply_update
from ui.app_icon import apply_app_icon
from ui.i18n_setup import install_translations
from ui.workers import FunctionWorker, start_worker


def _parse(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", required=True)
    parser.add_argument("--new-root", required=True)
    parser.add_argument("--old-version", required=True)
    parser.add_argument("--new-version", required=True)
    parser.add_argument("--wait-pid", type=int, default=0)
    parser.add_argument("--work-dir", default="")
    return parser.parse_args(argv)


def _replace_files(report_progress, args: argparse.Namespace, app_dir: Path, log: UpdateLog) -> bool:
    if not wait_for_process(args.wait_pid):
        raise UpdateError(tr("アプリが終わらないので、更新をやめました。アプリを閉じてから、もう一度更新してください。"))
    result = apply_update(Path(args.new_root), app_dir, args.old_version, args.new_version, log=log,
                          keep=EXE_BACKUP_KEEP)
    log(tr("ファイルを入れ替えました（{count} 個）。元のファイルは {backup} にあります。",
           count=len(result.written), backup=result.backup_dir))
    return True


def restart_app(app_dir: Path, work_dir: str) -> None:
    command = [str(app_dir / EXE_NAME)]
    if work_dir:
        command += [REMOVE_WORK_DIR_FLAG, work_dir]
    subprocess.Popen(command, cwd=app_dir)


class UpdateApplier(QObject):
    """入れ替えを別スレッドで行い、終わったら結果を知らせて、アプリを起動し直す。"""

    def __init__(self, args: argparse.Namespace):
        super().__init__()
        self.args = args
        self.app_dir = Path(args.app_dir).resolve()
        self.log = UpdateLog(self.app_dir / LOG_NAME)
        self.exit_code = 1
        self._error = ""
        self._worker = None
        self._dialog = None

    def start(self) -> None:
        self.log(tr("LoRA-TagHelper を v{old} から v{new} に更新します。",
                    old=self.args.old_version, new=self.args.new_version))
        self._dialog = QProgressDialog(tr("v{version} に入れ替えています…", version=self.args.new_version), "", 0, 0)
        self._dialog.setWindowTitle(tr("アプリの更新"))
        self._dialog.setCancelButton(None)          # 途中でやめると、ファイルが混ざる
        self._dialog.setWindowFlags(self._dialog.windowFlags() & ~Qt.WindowCloseButtonHint)
        self._dialog.setMinimumWidth(360)
        self._dialog.setMinimumDuration(0)
        self._dialog.show()
        self._worker = FunctionWorker(_replace_files, self.args, self.app_dir, self.log)
        start_worker(self, self._worker, on_finished=self._on_finished, on_thread_finished=self._on_thread_finished)

    def _on_finished(self, _result, error: str) -> None:
        self._error = error     # 知らせるのは、スレッドが終わってから

    def _on_thread_finished(self) -> None:
        self._worker = None
        self._dialog.close()
        self.finish(self._error)

    def finish(self, error: str) -> None:
        if not error:
            try:
                restart_app(self.app_dir, self.args.work_dir)
                self.log(tr("更新が終わりました。"))
                self.exit_code = 0
            except OSError as launch_error:
                error = tr("アプリを起動できませんでした: {error}", error=launch_error)
        if error:
            self.log(error)
            QMessageBox.critical(None, tr("アプリの更新"), "\n".join((
                tr("更新できませんでした。"), error, tr("経過は {path} にあります。", path=self.app_dir / LOG_NAME))))
        QApplication.exit(self.exit_code)


def run_apply_update(argv: List[str]) -> int:
    """``--apply-update`` の後ろの引数で入れ替えをして、終了コードを返す。設定などは書かない。"""
    args = _parse(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    apply_app_icon(app)
    app.setQuitOnLastWindowClosed(False)    # 進み具合の窓を閉じても、入れ替えの途中で終わらない
    use_app_language(Path(args.app_dir))
    install_translations(app, current_language())
    applier = UpdateApplier(args)
    applier.start()
    app.exec()
    return applier.exit_code


__all__ = ["UpdateApplier", "restart_app", "run_apply_update"]
