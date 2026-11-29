"""ui/update_controller.py（アプリからの更新の画面の側、v0.14.5）のテスト。

GitHub には接続しない。問い合わせは偽の関数、ダウンロードは手元の ZIP（file:// の URL）を使う。
ダイアログ・入れ替えの処理の起動は差し替える。
"""

import os
import time
import unittest
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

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
    from core.updater import ReleaseInfo, UpdateError
    from tests.test_updater import make_release_zip
    from ui import update_controller
    from ui.update_controller import CHOICE_LATER, CHOICE_SKIP, CHOICE_UPDATE, UpdateController


def wait_until(predicate, seconds=10.0):
    deadline = time.time() + seconds
    while not predicate() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


def release(version="0.14.9", zip_url="https://example.invalid/zip"):
    return ReleaseInfo(version=version, tag=f"v{version}", name=f"v{version}", notes="説明文",
                       page_url="https://example.invalid/page", zip_url=zip_url)


def _fetch_newer():
    return release()


def _fetch_failing():
    raise UpdateError("つながりません")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class UpdateControllerTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.config = ConfigManager(self.tmp / "config.json")
        self.dataset = DatasetModel()
        self.window = QWidget()
        self.addCleanup(setattr, self, "window", None)
        self.dialogs = {name: CallRecorder() for name in ("information", "warning")}
        for name, recorder in self.dialogs.items():
            patcher = mock.patch.object(QMessageBox, name, recorder)
            patcher.start()
            self.addCleanup(patcher.stop)

    def controller(self, fetch=_fetch_newer, version="0.14.4", choice=CHOICE_LATER):
        controller = UpdateController(self.window, self.config, self.dataset, fetch=fetch,
                                      app_dir=self.tmp / "app", current_version=version)
        controller.ask = CallRecorder(return_value=choice)
        controller.launch_helper = CallRecorder()
        return controller

    def finish(self, controller):
        self.assertTrue(wait_until(lambda: not controller.running))

    def test_startup_check_is_skipped_when_off_or_in_a_dev_build(self):
        self.config.check_updates_on_startup = False
        self.assertFalse(self.controller().check_on_startup())
        self.config.check_updates_on_startup = True
        self.assertFalse(self.controller(version="0.15.dev0").check_on_startup())
        controller = self.controller()
        self.assertTrue(controller.check_on_startup())
        self.finish(controller)
        self.assertTrue(controller.ask.called)
        self.assertEqual(controller.ask.last_args[1], False)       # 起動時の確認（「この版は知らせない」あり）

    def test_skipping_a_version_is_remembered_for_startup_checks_only(self):
        controller = self.controller(choice=CHOICE_SKIP)
        controller.check_on_startup()
        self.finish(controller)
        self.assertEqual(ConfigManager(self.tmp / "config.json").skipped_update_version, "0.14.9")
        again = self.controller()
        again.check_on_startup()
        self.finish(again)
        self.assertFalse(again.ask.called)                          # 知らせない版
        manual = self.controller()
        manual.check_now()
        self.finish(manual)
        self.assertTrue(manual.ask.called)                          # メニューからは知らせる
        self.assertEqual(manual.ask.last_args[1], True)

    def test_errors_are_shown_only_for_manual_checks(self):
        startup = self.controller(fetch=_fetch_failing)
        startup.check_on_startup()
        self.finish(startup)
        self.assertFalse(self.dialogs["warning"].called)            # 起動時は、何も出さない
        manual = self.controller(fetch=_fetch_failing)
        manual.check_now()
        self.finish(manual)
        self.assertIn("つながりません", self.dialogs["warning"].last_args[2])

    def test_up_to_date_is_reported_for_manual_checks(self):
        controller = self.controller(fetch=_fetch_newer, version="0.14.9")
        controller.check_now()
        self.finish(controller)
        self.assertFalse(controller.ask.called)
        self.assertIn("0.14.9", self.dialogs["information"].last_args[2])

    def test_dev_build_does_not_update(self):
        controller = self.controller(version="0.15.dev0")
        self.assertFalse(controller.start_update(release()))
        self.assertIn("開発版", self.dialogs["information"].last_args[2])
        self.assertFalse(controller.launch_helper.called)

    def test_unsaved_changes_are_confirmed(self):
        self.dataset.items = [type("Item", (), {"is_modified": True})()]
        confirm = CallRecorder(return_value=False)
        with mock.patch.object(update_controller, "confirm_with_unsaved_changes", confirm):
            self.assertFalse(self.controller().start_update(release()))
        self.assertTrue(confirm.called)

    def test_update_downloads_checks_launches_the_helper_and_closes(self):
        zip_path = make_release_zip(self.tmp / "release.zip", version="0.14.9")
        controller = self.controller(choice=CHOICE_UPDATE)
        self.window.show()
        self.assertTrue(controller.start_update(release(zip_url=zip_path.as_uri())))
        self.finish(controller)
        self.assertTrue(controller.launch_helper.called, self.dialogs["warning"].calls)
        command = controller.launch_helper.last_args[0]
        self.assertTrue(command[1].endswith(os.path.join("tools", "apply_update.py")))
        arguments = dict(zip(command[2::2], command[3::2]))
        self.assertEqual(arguments["--old-version"], "0.14.4")
        self.assertEqual(arguments["--new-version"], "0.14.9")
        self.assertEqual(arguments["--wait-pid"], str(os.getpid()))
        self.assertTrue((os.path.isfile(os.path.join(arguments["--new-root"], "lora-taghelper.py"))))
        self.assertFalse(self.window.isVisible())                   # アプリを閉じる
        update_controller._remove_tree(arguments["--work-dir"])

    def test_a_wrong_zip_stops_without_launching(self):
        zip_path = make_release_zip(self.tmp / "wrong.zip", version="0.14.8")
        controller = self.controller()
        self.assertTrue(controller.start_update(release(zip_url=zip_path.as_uri())))
        self.finish(controller)
        self.assertFalse(controller.launch_helper.called)
        self.assertIn("0.14.8", self.dialogs["warning"].last_args[2])


if __name__ == "__main__":
    unittest.main()
