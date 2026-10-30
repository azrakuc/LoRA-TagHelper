# -*- coding: utf-8 -*-
import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from core.backup_manager import BackupManager
from core.dataset import DatasetModel
from core.history_manager import HistoryManager
from ui.views.history_view import HistoryView


class TestHistoryProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_project_selection_shows_records_and_restore_points(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project = root / "ProjectA"
            project.mkdir()
            (project / "001.png").write_bytes(b"image")
            (project / "001.txt").write_text("original caption", encoding="utf-8")

            history = HistoryManager(root / "history.json")
            history.add_records(
                str(project),
                [
                    {
                        "filename": "001.png",
                        "deleted_tag": "smile",
                        "before_caption": "1girl, smile",
                        "after_caption": "1girl",
                        "is_checked": True,
                    }
                ],
            )
            history.add_records(
                str(root / "temporary" / "test-run"),
                [
                    {
                        "filename": "temporary.png",
                        "deleted_tag": "temporary_tag",
                        "before_caption": "temporary caption",
                        "after_caption": "caption",
                        "is_checked": False,
                    }
                ],
            )
            backup = BackupManager()
            restore_point = backup.create_backup(DatasetModel(str(project)))
            dataset = DatasetModel(str(project))
            view = HistoryView(history, dataset, backup)
            view.refresh_history()

            self.assertEqual(view.list_projects.count(), 1)
            self.assertEqual(view.current_project_path, str(project.resolve()))
            self.assertEqual(view.table_history.rowCount(), 1)
            self.assertEqual(view.table_restore_points.rowCount(), 1)
            self.assertTrue(view.btn_restore_point.isEnabled())

            restore_requests = []
            view.restore_requested.connect(lambda folder, point: restore_requests.append((folder, point)))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                view.btn_restore_point.click()

            self.assertEqual(
                restore_requests,
                [(str(project.resolve()), str(restore_point))],
            )
            view.close()

    def test_legacy_history_array_migrates_without_losing_records(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            history_path = root / "history.json"
            legacy_record = {
                "folder_path": str(root / "OldProject"),
                "filename": "001.png",
                "deleted_tag": "smile",
                "before_caption": "1girl, smile",
                "after_caption": "1girl",
                "is_checked": True,
                "timestamp": "2026-10-29 12:00:00",
            }
            history_path.write_text(json.dumps([legacy_record]), encoding="utf-8")

            history = HistoryManager(history_path)
            history.register_project(str(root / "NewProject"))
            migrated = json.loads(history_path.read_text(encoding="utf-8"))
            reloaded = HistoryManager(history_path)

            self.assertEqual(migrated["version"], 2)
            self.assertEqual(len(reloaded.records), 1)
            self.assertEqual(reloaded.records[0].deleted_tag, "smile")
            self.assertEqual(len(reloaded.get_project_folders()), 2)


if __name__ == "__main__":
    unittest.main()