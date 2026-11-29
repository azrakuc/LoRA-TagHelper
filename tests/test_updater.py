"""core/updater.py（アプリからの更新、v0.14.5）のテスト。GitHub には接続しない（偽の応答と、手元のファイル）。"""

import io
import json
import os
import time
import unittest
import urllib.error
import zipfile
from pathlib import Path

from core import updater
from core.updater import (
    BACKUP_DIR_NAME, FILE_LIST_NAME, UpdateCancelled, UpdateError, apply_update, check_for_update, download,
    extract_release, fetch_latest_release, is_dev_version, is_newer, is_protected, parse_version, prune_backups,
    read_file_list, read_version_from_source,
)
from tests.helpers import TempDirTestCase

RELEASE = {
    "tag_name": "v0.14.9",
    "name": "v0.14.9",
    "body": "説明文",
    "html_url": "https://github.com/azrakuc/LoRA-TagHelper/releases/tag/v0.14.9",
    "zipball_url": "https://api.github.com/repos/azrakuc/LoRA-TagHelper/zipball/v0.14.9",
}


def write_files(root: Path, files) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class _Response(io.BytesIO):
    """urlopen の応答の代わり（with で使え、headers を持つ）。"""

    def __init__(self, data: bytes, length: bool = True):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))} if length else {}


def opener_returning(data: bytes, length: bool = True):
    requests = []

    def opener(request, timeout):
        requests.append(request)
        return _Response(data, length)
    opener.requests = requests
    return opener


def opener_raising(error_factory):
    def opener(request, timeout):
        raise error_factory()
    return opener


def http_error(code):
    return lambda: urllib.error.HTTPError(updater.LATEST_RELEASE_URL, code, "error", {}, None)


def make_release_zip(path: Path, version: str = "0.14.9", files=None, top: str = "azrakuc-LoRA-TagHelper-abc123"):
    files = dict(files if files is not None else {})
    files.setdefault("lora-taghelper.py", "print('app')\n")
    files.setdefault("core/version.py", f'__version__ = "{version}"\n')
    files.setdefault("requirements.txt", "PySide6-Essentials\n")
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            if text is not None:
                archive.writestr(f"{top}/{name}", text)
    return path


