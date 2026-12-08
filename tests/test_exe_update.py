"""exe にまとめた版のアプリ内の更新（Dev #4）。exe は作らず、同じ形のフォルダと ZIP で確かめる。

画面の部品を使うテストは、ダイアログと、アプリの起動し直しを差し替える。
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core import app_paths, updater
from core.i18n import current_language, set_language
from core.updater import (
    BACKUP_DIR_NAME, EXE_NAME, FILE_LIST_NAME, LOG_NAME, VERSION_FILE, WORK_DIR_PREFIX, UpdateError, exe_asset_name,
    extract_exe_release, fetch_latest_release, remove_work_dir,
)
from tests.helpers import ROOT_DIR, CallRecorder, TempDirTestCase
from tests.test_updater import opener_returning, write_files
from tools import build_exe

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from tests.test_update_controller import release, wait_until
    from ui import update_apply
    from ui.update_controller import UpdateController


def built_folder(root: Path, version: str, files) -> Path:
    """ビルドのスクリプトが作るのと同じ形のフォルダ（中身は文字のファイル）。"""
    write_files(root, {EXE_NAME: f"exe {version}", **files})
    build_exe.add_update_files(root, version)
    return root


def release_zip(tmp: Path, version: str = "0.15.1", files=None) -> Path:
    folder = built_folder(tmp / f"built-{version}", version, files or {"qt6core.dll": "new dll"})
    return build_exe.make_release_zip(folder, tmp, version)


class ExeReleaseTest(TempDirTestCase):
    def test_running_from_source_is_not_packaged(self):
        self.assertFalse(app_paths.is_packaged())

    def test_the_attached_zip_of_the_release_is_chosen_by_name(self):
        data = {"tag_name": "v0.15.1", "zipball_url": "https://example.invalid/source",
                "html_url": "https://example.invalid/page", "assets": [
                    {"name": "other.zip", "browser_download_url": "https://example.invalid/other"},
                    {"name": exe_asset_name("0.15.1"), "browser_download_url": "https://example.invalid/exe"}]}
        info = fetch_latest_release(opener_returning(json.dumps(data).encode("utf-8")))
        self.assertEqual(exe_asset_name("0.15.1"), "LoRA-TagHelper-v0.15.1-windows-x64.zip")
        self.assertEqual((info.asset_url, info.zip_url), ("https://example.invalid/exe", "https://example.invalid/source"))
        data["assets"] = []
        self.assertEqual(fetch_latest_release(opener_returning(json.dumps(data).encode("utf-8"))).asset_url, "")

    def test_the_built_zip_is_accepted_and_a_wrong_one_is_rejected(self):
        zip_path = release_zip(self.tmp)
        root = extract_exe_release(zip_path, self.tmp / "extracted", "0.15.1")
        self.assertEqual((root.name, (root / VERSION_FILE).read_text(encoding="utf-8").strip()),
                         ("LoRA-TagHelper", "0.15.1"))
        with self.assertRaises(UpdateError):
            extract_exe_release(zip_path, self.tmp / "other", "0.15.2")           # 版が違う
        with self.assertRaises(UpdateError):
            updater.extract_release(zip_path, self.tmp / "source", "0.15.1")      # ソースの ZIP ではない

    def test_replacing_with_the_zip_keeps_user_files_and_removes_files_that_left(self):
        app = built_folder(self.tmp / "app", "0.15.0", {"qt6core.dll": "old dll", "gone.dll": "x"})
        write_files(app, {"config.json": "mine", "history.json": "mine", "output/dict.json": "mine",
                          "my-notes.txt": "mine"})
        new_root = extract_exe_release(release_zip(self.tmp), self.tmp / "extracted", "0.15.1")
        updater.apply_update(new_root, app, "0.15.0", "0.15.1")
        self.assertEqual((app / "qt6core.dll").read_text(encoding="utf-8"), "new dll")
        self.assertEqual((app / EXE_NAME).read_text(encoding="utf-8"), "exe 0.15.1")
        self.assertFalse((app / "gone.dll").exists())      # 最初に ZIP から入れた版でも、なくなったファイルは消える
        for name in ("config.json", "history.json", "output/dict.json", "my-notes.txt"):
            self.assertEqual((app / name).read_text(encoding="utf-8"), "mine", name)
        self.assertEqual(json.loads((app / FILE_LIST_NAME).read_text(encoding="utf-8"))["version"], "0.15.1")

    def test_a_file_in_use_that_was_not_changed_is_not_reported_as_unrestored(self):
        """別に開いているアプリの exe は書き換えられない。元のままなので、「元に戻せませんでした」とは書かない。"""
        app = built_folder(self.tmp / "app", "0.15.0", {})
        new_root = built_folder(self.tmp / "new", "0.15.1", {})
        copy, messages = updater._copy, []

        def copy_while_the_exe_is_in_use(source, target):
            if Path(target) == app / EXE_NAME:
                raise OSError("in use")
            copy(source, target)

        with mock.patch.object(updater, "_copy", copy_while_the_exe_is_in_use), self.assertRaises(UpdateError):
            updater.apply_update(new_root, app, "0.15.0", "0.15.1", log=messages.append)
        self.assertEqual(messages, [])
        self.assertEqual((app / EXE_NAME).read_text(encoding="utf-8"), "exe 0.15.0")

    def test_only_an_update_work_folder_in_the_temp_folder_is_removed(self):
        work = Path(tempfile.mkdtemp(prefix=WORK_DIR_PREFIX))
        write_files(work, {"extracted/a.dll": "x"})
        self.assertTrue(remove_work_dir(str(work), attempts=1))
        self.assertFalse(work.exists())
        for other in (self.tmp / "dataset", self.tmp / f"{WORK_DIR_PREFIX}nested"):    # 名前が違う・直下でない
            write_files(other, {"keep.txt": "x"})
            self.assertFalse(remove_work_dir(str(other), attempts=1))
            self.assertTrue((other / "keep.txt").exists())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class PackagedUpdateControllerTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.window = QWidget()
        self.addCleanup(setattr, self, "window", None)
        self.dialogs = {name: CallRecorder() for name in ("information", "warning")}
        for name, recorder in self.dialogs.items():
            patcher = mock.patch.object(QMessageBox, name, recorder)
            patcher.start()
            self.addCleanup(patcher.stop)

    def controller(self):
        controller = UpdateController(self.window, ConfigManager(self.tmp / "config.json"), DatasetModel(),
                                      app_dir=self.tmp / "app", current_version="0.15.0", packaged=True)
        controller.launch_helper = CallRecorder()
        return controller

    def test_the_new_exe_replaces_the_app(self):
        info = release("0.15.1")
        info = type(info)(**{**info.__dict__, "asset_url": release_zip(self.tmp).as_uri()})
        controller = self.controller()
        self.assertTrue(controller.start_update(info))
        self.assertTrue(wait_until(lambda: not controller.running))
        command = controller.launch_helper.calls[0][0][0]
        new_exe = Path(command[0])
        self.assertEqual((new_exe.name, new_exe.read_text(encoding="utf-8")), (EXE_NAME, "exe 0.15.1"))
        self.assertEqual(command[1], updater.APPLY_UPDATE_FLAG)
        self.assertEqual(command[command.index("--new-root") + 1], str(new_exe.parent))
        self.assertTrue(new_exe.parents[2].name.startswith(WORK_DIR_PREFIX))
        self.assertTrue(remove_work_dir(str(new_exe.parents[2]), attempts=1))

    def test_a_release_without_the_exe_zip_is_explained(self):
        controller = self.controller()
        self.assertTrue(controller.start_update(release("0.15.1")))
        self.assertTrue(wait_until(lambda: not controller.running and self.dialogs["warning"].called))
        self.assertFalse(controller.launch_helper.called)
        self.assertIn(exe_asset_name("0.15.1"), self.dialogs["warning"].calls[0][0][2])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class UpdateApplierTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.app = built_folder(self.tmp / "app", "0.15.0", {"qt6core.dll": "old dll"})
        self.new = built_folder(self.tmp / "new", "0.15.1", {"qt6core.dll": "new dll"})
        self.addCleanup(set_language, current_language())
        printed = mock.patch("builtins.print")      # 経過の表示は、テストでは出さない（update.log で確かめる）
        printed.start()
        self.addCleanup(printed.stop)

    def argv(self):
        return ["--app-dir", str(self.app), "--new-root", str(self.new), "--old-version", "0.15.0",
                "--new-version", "0.15.1", "--work-dir", str(self.tmp / "work")]

    def run_applier(self):
        applier = update_apply.UpdateApplier(update_apply._parse(self.argv()))
        restart, critical, finished = CallRecorder(), CallRecorder(), CallRecorder()
        with mock.patch.object(update_apply, "restart_app", restart), \
                mock.patch.object(QMessageBox, "critical", critical), \
                mock.patch.object(QApplication, "exit", finished):
            applier.start()
            self.assertTrue(wait_until(lambda: finished.called))
        return applier, restart, critical

    def test_files_are_replaced_and_the_app_is_started_again(self):
        applier, restart, critical = self.run_applier()
        self.assertEqual((applier.exit_code, critical.called), (0, False))
        self.assertEqual((self.app / "qt6core.dll").read_text(encoding="utf-8"), "new dll")
        self.assertEqual(restart.calls[0][0], (self.app.resolve(), str(self.tmp / "work")))
        self.assertIn("0.15.1", (self.app / LOG_NAME).read_text(encoding="utf-8"))

    def test_only_the_backup_of_the_last_update_is_kept(self):
        """exe 版はバックアップが大きい（アプリ一式）ので、今回の分だけを残す。"""
        for age, name in enumerate(("v0.14.9", "v0.14.8"), start=1):
            old = self.app / BACKUP_DIR_NAME / name
            old.mkdir(parents=True)
            os.utime(old, (time.time() - age * 60,) * 2)
        self.run_applier()
        self.assertEqual([path.name for path in (self.app / BACKUP_DIR_NAME).iterdir()], ["v0.15.0"])
        self.assertEqual((self.app / BACKUP_DIR_NAME / "v0.15.0" / "qt6core.dll").read_text(encoding="utf-8"), "old dll")

    def test_a_failure_restores_the_old_files_and_is_shown(self):
        copy = updater._copy

        def failing_copy(source, target):
            if Path(source) == self.new / "qt6core.dll":
                raise OSError("locked")
            copy(source, target)

        with mock.patch.object(updater, "_copy", failing_copy):
            applier, restart, critical = self.run_applier()
        self.assertEqual((applier.exit_code, restart.called, critical.called), (1, False, True))
        self.assertEqual((self.app / EXE_NAME).read_text(encoding="utf-8"), "exe 0.15.0")
        self.assertEqual((self.app / "qt6core.dll").read_text(encoding="utf-8"), "old dll")

    def test_the_exe_argument_only_replaces_the_files(self):
        """``--apply-update`` で起動すると、画面も設定も作らず、入れ替えだけをする。"""
        script = (
            "import runpy, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import core.config_manager\n"
            "def forbidden(*args, **kwargs): raise SystemExit('config was created')\n"
            "core.config_manager.ConfigManager = forbidden\n"
            "from ui import update_apply\n"
            "update_apply.restart_app = lambda app_dir, work_dir: None\n"
            "sys.argv = ['lora-taghelper.py', '--apply-update'] + sys.argv[2:]\n"
            "runpy.run_path(__import__('os').path.join(sys.path[0], 'lora-taghelper.py'), run_name='__main__')\n")
        environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, "-c", script, str(ROOT_DIR), *self.argv()],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=environment, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.app / "qt6core.dll").read_text(encoding="utf-8"), "new dll")


if __name__ == "__main__":
    unittest.main()
