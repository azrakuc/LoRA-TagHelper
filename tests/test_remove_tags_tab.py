"""Tests for the 🧽 unwanted-tag removal sub-tab (tab 2). Skipped when PySide6 is unavailable."""

import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from tests.helpers import DUMMY_IMAGE_BYTES, CallRecorder, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])
    from core.dataset import DatasetModel
    from core.undo_stack import UndoStack
    from ui.views.tag_check_remove import RemoveTagsTab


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

    def tearDown(self):
        # 一覧のサムネイルは別のスレッドで読む。読み終える前に、仮のフォルダを消したり、プロセスを終えたりしない
        from ui.thumbnails import get_thumbnail_loader
        get_thumbnail_loader().stop_all()
        super().tearDown()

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
        info = CallRecorder()   # MagicMock は、引数の親の部品を記録して持ち続ける（#41）
        with mock.patch.object(QMessageBox, "information", info):
            self.tab._add_direct_input()
        self.assertEqual(self.tab._targets, ["long hair"])
        self.assertIn("nothing here", info.last_args[2])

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
class TagCheckIntegrationTest(TempDirTestCase):
    """タブ2に組み込んだときの動き（サブタブ、要チェックタグの集計、問答無用タグへの登録）。"""

    def _window(self, config):
        from ui.main_window import MainWindow
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        window = MainWindow(config)
        return window

    def test_subtabs_in_tab2_and_not_in_tab6(self):
        from core.config_manager import ConfigManager
        window = self._window(ConfigManager(self.tmp / "config.json"))
        view = window.tag_check_view
        self.assertEqual(view.subtabs.count(), 2)
        self.assertIs(view.subtabs.widget(1), view.remove_tab)
        cleansing = window.tag_cleansing_view.subtabs
        self.assertNotIn(view.remove_tab, [cleansing.widget(i) for i in range(cleansing.count())])

    def test_removing_a_check_tag_updates_the_check_summary(self):
        from core.config_manager import ConfigManager
        data = self.tmp / "data"
        data.mkdir()
        for name, caption in {"a": "1girl, zxzx, hat", "b": "1girl, hat"}.items():
            (data / f"{name}.png").write_bytes(DUMMY_IMAGE_BYTES)
            (data / f"{name}.txt").write_text(caption, encoding="utf-8")
        config = ConfigManager(self.tmp / "config.json")
        config.always_delete_tags = []
        config.check_before_delete_tags = ["hat"]
        window = self._window(config)
        window.dataset.load(str(data))
        window._rebuild_check_summaries()
        window.tabs.setCurrentWidget(window.tag_check_view)  # 実際の操作と同じく、タブ2を表示して使う
        window.tag_check_view.refresh_views()
        self.assertIn("hat", window.cleaner.tag_summaries)
        remove_tab = window.tag_check_view.remove_tab
        remove_tab.direct_input.setText("hat, zxzx")
        remove_tab._add_direct_input()
        with mock.patch.object(QMessageBox, "exec", lambda box: QMessageBox.Yes),                 mock.patch.object(QMessageBox, "information", lambda *a, **k: None):
            remove_tab._delete_targets()
        self.assertEqual([i.current_tags for i in window.dataset.items], [["1girl"], ["1girl"]])
        self.assertNotIn("hat", window.cleaner.tag_summaries)  # 要チェックの集計も作り直された
        self.assertEqual(window.tag_check_view.table_tags.rowCount(), 0)
        self.assertEqual(remove_tab._targets, [])

    def test_registration_saves_config_and_updates_settings_view(self):
        from core.config_manager import ConfigManager
        config = ConfigManager(self.tmp / "config.json")
        config.always_delete_tags = ["masterpiece"]
        window = self._window(config)
        # 設定画面で未保存の編集中（タブ7で足しただけのタグ）
        window.settings_view.editor_always.set_tags(["masterpiece", "watermark"])
        window.tag_check_view.always_delete_requested.emit(["ZXZX", "zxzx", "masterpiece"])
        self.assertEqual(config.always_delete_tags, ["masterpiece", "ZXZX", "zxzx"])
        self.assertEqual(ConfigManager(self.tmp / "config.json").always_delete_tags,
                         ["masterpiece", "ZXZX", "zxzx"])
        # 編集中のリストは残したまま、登録分を足す（設定を保存しても登録が消えない）
        self.assertEqual(window.settings_view.editor_always.get_tags(),
                         ["masterpiece", "watermark", "ZXZX", "zxzx"])
