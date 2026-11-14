"""Tests for the 🧽 unwanted-tag removal sub-tab (tab 6). Skipped when PySide6 is unavailable."""

import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import DUMMY_IMAGE_BYTES, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])
    from core.dataset import DatasetModel
    from core.undo_stack import UndoStack
    from ui.views.tag_cleansing_remove import RemoveTagsTab


class _History:
    def __init__(self):
        self.added = []

    def add_records(self, folder, records):
        self.added.append((folder, records))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class RemoveTagsTabTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        captions = {
            "a": "1girl, zxzx, long hair, smile",
            "b": "1girl, ZXZX, blush",
            "c": "1girl, smile",
        }
        for name, caption in captions.items():
            (self.tmp / f"{name}.png").write_bytes(DUMMY_IMAGE_BYTES)
            (self.tmp / f"{name}.txt").write_text(caption, encoding="utf-8")
        self.dataset = DatasetModel(str(self.tmp))
        self.undo = UndoStack()
        self.history = _History()
        self.tab = RemoveTagsTab(self.dataset, self.undo, None, history_mgr=self.history)
        self.tab.refresh()
        self.dialogs = []
        self.answer = QMessageBox.Yes

        def fake_exec(box):
            self.dialogs.append((box.icon(), box.text(), box.standardButton(box.defaultButton())))
            return self.answer
        patches = [mock.patch.object(QMessageBox, "exec", fake_exec),
                   mock.patch.object(QMessageBox, "information", lambda *a, **k: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def rows(self):
        return {self.tab.table.item(r, 0).data(Qt.UserRole): self.tab.table.item(r, 0)
                for r in range(self.tab.table.rowCount())}

    def tags(self, name):
        return next(i for i in self.dataset.items if i.image_path.stem == name).current_tags

    def test_other_category_is_shown_first_and_groups_spellings(self):
        self.assertEqual(self.tab.category_combo.currentData(), "other")
        rows = self.rows()
        self.assertIn("zxzx", rows)
        self.assertNotIn("long hair", rows)  # 組み込み辞書で「顔パーツ・髪」に入る
        self.assertEqual(rows["zxzx"].text(), "ZXZX / zxzx")

    def test_check_and_delete_records_history_and_undoes_in_one_step(self):
        self.rows()["zxzx"].setCheckState(Qt.Checked)
        self.assertEqual(self.tab._targets, ["zxzx"])
        self.assertEqual(self.tab.grid.total_count, 2)
        changed = []
        self.tab.data_changed.connect(lambda: changed.append(True))
        self.tab._delete_targets()
        self.assertEqual(self.tags("a"), ["1girl", "long hair", "smile"])
        self.assertEqual(self.tags("b"), ["1girl", "blush"])
        self.assertEqual(changed, [True])
        folder, records = self.history.added[0]
        self.assertEqual(folder, str(self.tmp))
        self.assertEqual([(r["filename"], r["deleted_tag"]) for r in records], [("a.png", "zxzx"), ("b.png", "ZXZX")])
        self.assertEqual(self.tab._targets, [])
        self.assertTrue(self.undo.undo(self.dataset))
        self.assertEqual(self.tags("b"), ["1girl", "ZXZX", "blush"])

    def test_direct_input_targets_any_category_and_reports_missing(self):
        self.tab.direct_input.setText("Long_Hair, nothing_here")
        with mock.patch.object(QMessageBox, "information") as info:
            self.tab._add_direct_input()
        self.assertEqual(self.tab._targets, ["long hair"])
        self.assertIn("nothing here", info.call_args.args[2])

    def test_tag_on_every_image_warns_and_defaults_to_no(self):
        self.tab.direct_input.setText("1girl")
        self.tab._add_direct_input()
        self.answer = QMessageBox.No
        self.tab._delete_targets()
        icon, text, default = self.dialogs[-1]
        self.assertEqual(icon, QMessageBox.Warning)
        self.assertIn("1girl", text)
        self.assertEqual(default, QMessageBox.No)  # 全画像共通のときは「いいえ」が既定
        self.assertIn("1girl", self.tags("c"))  # 「いいえ」なので消えない
        # 「はい」なら全画像共通のタグも消せる
        self.answer = QMessageBox.Yes
        self.tab._delete_targets()
        self.assertNotIn("1girl", self.tags("c"))

    def test_always_delete_registers_every_spelling(self):
        requested = []
        self.tab.always_delete_requested.connect(requested.append)
        self.rows()["zxzx"].setCheckState(Qt.Checked)
        self.tab.always_check.setChecked(True)
        self.tab._delete_targets()
        self.assertEqual(requested, [["ZXZX", "zxzx"]])
        self.assertFalse(self.tab.always_check.isChecked())

    def test_cancel_changes_nothing(self):
        self.rows()["zxzx"].setCheckState(Qt.Checked)
        self.answer = QMessageBox.No
        self.tab._delete_targets()
        self.assertIn("zxzx", self.tags("a"))
        self.assertEqual(self.history.added, [])
        self.assertEqual(self.tab._targets, ["zxzx"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AlwaysDeleteRegistrationTest(TempDirTestCase):
    """「次回からも自動で消す」: 設定ファイルにすぐ保存し、設定画面の編集中のリストにも足す。"""

    def test_registration_saves_config_and_updates_settings_view(self):
        from pathlib import Path
        from core.config_manager import ConfigManager
        from ui.main_window import MainWindow

        with mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json"):
            config = ConfigManager(self.tmp / "config.json")
            config.always_delete_tags = ["masterpiece"]
            window = MainWindow(config)
            self.addCleanup(window.deleteLater)
            # 設定画面で未保存の編集中（タブ7で足しただけのタグ）
            window.settings_view.editor_always.set_tags(["masterpiece", "watermark"])
            window.tag_cleansing_view.always_delete_requested.emit(["ZXZX", "zxzx", "masterpiece"])

        self.assertEqual(config.always_delete_tags, ["masterpiece", "ZXZX", "zxzx"])
        self.assertEqual(ConfigManager(Path(self.tmp / "config.json")).always_delete_tags,
                         ["masterpiece", "ZXZX", "zxzx"])
        # 編集中のリストは残したまま、登録分を足す（設定を保存しても登録が消えない）
        self.assertEqual(window.settings_view.editor_always.get_tags(),
                         ["masterpiece", "watermark", "ZXZX", "zxzx"])
        # タブ6の先頭が不要タグ削除
        self.assertIs(window.tag_cleansing_view.subtabs.widget(0), window.tag_cleansing_view.remove_tab)
