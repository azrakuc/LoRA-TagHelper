"""タブ6「統計」の集計（FindingsTab.refresh_findings）のテスト（v0.15 段階 6）。

集計を速くした（同じタグの判定・キーを覚える）ときに、一覧が変わらないことを確かめる。期待する表は、速くする前の
コードで出した結果。
"""

import os
import unittest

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

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.undo_stack import UndoStack
    from ui.views.tag_cleansing_findings import FindingsTab

CAPTIONS = {
    "a.png": "1girl, zxzx, long hair, smile, smile",     # 同じ画像の重複は 1 つと数える
    "b.png": "1girl, ZXZX, long_hair, solo",
    "c.png": "1girl, short hair, Smile, expressionless",
    "d.png": "2girls, solo",
    "e.png": "",
}

EXPECTED_ROWS = [
    ["孤立タグ / 矛盾", "2girls", "その他", "1", "出現率 20.0%"],
    ["孤立タグ / 矛盾", "expressionless", "表情・視線", "1", "出現率 20.0%"],
    ["孤立タグ / 矛盾", "short hair", "顔パーツ・髪", "1", "出現率 20.0%"],
    ["表記ゆれ / 孤立タグ / 矛盾", "long hair / long_hair", "顔パーツ・髪", "2", "long hair"],
    ["表記ゆれ / 孤立タグ / 矛盾", "smile / Smile", "表情・視線", "2", "smile"],
    ["矛盾", "1girl", "その他", "3", "出現率 60.0%"],
    ["表記ゆれ / 孤立タグ", "zxzx / ZXZX", "その他", "2", "zxzx"],
    ["孤立タグ", "solo", "その他", "2", "出現率 40.0%"],
    ["タグなし", "e.png", "画像", "1", "タグ数: 0"],
    ["タグ数少", "a.png", "画像", "1", "タグ数: 5"],
    ["タグ数少", "b.png", "画像", "1", "タグ数: 4"],
    ["タグ数少", "c.png", "画像", "1", "タグ数: 4"],
    ["タグ数少", "d.png", "画像", "1", "タグ数: 2"],
]


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FindingsTabTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.dataset = DatasetModel(str(self.make_dataset_folder(CAPTIONS)))
        self.tab = FindingsTab(self.dataset, UndoStack(), ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "tab", None)

    def rows(self):
        table = self.tab.findings_table
        return [[table.item(row, column).text() for column in range(table.columnCount())]
                for row in range(table.rowCount())]

    def test_findings_table_for_variants_contradictions_and_isolated_tags(self):
        self.tab.refresh_findings()
        self.assertEqual(self.rows(), EXPECTED_ROWS)

    def test_refreshing_again_gives_the_same_table(self):
        self.tab.refresh_findings()
        first = self.rows()
        self.tab.refresh_findings()
        self.assertEqual(self.rows(), first)

    def test_table_follows_edits(self):
        self.tab.refresh_findings()
        for item in self.dataset.items:
            item.current_tags = [tag for tag in item.current_tags if tag.lower() != "solo"]
        self.tab.refresh_findings()
        self.assertNotIn("solo", [row[1] for row in self.rows()])


if __name__ == "__main__":
    unittest.main()
