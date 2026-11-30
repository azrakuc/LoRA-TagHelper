"""tools/apply_update.py（アプリを閉じたあとの入れ替え、v0.14.5）のテスト。ライブラリの入れ直しと再起動は偽物にする。"""

import contextlib
import io
import subprocess
import sys
import unittest
from unittest import mock

from core.i18n import current_language, set_language
from core.updater import LOG_NAME
from tests.helpers import CallRecorder, TempDirTestCase
from tests.test_updater import write_files
from tools import apply_update


class ApplyUpdateScriptTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.app, self.new = self.tmp / "app", self.tmp / "new"
        write_files(self.app, {"lora-taghelper.py": "old\n", "config.json": "{\"language\": \"ja\"}\n"})
        write_files(self.new, {"lora-taghelper.py": "new\n", "core/version.py": '__version__ = "0.14.9"\n'})
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(set_language, current_language())   # スクリプトは、アプリの表示言語に切り替える

    def main(self, argv):
        with contextlib.redirect_stdout(io.StringIO()):     # 窓に出す経過は、テストでは出さない
            return apply_update.main(argv)

    def run_script(self, install_ok=True, extra=()):
        install = CallRecorder(return_value=install_ok)
        restart = CallRecorder()
        self.trim = CallRecorder()
        with mock.patch.object(apply_update, "install_requirements", install), \
                mock.patch.object(apply_update, "restart_app", restart), \
                mock.patch.object(apply_update, "trim_unused_qt", self.trim):
            code = self.main(["--app-dir", str(self.app), "--new-root", str(self.new),
                              "--old-version", "0.14.4", "--new-version", "0.14.9",
                              "--work-dir", str(self.work), "--no-pause", *extra])
        return code, install, restart

    def test_success_replaces_installs_and_restarts(self):
        code, install, restart = self.run_script()
        self.assertEqual(code, 0)
        self.assertEqual((self.app / "lora-taghelper.py").read_text(encoding="utf-8"), "new\n")
        self.assertTrue(install.called)
        self.assertTrue(self.trim.called)                       # ライブラリを入れたあと、使わない Qt を消す（#42）
        self.assertTrue(restart.called)
        self.assertFalse(self.work.exists())                    # 作業用フォルダは消す
        log = (self.app / LOG_NAME).read_text(encoding="utf-8")
        self.assertIn("0.14.9", log)

    def test_no_restart_and_failed_install(self):
        code, _install, restart = self.run_script(install_ok=False, extra=["--no-restart"])
        self.assertEqual(code, 1)
        self.assertFalse(restart.called)
        self.assertFalse(self.trim.called)
        self.assertIn("setup.bat", (self.app / LOG_NAME).read_text(encoding="utf-8"))

    def test_trim_runs_the_new_versions_script_and_logs_its_output(self):
        script = self.app / "tools" / "trim_qt.py"
        script.parent.mkdir(parents=True)
        script.write_text("print('Removed 3 unused Qt files (0.1 MB).')\n", encoding="utf-8")
        log = apply_update._Log(self.app / LOG_NAME)
        with contextlib.redirect_stdout(io.StringIO()):
            apply_update.trim_unused_qt(self.app, log)
            apply_update.trim_unused_qt(self.tmp / "no_such_app", log)      # スクリプトがなければ何もしない
        self.assertIn("Removed 3 unused Qt files", (self.app / LOG_NAME).read_text(encoding="utf-8"))

    def test_apply_failure_stops_before_install(self):
        (self.new / "lora-taghelper.py").unlink()
        failing = CallRecorder(side_effect=_raise_update_error)
        install = CallRecorder(return_value=True)
        with mock.patch.object(apply_update, "apply_update", failing), \
                mock.patch.object(apply_update, "install_requirements", install):
            code = self.main(["--app-dir", str(self.app), "--new-root", str(self.new), "--old-version",
                                      "0.14.4", "--new-version", "0.14.9", "--no-pause"])
        self.assertEqual(code, 1)
        self.assertFalse(install.called)

    def test_wait_for_process(self):
        self.assertTrue(apply_update.wait_for_process(0))
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()
        self.assertTrue(apply_update.wait_for_process(process.pid, timeout=5))   # 終わったプロセス
        running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertFalse(apply_update.wait_for_process(running.pid, timeout=0.3))   # 時間切れ
        finally:
            running.kill()
            running.wait()


def _raise_update_error(*_args, **_kwargs):
    raise apply_update.UpdateError("失敗")


if __name__ == "__main__":
    unittest.main()
