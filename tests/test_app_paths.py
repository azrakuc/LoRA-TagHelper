"""利用者のファイルと同梱ファイルの場所（Dev #2・#3）。

exe にまとめた状態は、別のプロセスで sys.frozen などを置いてからアプリを読み込んで確かめる
（場所はモジュールを読み込むときに決まるため）。
"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import ROOT_DIR, TempDirTestCase

# 別のプロセスで動かす。引数: exe を置くフォルダ、同梱ファイルのフォルダ
FROZEN_SCRIPT = r'''
import json, runpy, sys
from pathlib import Path

exe_dir, bundle = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, sys.argv[3])
sys.frozen = True
sys.executable = str(exe_dir / "LoRA-TagHelper.exe")
sys._MEIPASS = str(bundle)

from PySide6.QtWidgets import QApplication, QFileDialog
app = QApplication([])

entry = runpy.run_path(str(Path(sys.argv[3]) / "lora-taghelper.py"), run_name="not_main")

from core import i18n
from core.config_manager import ConfigManager
from core.history_manager import HistoryManager
from core.tag_suggester import TagSuggester
from ui import style
from ui.views.dictionary_settings_view import DictionarySettingsWidget
from ui.widgets import about_dialog

config = ConfigManager()
history = HistoryManager()
# 場所の決め方が壊れていても、開発者の本物の設定と履歴には書かない（模擬の exe フォルダの中だけに保存する）
for manager, path in ((config, config.config_path), (history, history.history_file)):
    if exe_dir.resolve() in Path(path).resolve().parents:
        manager.save()

offered = []
def save_dialog(parent, title, initial, filters):
    offered.append(initial)
    return "", ""
QFileDialog.getSaveFileName = save_dialog
DictionarySettingsWidget(config)._create_dictionary_template()

i18n.set_language("en")
print(json.dumps({
    "config": str(config.config_path),
    "history": str(history.history_file),
    "csv": str(TagSuggester.default_csv_path()),
    "thumbnails": str(entry["THUMBNAIL_CACHE_DIR"]),
    "new_dictionary": offered[0],
    "locales": str(i18n.LOCALES_DIR),
    "languages": i18n.available_languages(),
    "icons": str(style._ICON_DIR),
    "license": about_dialog.license_text(),
}))
'''


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FrozenPathsTest(TempDirTestCase):
    def test_user_files_go_next_to_the_exe_and_bundled_files_come_from_the_bundle(self):
        exe_dir = self.tmp / "app"
        bundle = exe_dir / "_internal"
        (bundle / "locales").mkdir(parents=True)
        for language in ("ja", "en"):
            shutil.copy(ROOT_DIR / "locales" / f"{language}.json", bundle / "locales")
        (bundle / "LICENSE").write_text("bundled license", encoding="utf-8")
        environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(
            [sys.executable, "-c", FROZEN_SCRIPT, str(exe_dir), str(bundle), str(ROOT_DIR)],
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        paths = json.loads(done.stdout.strip().splitlines()[-1])
        root = exe_dir.resolve()
        expected = {
            "config": root / "config.json",
            "history": root / "history.json",
            "csv": root / "output" / "danbooru-machine-jp.csv",
            "thumbnails": root / "output" / "thumbnail_cache",
            "new_dictionary": root / "output" / "tag_dictionary.json",
            "locales": bundle / "locales",
            "icons": bundle / "ui" / "icons",
        }
        for name, path in expected.items():
            self.assertEqual(Path(paths[name]).resolve(), path.resolve(), name)
        self.assertTrue((root / "config.json").is_file())
        self.assertTrue((root / "history.json").is_file())
        self.assertEqual(paths["languages"], ["ja", "en"])
        self.assertEqual(paths["license"], "bundled license")


class AppPathsTest(TempDirTestCase):
    def test_running_from_source_uses_the_app_folder(self):
        from core import app_paths
        self.assertEqual(app_paths.data_dir(), ROOT_DIR)
        self.assertEqual(app_paths.resource_dir(), ROOT_DIR)

    def test_the_bundle_list_matches_the_files_of_the_app(self):
        from core import app_paths
        actual = {"LICENSE"} | {path.relative_to(ROOT_DIR).as_posix()
                                for folder in ("locales", "ui/icons")
                                for path in (ROOT_DIR / folder).iterdir() if path.is_file()}
        self.assertEqual(set(app_paths.BUNDLED_FILES), actual)

    def test_missing_bundled_files_are_logged(self):
        from core import app_paths
        self.assertEqual(app_paths.log_missing_resources(), [])
        (self.tmp / "LICENSE").write_text("", encoding="utf-8")
        with mock.patch.object(app_paths, "resource_dir", return_value=self.tmp), \
                self.assertLogs("core.app_paths", "WARNING") as logs:
            missing = app_paths.log_missing_resources()
        self.assertEqual(missing, [name for name in app_paths.BUNDLED_FILES if name != "LICENSE"])
        self.assertEqual(len(logs.output), len(missing))


if __name__ == "__main__":
    unittest.main()
