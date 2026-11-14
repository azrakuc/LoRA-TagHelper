"""辞書の編集ダイアログで、分類の保存（タグの移動）が正しく速いことを確かめる。

PySide6 がない環境では飛ばす。
"""

import os
import time
import unittest

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])
    from ui.widgets.dictionary_editor_dialog import DictionaryEditorDialog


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


if __name__ == "__main__":
    unittest.main()
