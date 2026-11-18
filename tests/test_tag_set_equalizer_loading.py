"""タブ4（タグコピペ・保存）を開いたときのサムネイルの段階的な読み込み。

以前は、タブを開くときに全画像のサムネイルを画面のスレッドで読み込んでいたので、枚数が多いと
（1,000枚で約5秒）画面が止まって見えた。今は表の行だけを先に作り、サムネイルは少しずつ読み込む。
読み込み中は「サムネイルを読み込み中… 120 / 1000」と進み具合を表示する。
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

from tests.helpers import TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ThumbnailLoadingTest(TempDirTestCase):
    COUNT = 8

    def setUp(self):
        super().setUp()
        from PySide6.QtGui import QColor, QImage
        from core.config_manager import ConfigManager
        from core.dataset import DatasetModel
        from core.undo_stack import UndoStack
        from ui.views.tag_set_equalizer_view import TagSetEqualizerView
        folder = self.tmp / "dataset"
        folder.mkdir()
        image = QImage(32, 32, QImage.Format_RGB32)
        for index in range(self.COUNT):
            image.fill(QColor(index * 20, 90, 200))
            self.assertTrue(image.save(str(folder / f"{index:03d}.png")))
            (folder / f"{index:03d}.txt").write_text("1girl, smile", encoding="utf-8")
        self.folder = folder
        self.dataset = DatasetModel()
        self.view = TagSetEqualizerView(self.dataset, UndoStack(), ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "view", None)

    def load_dataset(self):
        self.dataset.load(str(self.folder))
        self.view.refresh_items()

    def icon_count(self, table):
        return sum(1 for row in range(table.rowCount()) if not table.item(row, 0).icon().isNull())

    def test_tab_opens_with_rows_first_and_shows_progress(self):
        self.load_dataset()
        view = self.view
        self.assertEqual(view.table_source.rowCount(), self.COUNT)
        self.assertEqual(view.table_targets.rowCount(), self.COUNT)
        # 行だけ先に作り、サムネイルはまだ。進み具合を出す（同じ画像は表が2つあっても1枚と数える）
        self.assertEqual(self.icon_count(view.table_source), 0)
        self.assertFalse(view.loading_row.isHidden())
        self.assertIn(f"0 / {self.COUNT}", view.lbl_thumbnail_loading.text())
        self.assertEqual(view.thumbnail_progress.maximum(), self.COUNT)

    def test_loading_in_slices_fills_both_tables_and_hides_the_progress(self):
        self.load_dataset()
        view = self.view
        self.assertEqual(view.load_pending_thumbnails(budget_ms=0), 1)  # 時間を使い切っても、少なくとも1枚は進む
        self.assertIn(f"1 / {self.COUNT}", view.lbl_thumbnail_loading.text())
        self.assertEqual(view.thumbnail_progress.value(), 1)
        self.assertEqual(self.icon_count(view.table_source), 1)
        self.assertEqual(self.icon_count(view.table_targets), 1)  # 2つの表に同時に入る

        self.assertEqual(view.load_pending_thumbnails(budget_ms=10_000), self.COUNT - 1)
        self.assertEqual(self.icon_count(view.table_source), self.COUNT)
        self.assertEqual(self.icon_count(view.table_targets), self.COUNT)
        self.assertTrue(view.loading_row.isHidden())
        self.assertEqual(view.load_pending_thumbnails(), 0)  # 読み込み待ちはもうない

    def test_refresh_with_the_same_images_keeps_loading_and_icons(self):
        self.load_dataset()
        view = self.view
        view.load_pending_thumbnails(budget_ms=0)
        view.refresh_items()  # タグの変更などの通知。同じ画像なら、読み込みをやり直さない
        self.assertEqual(self.icon_count(view.table_source), 1)
        self.assertIn(f"1 / {self.COUNT}", view.lbl_thumbnail_loading.text())

    def test_cached_thumbnails_are_set_immediately_when_the_tables_are_rebuilt(self):
        self.load_dataset()
        view = self.view
        view.load_pending_thumbnails(budget_ms=10_000)
        view._populated_paths.clear()  # 表を作り直す（別のデータセットから戻ったときなど）
        view.refresh_items()
        self.assertEqual(self.icon_count(view.table_source), self.COUNT)
        self.assertTrue(view.loading_row.isHidden())

    def test_loading_a_different_dataset_drops_the_old_work(self):
        self.load_dataset()
        view = self.view
        view.load_pending_thumbnails(budget_ms=0)
        other = self.tmp / "other"
        other.mkdir()
        from PySide6.QtGui import QColor, QImage
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(QColor("#ff0000"))
        for name in ("a", "b"):
            image.save(str(other / f"{name}.png"))
            (other / f"{name}.txt").write_text("x", encoding="utf-8")
        self.dataset.load(str(other))
        view.refresh_items()
        self.assertEqual(view.table_source.rowCount(), 2)
        self.assertIn("0 / 2", view.lbl_thumbnail_loading.text())  # 前のデータセットの分は数えない
        self.assertEqual(view.load_pending_thumbnails(budget_ms=10_000), 2)
        self.assertEqual(self.icon_count(view.table_targets), 2)

    def test_empty_dataset_shows_no_progress(self):
        self.view.refresh_items()
        self.assertTrue(self.view.loading_row.isHidden())

    def test_unreadable_image_does_not_stop_the_loading(self):
        (self.folder / "003.png").write_bytes(b"not-a-real-image")
        self.load_dataset()
        self.view.load_pending_thumbnails(budget_ms=10_000)
        self.assertTrue(self.view.loading_row.isHidden())
        self.assertEqual(self.icon_count(self.view.table_source), self.COUNT - 1)

    def test_image_column_has_a_fixed_width(self):
        # 「内容に合わせる」だと、サムネイルを入れるたびに多数の行を測り直して、枚数が多いと極端に遅くなる
        from PySide6.QtWidgets import QHeaderView
        from ui.views.tag_set_equalizer_view import THUMBNAIL_COLUMN_WIDTH
        for table in (self.view.table_source, self.view.table_targets):
            self.assertEqual(table.horizontalHeader().sectionResizeMode(0), QHeaderView.Fixed)
            self.assertEqual(table.columnWidth(0), THUMBNAIL_COLUMN_WIDTH)

    def test_the_event_loop_loads_everything_while_the_tab_is_shown(self):
        self.load_dataset()
        view = self.view
        view.show()
        deadline = time.perf_counter() + 10
        while view._icon_targets and time.perf_counter() < deadline:
            APP.processEvents()
        self.assertEqual(self.icon_count(view.table_source), self.COUNT)
        self.assertTrue(view.loading_row.isHidden())
        view.hide()

    def test_nothing_is_loaded_while_another_tab_is_shown(self):
        self.load_dataset()
        view = self.view  # 表示していない（別のタブを見ている状態）
        view._on_icon_timer()
        self.assertEqual(self.icon_count(view.table_source), 0)
        self.assertFalse(view.loading_row.isHidden())  # 表示したら続きを読み込む


if __name__ == "__main__":
    unittest.main()
