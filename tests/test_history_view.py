"""タブ5「削除履歴」の表示の更新（v0.14.2: 開くときの重さの対策）。"""

import os
import time
import unittest
from contextlib import contextmanager
from unittest import mock

from tests.helpers import TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.backup_manager import BackupManager
    from core.dataset import DatasetModel
    from core.history_manager import HistoryManager
    from ui.views import history_view
    from ui.views.history_view import HistoryView


def record_data(filename, tag):
    return {"filename": filename, "deleted_tag": tag,
            "before_caption": f"a, {tag}", "after_caption": "a", "is_checked": filename.startswith("x")}


def wait_until(predicate, seconds=3.0):
    deadline = time.time() + seconds
    while not predicate() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class HistoryViewTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.tmp / "dataset"
        self.folder.mkdir()
        self.manager = HistoryManager(self.tmp / "history.json")
        self.manager.add_records(str(self.folder), [
            record_data("x1.png", "smile"), record_data("img2.png", "1girl"),
            record_data("x3.png", "Smile"), record_data("img4.png", "smile"),
            record_data("x5.png", "hat"),
        ])
        self.manager.add_records(str(self.tmp / "other"), [record_data("x9.png", "smile")])
        dataset = DatasetModel()
        dataset.folder_path = self.folder
        self.view = HistoryView(self.manager, dataset, BackupManager())

    def tearDown(self):
        self.view = None
        super().tearDown()

    def table_files(self):
        return [self.view.table_history.item(row, 1).text() for row in range(self.view.table_history.rowCount())]

    def summary(self):
        tree = self.view.tree_summary
        return [(tree.topLevelItem(n).text(0), [tree.topLevelItem(n).child(c).text(0)
                                                for c in range(tree.topLevelItem(n).childCount())])
                for n in range(tree.topLevelItemCount())]

    def expected_summary(self, tag_query="", file_query=""):
        """修正前と同じ求め方（タグごとにまとめてから、タグ名・ファイル名で絞り込む）。"""
        expected = []
        for tag, records in self.manager.get_deleted_tags_summary(str(self.folder)).items():
            if tag_query.casefold() not in tag.casefold():
                continue
            files = [r.filename for r in records if file_query.casefold() in r.filename.casefold()]
            if files:
                expected.append((f"{tag} ({len(files)}件)", files))
        return expected

    @contextmanager
    def counting_loads(self):
        """_load_project_details の呼び出しを数える（読み込んだフォルダのリストを返す）。

        ``mock.patch.object(self.view, ..., wraps=self.view._load_project_details)`` は、
        「部品 → mock → 部品のメソッド → 部品」の循環になり、部品が GC まで消えなかった（#41）。
        クラスの関数を、部品を持たない関数で包む。
        """
        loads = []
        original = HistoryView._load_project_details

        def counted(view, folder_path):
            loads.append(folder_path)
            return original(view, folder_path)
        with mock.patch.object(HistoryView, "_load_project_details", counted):
            yield loads

    def test_refresh_loads_the_project_only_once(self):
        with self.counting_loads() as load:
            self.view.refresh_history()
        self.assertEqual(len(load), 1)
        self.assertEqual(self.table_files(), ["x5.png", "img4.png", "x3.png", "img2.png", "x1.png"])
        self.assertEqual(self.summary(), self.expected_summary())

    def test_summary_with_filters_matches_the_previous_grouping(self):
        self.view.refresh_history()
        for tag_query, file_query in (("smi", ""), ("", "x"), ("SMILE", "img"), ("none", ""), ("", "")):
            self.view.txt_search_tag.setText(tag_query)
            self.view.txt_search_file.setText(file_query)
            self.view._refresh_project_details()
            self.assertEqual(self.summary(), self.expected_summary(tag_query, file_query), (tag_query, file_query))

    def test_typing_in_the_filter_refreshes_once_after_a_pause(self):
        self.view.refresh_history()
        with self.counting_loads() as load:
            for text in ("s", "sm", "smi"):
                self.view.txt_search_tag.setText(text)
            self.assertEqual(len(load), 0)         # 打っている間は作り直さない
            self.assertEqual(len(self.table_files()), 5)
            self.assertTrue(wait_until(lambda: len(load) == 1,
                                       seconds=history_view.FILTER_DELAY_MS / 1000 + 2))
        self.assertEqual(self.table_files(), ["img4.png", "x3.png", "x1.png"])

    def test_clear_refreshes_at_once_without_a_second_refresh_later(self):
        self.view.refresh_history()
        self.view.txt_search_tag.setText("hat")
        self.view._refresh_project_details()
        with self.counting_loads() as load:
            self.view._clear_filters()
            self.assertEqual(len(load), 1)
            self.assertEqual(len(self.table_files()), 5)
            time.sleep(history_view.FILTER_DELAY_MS / 1000 + 0.1)
            QApplication.processEvents()
        self.assertEqual(len(load), 1)


if __name__ == "__main__":
    unittest.main()
