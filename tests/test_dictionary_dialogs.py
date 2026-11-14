"""辞書の編集・結合ダイアログのテスト（分類の保存、表の自動スクロール）。

PySide6 がない環境では飛ばす。
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])
    from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog
    from ui.widgets.dictionary_merge_dialog import DictionaryMergeDialog


def _dictionary(tags_a, tags_b):
    return {
        "version": 1,
        "category_order": ["a", "b", "other"],
        "categories": {
            "a": {"label": "A", "tags": tags_a},
            "b": {"label": "B", "tags": tags_b},
            "other": {"label": "その他", "tags": []},
        },
        "aliases": {},
        "rules": {},
    }


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DictionaryEditorMoveTagsTest(unittest.TestCase):
    """分類の保存（_move_tags）が、1件ずつ動かした場合と同じ結果で、大きな辞書でも速いこと。"""

    def _editor(self, dictionary):
        editor = DictionaryEditorDialog.__new__(DictionaryEditorDialog)
        editor.dictionary = dictionary
        return editor

    def _large(self):
        subcategories = {
            f"s{s}": {"tags": [f"wear_{s}_{i}" for i in range(200)]} for s in range(10)
        }
        attire_tags = [tag for sub in subcategories.values() for tag in sub["tags"]] + ["loose tag"]
        return {
            "version": 1,
            "category_order": ["attire", "scene", "other"],
            "categories": {
                "attire": {"label": "服", "tags": attire_tags, "subcategories": subcategories},
                "scene": {"label": "場面", "tags": [f"scene_{i}" for i in range(1500)]},
                "other": {"label": "その他", "tags": []},
            },
            "aliases": {"Scene 1": "scene_1", "Scene 2": "scene_2"},
            "rules": {},
        }

    def test_batch_matches_one_by_one(self):
        moves = [(f"scene_{i}", "attire") for i in range(0, 60, 3)]
        moves += [(f"wear_{i}_5", "scene") for i in range(3)]
        moves += [("brand_new", "attire"), ("Scene_2", "other")]
        one_by_one = self._editor(self._large())
        for tag, target in moves:
            one_by_one._move_tag(tag, target)
        batched = self._editor(self._large())
        batched._move_tags(moves)
        self.assertEqual(batched.dictionary, one_by_one.dictionary)

        attire = batched.dictionary["categories"]["attire"]
        self.assertIn("scene_0", attire["subcategories"]["manual"]["tags"])
        self.assertEqual(attire["tags"][-1], "loose tag")
        self.assertEqual(batched.dictionary["aliases"], {"Scene 1": "scene_1"})

    def test_many_moves_into_large_category_are_fast(self):
        # 回帰テスト: 1件ごとに辞書全体を作り直すと、この規模で数十秒かかっていた。
        editor = self._editor(self._large())
        moves = [(f"scene_{i}", "attire") for i in range(80)]
        started = time.perf_counter()
        editor._move_tags(moves)
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertEqual(len(editor.dictionary["categories"]["scene"]["tags"]), 1500 - 80)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DictionaryDialogAutoScrollTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tags = [f"tag{i}" for i in range(80)]

    def _drag_to_bottom(self, table):
        viewport = table.viewport()
        scroll_bar = table.verticalScrollBar()
        self.assertGreater(scroll_bar.maximum(), 0, "スクロールできる行数が必要")
        scroll_bar.setValue(0)
        QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(40, 20))
        for y in range(viewport.height() - 30, viewport.height() - 2, 3):
            QTest.mouseMove(viewport, QPoint(40, y))
            QTest.qWait(30)
        QTest.qWait(300)
        QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(40, viewport.height() - 5))
        return scroll_bar.value()

    def test_editor_table_does_not_scroll_by_itself(self):
        path = Path(self.tmp.name) / "dict.json"
        path.write_text(json.dumps(_dictionary(self.tags[:40], self.tags[40:])), encoding="utf-8")
        dialog = DictionaryEditorDialog(str(path), self.tags)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        QTest.qWaitForWindowExposed(dialog)
        self.assertFalse(dialog.table.hasAutoScroll())
        self.assertEqual(self._drag_to_bottom(dialog.table), 0)
        dialog.close()

    def test_merge_table_does_not_scroll_by_itself(self):
        existing = _dictionary(self.tags[:40], self.tags[40:])
        incoming = _dictionary(self.tags[40:], self.tags[:40])
        dialog = DictionaryMergeDialog(existing, incoming)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        QTest.qWaitForWindowExposed(dialog)
        self.assertFalse(dialog.table.hasAutoScroll())
        self.assertEqual(self._drag_to_bottom(dialog.table), 0)
        dialog.close()


if __name__ == "__main__":
    unittest.main()