class VersionTest(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(parse_version("v0.14.5"), (0, 14, 5))
        self.assertEqual(parse_version(" 0.14 "), (0, 14))
        self.assertIsNone(parse_version("0.15.dev0"))
        self.assertIsNone(parse_version("latest"))
        self.assertTrue(is_newer("v0.14.10", "0.14.9"))       # 文字の順ではなく、数で比べる
        self.assertTrue(is_newer("0.15", "0.14.5"))
        self.assertFalse(is_newer("0.14", "0.14.0"))
        self.assertFalse(is_newer("0.14.4", "0.14.4"))
        self.assertFalse(is_newer("0.14.3", "0.14.4"))
        self.assertFalse(is_newer("0.15.dev0", "0.14.4"))     # 読めない版は、新しいとみなさない
        self.assertTrue(is_dev_version("0.15.dev0"))
        self.assertFalse(is_dev_version("0.14.5"))
        self.assertEqual(read_version_from_source('x = 1\n__version__ = "0.14.5"\n'), "0.14.5")
        self.assertIsNone(read_version_from_source("nothing"))


class FetchTest(unittest.TestCase):
    def test_latest_release_is_read_and_compared(self):
        opener = opener_returning(json.dumps(RELEASE).encode("utf-8"))
        release = fetch_latest_release(opener)
        self.assertEqual((release.version, release.tag, release.notes), ("0.14.9", "v0.14.9", "説明文"))
        self.assertEqual(release.zip_url, RELEASE["zipball_url"])
        request = opener.requests[0]
        self.assertEqual(request.full_url, updater.LATEST_RELEASE_URL)
        self.assertTrue(request.get_header("User-agent").startswith("LoRA-TagHelper/"))   # 送るのは名前と版だけ
        self.assertEqual(check_for_update("0.14.4", lambda: release), release)
        self.assertIsNone(check_for_update("0.14.9", lambda: release))
        self.assertIsNone(check_for_update("0.15.0", lambda: release))

    def test_errors_are_explained(self):
        cases = [
            (opener_raising(http_error(404)), "公開"),          # 非公開のリポジトリ・リリースなし
            (opener_raising(http_error(403)), "上限"),
            (opener_raising(http_error(500)), "500"),
            (opener_raising(lambda: urllib.error.URLError("offline")), "offline"),
            (opener_returning(b"not json"), "読めません"),
            (opener_returning(b"[]"), "読めません"),
            (opener_returning(json.dumps({**RELEASE, "tag_name": "nightly"}).encode()), "nightly"),
            (opener_returning(json.dumps({"tag_name": "v1"}).encode()), "読めません"),
        ]
        for opener, expected in cases:
            with self.assertRaises(UpdateError) as caught:
                fetch_latest_release(opener)
            self.assertIn(expected, str(caught.exception))


class DownloadTest(TempDirTestCase):
    def test_download_reports_progress(self):
        data = b"x" * (updater.DOWNLOAD_CHUNK_BYTES * 2 + 10)
        progress = []
        path = download("https://example.invalid/zip", self.tmp / "work" / "a.zip",
                        progress=lambda done, total: progress.append((done, total)),
                        opener=opener_returning(data))
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(progress[-1], (len(data), len(data)))
        download("https://example.invalid/zip", self.tmp / "b.zip", progress=lambda d, t: progress.append(t),
                 opener=opener_returning(data, length=False))
        self.assertEqual(progress[-1], 0)          # 全体の量が分からないとき

    def test_cancel_and_failure_leave_no_file(self):
        with self.assertRaises(UpdateCancelled):
            download("https://example.invalid/zip", self.tmp / "c.zip", cancelled=lambda: True,
                     opener=opener_returning(b"data"))
        self.assertFalse((self.tmp / "c.zip").exists())
        with self.assertRaises(UpdateError):
            download("https://example.invalid/zip", self.tmp / "d.zip",
                     opener=opener_raising(lambda: urllib.error.URLError("offline")))
        self.assertFalse((self.tmp / "d.zip").exists())


class ExtractTest(TempDirTestCase):
    def test_valid_release_is_extracted(self):
        zip_path = make_release_zip(self.tmp / "r.zip", files={"ui/new.py": "x = 1\n"})
        root = extract_release(zip_path, self.tmp / "out", "0.14.9")
        self.assertEqual(root.name, "azrakuc-LoRA-TagHelper-abc123")
        self.assertTrue((root / "ui" / "new.py").is_file())

    def test_invalid_zips_are_rejected(self):
        cases = {
            "missing.zip": (make_release_zip, {"files": {"requirements.txt": None}}, "requirements.txt"),
            "version.zip": (make_release_zip, {"version": "0.14.8"}, "0.14.8"),
        }
        for name, (maker, options, expected) in cases.items():
            path = maker(self.tmp / name, **options)
            with self.assertRaises(UpdateError) as caught:
                extract_release(path, self.tmp / f"out_{name}", "0.14.9")
            self.assertIn(expected, str(caught.exception))
        traversal = self.tmp / "traversal.zip"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("top/lora-taghelper.py", "")
            archive.writestr("top/../../evil.py", "")
        with self.assertRaises(UpdateError):
            extract_release(traversal, self.tmp / "out_t", "0.14.9")
        self.assertFalse((self.tmp / "evil.py").exists())
        two_tops = self.tmp / "two.zip"
        with zipfile.ZipFile(two_tops, "w") as archive:
            archive.writestr("a/x.py", "")
            archive.writestr("b/y.py", "")
        with self.assertRaises(UpdateError):
            extract_release(two_tops, self.tmp / "out_2", "0.14.9")
        broken = self.tmp / "broken.zip"
        broken.write_bytes(b"not a zip")
        with self.assertRaises(UpdateError):
            extract_release(broken, self.tmp / "out_b", "0.14.9")


class ApplyTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.app = self.tmp / "app"
        write_files(self.app, {
            "lora-taghelper.py": "old app\n",
            "core/version.py": '__version__ = "0.14.4"\n',
            "core/gone.py": "removed in the new version\n",
            "config.json": "{\"user\": true}\n",           # 利用者のファイル
            "output/dict.json": "user dictionary\n",
            ".venv/lib.py": "library\n",
            "notes.txt": "the user's own file\n",
        })
        self.new = self.tmp / "new"
        write_files(self.new, {
            "lora-taghelper.py": "new app\n",
            "core/version.py": '__version__ = "0.14.9"\n',
            "core/added.py": "new file\n",
            "config.json": "{\"from\": \"release\"}\n",     # 万一 ZIP にあっても、上書きしない
        })


    def read(self, name):
        return (self.app / name).read_text(encoding="utf-8")

    def test_files_are_replaced_and_user_files_are_kept(self):
        result = apply_update(self.new, self.app, "0.14.4", "0.14.9")
        self.assertEqual(self.read("lora-taghelper.py"), "new app\n")
        self.assertEqual(self.read("core/added.py"), "new file\n")
        self.assertEqual(self.read("config.json"), "{\"user\": true}\n")
        self.assertEqual(self.read("output/dict.json"), "user dictionary\n")
        self.assertEqual(self.read(".venv/lib.py"), "library\n")
        self.assertEqual(self.read("notes.txt"), "the user's own file\n")
        self.assertTrue((self.app / "core/gone.py").exists())     # 一覧がない最初の更新では、消さない
        self.assertEqual(result.removed, [])
        backup = self.app / BACKUP_DIR_NAME / "v0.14.4"
        self.assertEqual(result.backup_dir, backup)
        self.assertEqual((backup / "lora-taghelper.py").read_text(encoding="utf-8"), "old app\n")
        self.assertFalse((backup / "core/added.py").exists())       # 元になかったものはバックアップしない
        self.assertEqual(read_file_list(self.app), ["core/added.py", "core/version.py", "lora-taghelper.py"])

    def test_files_removed_from_the_release_are_deleted_only_when_listed(self):
        (self.tmp / "outside.txt").write_text("outside", encoding="utf-8")
        (self.app / FILE_LIST_NAME).write_text(json.dumps({"files": [
            "core/gone.py", "lora-taghelper.py", "config.json", "../outside.txt", "..\\outside.txt",
            str(self.tmp / "outside.txt")]}), encoding="utf-8")
        result = apply_update(self.new, self.app, "0.14.4", "0.14.9")
        self.assertEqual(result.removed, ["core/gone.py"])
        self.assertFalse((self.app / "core/gone.py").exists())
        self.assertTrue((result.backup_dir / "core/gone.py").is_file())     # 消したものもバックアップにある
        self.assertEqual(self.read("config.json"), "{\"user\": true}\n")   # 一覧にあっても、利用者のファイルは消さない
        self.assertEqual(self.read("notes.txt"), "the user's own file\n")  # 一覧にないものは消さない
        self.assertTrue((self.tmp / "outside.txt").exists())                # アプリのフォルダの外は消さない

    def test_failure_restores_the_previous_files(self):
        original_copy = updater._copy
        calls = []

        def failing_copy(source, target):
            calls.append(target)
            if len(calls) == 4:      # 途中で失敗させる
                raise OSError("disk full")
            original_copy(source, target)
        updater._copy = failing_copy
        try:
            with self.assertRaises(UpdateError) as caught:
                apply_update(self.new, self.app, "0.14.4", "0.14.9")
        finally:
            updater._copy = original_copy
        self.assertIn("元に戻しました", str(caught.exception))
        self.assertEqual(self.read("lora-taghelper.py"), "old app\n")
        self.assertEqual(self.read("core/version.py"), '__version__ = "0.14.4"\n')
        self.assertFalse((self.app / "core/added.py").exists())
        self.assertIsNone(read_file_list(self.app))

    def test_old_backups_are_pruned(self):
        root = self.app / BACKUP_DIR_NAME
        for index in range(5):
            folder = root / f"v0.14.{index}"
            folder.mkdir(parents=True)
            os.utime(folder, (time.time() - 100 + index, time.time() - 100 + index))
        removed = prune_backups(root, keep=3)
        self.assertEqual(sorted(p.name for p in removed), ["v0.14.0", "v0.14.1"])
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["v0.14.2", "v0.14.3", "v0.14.4"])
        second = apply_update(self.new, self.app, "0.14.4", "0.14.9")
        self.assertEqual(second.backup_dir.name, "v0.14.4-2")          # 同じ版のバックアップは上書きしない
        self.assertEqual(len(list(root.iterdir())), 3)

    def test_protected_paths(self):
        for path in ("config.json", ".venv/x", "output/a.json", "update_backups/v1/a.py", FILE_LIST_NAME):
            self.assertTrue(is_protected(path), path)
        for path in ("core/updater.py", "docs/manual/USER_MANUAL.ja.md"):
            self.assertFalse(is_protected(path), path)


if __name__ == "__main__":
    unittest.main()
