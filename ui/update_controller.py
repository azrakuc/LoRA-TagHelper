"""アプリからの更新（v0.14.5）の画面の側: 新しい版の確認・知らせ・ダウンロード・入れ替えの起動。

- 確認とダウンロードは別スレッド（``start_worker``）で行い、画面を止めない。
- 入れ替えは、アプリを閉じたあとに別のプロセスが行う（動いているアプリは、自分の使っているライブラリを
  入れ替えられないため）。ここでは、その処理を起動して、アプリを閉じる。ソースから動かす版は
  ``tools/apply_update.py``、exe にまとめた版は、展開した新しい版の exe（``ui/update_apply.py``。Dev #4）。
- 開発版（``0.15.dev0`` など）では、起動時の確認をせず、更新もしない（開発中のコードが上書きされるため）。
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import QObject, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from core.app_paths import data_dir, is_packaged
from core.config_manager import ConfigManager
from core.dataset import DatasetModel
from core.i18n import tr
from core.updater import (
    APPLY_UPDATE_FLAG, EXE_NAME, WORK_DIR_PREFIX, ReleaseInfo, UpdateError, check_for_update, download, exe_asset_name,
    extract_exe_release, extract_release, fetch_latest_release, is_dev_version,
)
from core.version import __version__
from ui.dialogs import confirm_with_unsaved_changes
from ui.workers import FunctionWorker, finished_thread_is_current, start_worker

APP_DIR = data_dir()

# 知らせるダイアログの選択
CHOICE_UPDATE, CHOICE_PAGE, CHOICE_LATER, CHOICE_SKIP = "update", "page", "later", "skip"


class _CancelFlag:
    """ダウンロードをやめる目印（別スレッドから読む）。"""

    def __init__(self) -> None:
        self.cancelled = False

    def is_set(self) -> bool:
        return self.cancelled


def _check(report_progress, current: str, fetch: Callable[[], ReleaseInfo]) -> Optional[ReleaseInfo]:
    return check_for_update(current, fetch)


def _download_and_extract(report_progress, release: ReleaseInfo, work_dir: str, flag: _CancelFlag,
                          packaged: bool) -> str:
    work = Path(work_dir)
    url, extract = release.zip_url, extract_release
    if packaged:
        if not release.asset_url:
            raise UpdateError(tr("このリリースには、exe 版の ZIP（{name}）がありません。",
                                 name=exe_asset_name(release.version)))
        url, extract = release.asset_url, extract_exe_release
    zip_path = download(url, work / "release.zip",
                        progress=lambda done, total: report_progress("download", done, total),
                        cancelled=flag.is_set)
    report_progress("extract", 0, 0)
    root = extract(zip_path, work / "extracted", release.version)
    zip_path.unlink(missing_ok=True)
    return str(root)


class UpdateController(QObject):
    """MainWindow の子。window（ダイアログの親・閉じる先）は ``parent()`` で取る（#23）。"""

    def __init__(self, window, config_mgr: ConfigManager, dataset: DatasetModel,
                 fetch: Callable[[], ReleaseInfo] = fetch_latest_release, app_dir: Path = APP_DIR,
                 current_version: str = __version__, packaged: Optional[bool] = None):
        super().__init__(window)
        self.packaged = is_packaged() if packaged is None else packaged
        self.config_mgr = config_mgr
        self.dataset = dataset
        self._fetch = fetch
        self.app_dir = Path(app_dir)
        self.current_version = current_version
        # 閉じてよいかを聞く関数（False なら更新しない。MainWindow が設定する）
        self.confirm_leave: Optional[Callable[[], bool]] = None
        self._check_worker = self._check_thread = None
        self._manual_check = False
        self._download_worker = self._download_thread = None
        self._release: Optional[ReleaseInfo] = None
        self._work_dir = ""
        self._flag: Optional[_CancelFlag] = None
        self._progress: Optional[QProgressDialog] = None

    @property
    def window(self):
        return self.parent()

    @property
    def running(self) -> bool:
        """確認・ダウンロードの別スレッドが動いているか（アプリを閉じる前に、終わりを待つため）。"""
        return self._check_thread is not None or self._download_thread is not None

    # ================================================================ 確認
    def check_on_startup(self) -> bool:
        """起動時の確認。設定でオフ・開発版なら何もしない。確認を始めたら True。"""
        if not self.config_mgr.check_updates_on_startup or is_dev_version(self.current_version):
            return False
        return self._start_check(manual=False)

    def check_now(self) -> bool:
        """メニューからの確認（結果を必ず知らせる）。確認を始めたら True。"""
        return self._start_check(manual=True)

    def _start_check(self, manual: bool) -> bool:
        if self.running:
            return False
        self._manual_check = manual
        self._check_worker = FunctionWorker(_check, self.current_version, self._fetch)
        self._check_thread = start_worker(self, self._check_worker, on_finished=self._on_check_finished,
                                          on_thread_finished=self._clear_check_worker)
        return True

    def _clear_check_worker(self) -> None:
        if finished_thread_is_current(self, self._check_thread):
            self._check_worker = self._check_thread = None

    def _on_check_finished(self, release, error: str) -> None:
        manual = self._manual_check
        if error:
            if manual:   # 起動時は、確かめられなくても何も出さない（オフライン・非公開など）
                QMessageBox.warning(self.window, tr("更新の確認"), tr("新しい版を確かめられませんでした。") + "\n" + error)
            return
        if release is None:
            if manual:
                QMessageBox.information(self.window, tr("更新の確認"),
                                        tr("お使いの版（v{version}）が最新です。", version=self.current_version))
            return
        if not manual and release.version == self.config_mgr.skipped_update_version:
            return
        self._offer(release, manual)

    def _offer(self, release: ReleaseInfo, manual: bool) -> None:
        choice = self.ask(release, manual)
        if choice == CHOICE_UPDATE:
            self.start_update(release)
        elif choice == CHOICE_PAGE:
            QDesktopServices.openUrl(QUrl(release.page_url))
        elif choice == CHOICE_SKIP:
            self.config_mgr.skipped_update_version = release.version
            self.config_mgr.save()

    def ask(self, release: ReleaseInfo, manual: bool) -> str:
        """新しい版を知らせ、選んだもの（CHOICE_*）を返す。"""
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(tr("新しい版があります"))
        box.setText(tr("新しい版 v{new} があります（お使いの版は v{current}）。\n更新すると、アプリを閉じて入れ替え、"
                       "起動し直します。設定・辞書・履歴はそのまま残ります。",
                       new=release.version, current=self.current_version))
        if release.notes:
            box.setDetailedText(release.notes)
        buttons = {
            box.addButton(tr("更新する"), QMessageBox.AcceptRole): CHOICE_UPDATE,
            box.addButton(tr("リリースのページを開く"), QMessageBox.ActionRole): CHOICE_PAGE,
        }
        if not manual:
            buttons[box.addButton(tr("この版は知らせない"), QMessageBox.DestructiveRole)] = CHOICE_SKIP
        later = box.addButton(tr("あとで"), QMessageBox.RejectRole)
        buttons[later] = CHOICE_LATER
        box.setDefaultButton(later)
        box.exec()
        return buttons.get(box.clickedButton(), CHOICE_LATER)

    # ================================================================ 更新
    def start_update(self, release: ReleaseInfo) -> bool:
        """新しい版をダウンロードして確かめ、入れ替えの処理を起動してアプリを閉じる。始めたら True。"""
        if is_dev_version(self.current_version):
            QMessageBox.information(self.window, tr("アプリの更新"), tr(
                "開発版（v{version}）では、アプリからの更新は使えません。開発中のコードが上書きされるためです。",
                version=self.current_version))
            return False
        if self.running:
            return False
        unsaved = self.dataset.total_modified
        if unsaved and not confirm_with_unsaved_changes(
                self.window, tr("アプリの更新"), unsaved, tr("更新するとアプリを閉じるので、未保存の変更は失われます。更新しますか？")):
            return False
        if self.confirm_leave is not None and not self.confirm_leave():
            return False
        self._release = release
        self._work_dir = tempfile.mkdtemp(prefix=WORK_DIR_PREFIX)
        self._flag = _CancelFlag()
        self._progress = QProgressDialog(tr("v{version} をダウンロードしています…", version=release.version),
                                         tr("やめる"), 0, 0, self.window)
        self._progress.setWindowTitle(tr("アプリの更新"))
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setMinimumDuration(0)
        self._progress.canceled.connect(self._on_progress_canceled)
        self._progress.show()
        self._download_worker = FunctionWorker(_download_and_extract, release, self._work_dir, self._flag,
                                               self.packaged)
        self._download_thread = start_worker(self, self._download_worker, on_finished=self._on_download_finished,
                                             on_progress=self._on_download_progress,
                                             on_thread_finished=self._clear_download_worker)
        return True

    def _on_progress_canceled(self) -> None:
        if self._flag is not None:
            self._flag.cancelled = True

    def _on_download_progress(self, phase: str, done: int, total: int) -> None:
        if self._progress is None:
            return
        if phase == "extract":
            self._progress.setLabelText(tr("ダウンロードした版を確かめています…"))
            self._progress.setRange(0, 0)
        elif total:
            self._progress.setRange(0, total)
            self._progress.setValue(done)
        else:
            self._progress.setLabelText(tr("v{version} をダウンロードしています… {size} MB",
                                           version=self._release.version if self._release else "",
                                           size=f"{done / 1_000_000:.1f}"))

    def _clear_download_worker(self) -> None:
        if finished_thread_is_current(self, self._download_thread):
            self._download_worker = self._download_thread = None

    def _on_download_finished(self, new_root, error: str) -> None:
        release, flag = self._release, self._flag
        if self._progress is not None:
            self._progress.canceled.disconnect(self._on_progress_canceled)
            self._progress.close()
            self._progress = None
        if error or not new_root or release is None:
            _remove_tree(self._work_dir)
            if flag is None or not flag.cancelled:
                QMessageBox.warning(self.window, tr("アプリの更新"), tr("更新できませんでした。") + "\n" + (error or ""))
            return
        try:
            self.launch_helper(self.helper_command(release, new_root))
        except OSError as launch_error:
            _remove_tree(self._work_dir)
            QMessageBox.warning(self.window, tr("アプリの更新"), tr("更新の処理を起動できませんでした: {error}", error=launch_error))
            return
        QMessageBox.information(self.window, tr("アプリの更新"), tr(
            "アプリを閉じて、v{version} に入れ替えます。終わると、アプリが起動し直します。", version=release.version))
        self.window.close()

    def helper_command(self, release: ReleaseInfo, new_root: str) -> List[str]:
        """入れ替えの処理を起動するコマンド。"""
        if self.packaged:
            program = [str(Path(new_root) / EXE_NAME), APPLY_UPDATE_FLAG]
        else:
            program = [sys.executable, str(self.app_dir / "tools" / "apply_update.py")]
        return program + [
            "--app-dir", str(self.app_dir), "--new-root", str(new_root),
            "--old-version", self.current_version, "--new-version", release.version,
            "--wait-pid", str(os.getpid()), "--work-dir", self._work_dir,
        ]

    def launch_helper(self, command: List[str]) -> None:
        """入れ替えの処理を、別の窓のプロセスとして起動する（アプリが閉じても動き続ける）。"""
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        subprocess.Popen(command, cwd=self.app_dir, creationflags=flags)


def _remove_tree(path: str) -> None:
    if path:
        shutil.rmtree(path, ignore_errors=True)


__all__ = ["CHOICE_LATER", "CHOICE_PAGE", "CHOICE_SKIP", "CHOICE_UPDATE", "UpdateController"]
