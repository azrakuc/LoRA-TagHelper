"""Characterization tests for core.history_manager (history.json format)."""

import json
from pathlib import Path
from unittest import mock

from tests.helpers import TempDirTestCase
from core.history_manager import HistoryManager, HistoryRecord


def record_data(filename="1.png", tag="smile"):
    return {
        "filename": filename, "deleted_tag": tag,
        "before_caption": f"a, {tag}", "after_caption": "a", "is_checked": True,
    }


class HistoryManagerTest(TempDirTestCase):
    def history_path(self):
        return self.tmp / "history.json"

    def test_missing_file_starts_empty_without_writing(self):
        manager = HistoryManager(self.history_path())
        self.assertEqual((manager.records, manager.projects), ([], {}))
        self.assertFalse(self.history_path().exists())

    def test_add_records_saves_version_2_format(self):
        folder = str(self.tmp / "dataset")
        manager = HistoryManager(self.history_path())
        manager.add_records(folder, [record_data(), record_data("2.png", "1girl")])
        saved = json.loads(self.history_path().read_text(encoding="utf-8"))
        self.assertEqual(sorted(saved), ["projects", "records", "version"])
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["projects"][0]["path"], str((self.tmp / "dataset").resolve()))
        self.assertEqual(sorted(saved["projects"][0]), ["last_opened_at", "path", "registered_at"])
        record = saved["records"][0]
        self.assertEqual(sorted(record), sorted([
            "folder_path", "filename", "deleted_tag", "before_caption",
            "after_caption", "is_checked", "timestamp",
        ]))
        self.assertEqual(record["folder_path"], folder)
        self.assertRegex(record["timestamp"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

        reloaded = HistoryManager(self.history_path())
        self.assertEqual([r.to_dict() for r in reloaded.records],
                         [r.to_dict() for r in manager.records])
        self.assertEqual(reloaded.projects, manager.projects)

    def test_loads_legacy_list_format(self):
        self.history_path().write_text(json.dumps([dict(record_data(), folder_path="x")]),
                                       encoding="utf-8")
        manager = HistoryManager(self.history_path())
        self.assertEqual(len(manager.records), 1)
        self.assertEqual(manager.records[0].folder_path, "x")
        self.assertEqual(manager.projects, {})

    def test_invalid_file_is_ignored(self):
        self.history_path().write_text('"text"', encoding="utf-8")
        with self.assertLogs("core.history_manager", level="WARNING") as logs:
            self.assertEqual(HistoryManager(self.history_path()).records, [])
        self.assertIn("履歴読み込みエラー", logs.output[0])

    def test_invalid_file_is_backed_up_before_being_discarded(self):
        self.history_path().write_text('"text"', encoding="utf-8")
        with self.assertLogs("core.history_manager", level="WARNING"):
            HistoryManager(self.history_path())
        self.assertFalse(self.history_path().exists())
        backups = list(self.tmp.glob("history.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), '"text"')

    def test_from_dict_defaults(self):
        record = HistoryRecord.from_dict({})
        self.assertEqual(record.to_dict(), {
            "folder_path": "", "filename": "", "deleted_tag": "",
            "before_caption": "", "after_caption": "", "is_checked": False,
            # An empty timestamp is replaced with "now".
            "timestamp": record.timestamp,
        })
        self.assertTrue(record.timestamp)

    def test_filter_and_summary(self):
        folder_a = str(self.tmp / "a")
        folder_b = str(self.tmp / "b")
        manager = HistoryManager(self.history_path())
        manager.add_records(folder_a, [record_data("Img1.png", "Smile"), record_data("img2.png", "1girl")])
        manager.add_records(folder_b, [record_data("img3.png", "smile")])

        self.assertEqual(len(manager.filter_records()), 3)
        self.assertEqual(len(manager.filter_records(folder_path=folder_a)), 2)
        self.assertEqual([r.filename for r in manager.filter_records(tag_query=" SMI ")],
                         ["Img1.png", "img3.png"])
        self.assertEqual([r.filename for r in manager.filter_records(file_query="img1")], ["Img1.png"])
        self.assertEqual(len(manager.get_project_records(folder_b)), 1)
        summary = manager.get_deleted_tags_summary(folder_a)
        self.assertEqual(sorted(summary), ["1girl", "Smile"])

    def test_register_project_saves(self):
        manager = HistoryManager(self.history_path())
        manager.register_project("")
        self.assertFalse(self.history_path().exists())
        manager.register_project(str(self.tmp))
        self.assertIn(str(self.tmp.resolve()), manager.projects)
        self.assertTrue(self.history_path().exists())

    def test_project_filter_equals_resolving_every_record(self):
        folder = self.tmp / "a"
        folder.mkdir()
        spellings = [str(folder), str(folder / "." ), str(folder / ".." / "a"), str(self.tmp / "b")]
        manager = HistoryManager(self.history_path())
        for n, spelling in enumerate(spellings * 3):
            manager.add_records(spelling, [record_data(f"{n}.png")])
        for target in spellings:
            plain = [r for r in manager.records
                     if str(Path(r.folder_path).resolve()) == str(Path(target).resolve())]
            self.assertEqual(manager.filter_records(folder_path=target), plain, target)
        self.assertEqual(len(manager.filter_records(folder_path=str(folder))), 9)

    def test_each_folder_spelling_is_resolved_only_once(self):
        folder_a, folder_b = str(self.tmp / "a"), str(self.tmp / "b")
        manager = HistoryManager(self.history_path())
        manager.add_records(folder_a, [record_data(f"{n}.png") for n in range(50)])
        manager.add_records(folder_b, [record_data(f"{n}.png") for n in range(50)])
        manager.load()  # 読み直すと、覚えた結果は捨てる
        original = Path.resolve
        with mock.patch.object(Path, "resolve", autospec=True, side_effect=original) as resolve:
            for _ in range(3):
                self.assertEqual(len(manager.get_project_records(folder_a)), 50)
            self.assertEqual(resolve.call_count, 2)    # a と b を 1 回ずつ（100 件・3 回の呼び出しでも）
            manager.load()
            resolve.reset_mock()                       # load() 自体も、プロジェクトの一覧のパスを確かめる
            manager.get_project_records(folder_a)
            self.assertEqual(resolve.call_count, 2)    # 読み直したあとは、もう一度求める
