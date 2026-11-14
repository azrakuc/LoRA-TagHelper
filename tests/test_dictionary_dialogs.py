"""辞書の編集・結合ダイアログと、タブ2の「その他のカテゴリ分け」のテスト。

PySide6 がない環境では飛ばす。
"""

import json
import os
import tempfile
import time
import unittest
from unittest import mock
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

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.dictionary_io import save_dictionary_atomic
    from core.history_manager import HistoryManager
    from core.tag_cleaner import TagCleaner
    from core.undo_stack import UndoStack
    from ui.views.tag_check_view import TagCheckView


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


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagCheckOtherCategoryTest(unittest.TestCase):
    """タブ2の「その他のカテゴリ分け」: タブ3で「その他」に入るタグだけを辞書エディタに渡す。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.dictionary_path = root / "dict.json"
        self.dictionary_path.write_text(json.dumps(_dictionary(["known a"], ["known b"])), encoding="utf-8")
        folder = root / "dataset"
        folder.mkdir()
        captions = {
            "1": "known a, zzq unknown one, zzq unknown two",
            "2": "known b, zzq unknown two",
            "3": "zzq unknown two, known a",
        }
        for stem, caption in captions.items():
            (folder / f"{stem}.png").write_bytes(b"image")
            (folder / f"{stem}.txt").write_text(caption, encoding="utf-8")
        self.config = ConfigManager(root / "config.json")
        self.config.tag_dictionary_path = str(self.dictionary_path)
        self.dataset = DatasetModel(str(folder))
        self.view = TagCheckView(
            self.dataset, TagCleaner(self.dataset), UndoStack(), HistoryManager(root / "history.json"),
            config_mgr=self.config,
        )
        self.addCleanup(self.view.deleteLater)

    def test_collects_other_tags_by_frequency(self):
        self.assertEqual(self.view.other_category_tags(), ["zzq unknown two", "zzq unknown one"])
        self.view.refresh_views()
        self.assertEqual(self.view.lbl_other_count.text(), "その他: 2 件")

    def test_button_opens_editor_with_other_tags(self):
        opened = {}

        class FakeDialog:
            def __init__(self, path, tags, parent):
                opened["path"], opened["tags"] = path, tags
                self.dictionary_saved = mock.Mock()

            def setWindowTitle(self, title):
                opened["title"] = title

            def exec(self):
                opened["exec"] = True

        with mock.patch("ui.views.tag_check_view.DictionaryEditorDialog", FakeDialog):
            self.view.btn_classify_other.click()
        self.assertEqual(opened["path"], str(self.dictionary_path))
        self.assertEqual(opened["tags"], ["zzq unknown two", "zzq unknown one"])
        self.assertTrue(opened["exec"])

    def test_saved_classification_removes_tags_from_other(self):
        dialog = DictionaryEditorDialog(str(self.dictionary_path), self.view.other_category_tags())
        self.addCleanup(dialog.deleteLater)
        dialog._move_tags([("zzq unknown two", "b")])
        save_dictionary_atomic(self.dictionary_path, dialog.dictionary)
        self.assertEqual(self.view.other_category_tags(), ["zzq unknown one"])

    def test_without_dictionary_shows_hint(self):
        self.config.tag_dictionary_path = ""
        self.view.refresh_views()
        self.assertEqual(self.view.lbl_other_count.text(), "（JSON辞書が未設定）")
        with mock.patch("ui.views.tag_check_view.QMessageBox.information") as info:
            self.view.btn_classify_other.click()
        info.assert_called_once()


if __name__ == "__main__":
    unittest.main()
