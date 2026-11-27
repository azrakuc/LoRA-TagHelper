"""サムネイルの一覧を、別のスレッドで並べて読む処理のテスト（v0.14.2）。"""

import gc
import os
import time
import unittest
from unittest import mock

from tests.helpers import TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import shiboken6
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.dataset import ImageItem
    from ui.thumbnails import (
        ThumbnailLoader, ThumbnailPixmapCache, get_thumbnail_loader, load_thumbnail_image, load_thumbnail_pixmap,
    )
    from ui.widgets.thumbnail_grid import ThumbnailGrid

BOX = 40


def wait_until(predicate, seconds=10.0):
    deadline = time.time() + seconds
    while not predicate() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ThumbnailLoadingTest(TempDirTestCase):
    def tearDown(self):
        # 読み込み中のスレッドを残したままテストを終えない
        get_thumbnail_loader().stop_all()
        wait_until(lambda: not get_thumbnail_loader()._running)
        super().tearDown()

    def make_image(self, name, width, height, color="red"):
        path = self.tmp / name
        image = QImage(width, height, QImage.Format_RGB32)
        image.fill(QColor(color))
        self.assertTrue(image.save(str(path)))
        return path

    def make_items(self, count, prefix="img"):
        colors = ["red", "green", "blue", "yellow"]
        return [ImageItem(self.make_image(f"{prefix}{n}.png", 120 + n * 7, 80 + n * 3, colors[n % 4]))
                for n in range(count)]

    def all_loaded(self, grid):
        return all(card.img_label.pixmap() is not None and not card.img_label.pixmap().isNull()
                   for card in grid.cards)

    def test_image_loader_matches_the_pixmap_loader_in_size(self):
        for width, height in ((300, 150), (150, 300), (1000, 400), (40, 40), (20, 10)):
            path = self.make_image(f"s{width}x{height}.png", width, height)
            for oversample in (1, 2):
                image = load_thumbnail_image(path, BOX, oversample)
                pixmap = load_thumbnail_pixmap(path, BOX, oversample)
                self.assertEqual((image.width(), image.height()), (pixmap.width(), pixmap.height()),
                                 (width, height, oversample))
        broken = self.tmp / "broken.png"
        broken.write_bytes(b"not an image")
        self.assertTrue(load_thumbnail_image(broken, BOX).isNull())
        self.assertTrue(load_thumbnail_image(self.tmp / "missing.png", BOX).isNull())

    def test_grid_shows_cards_first_and_fills_thumbnails_in_the_background(self):
        items = self.make_items(14)
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(items)
        # set_items が戻った時点では、画像はまだ読み込み中（GUI スレッドで読んでいない）
        self.assertEqual(len(grid.cards), 14)
        self.assertFalse(any(card.img_label.pixmap() and not card.img_label.pixmap().isNull() for card in grid.cards))
        self.assertTrue(wait_until(lambda: self.all_loaded(grid)))
        for card, item in zip(grid.cards, items):
            expected = load_thumbnail_pixmap(item.image_path, BOX, 2)
            shown = card.img_label.pixmap()
            self.assertEqual((shown.width(), shown.height()), (expected.width(), expected.height()))
            self.assertEqual(shown.toImage().pixelColor(shown.width() // 2, shown.height() // 2),
                             expected.toImage().pixelColor(shown.width() // 2, shown.height() // 2))

    def test_broken_and_missing_images(self):
        broken = self.tmp / "broken.png"
        broken.write_bytes(b"not an image")
        good = self.make_items(2)
        items = [good[0], ImageItem(broken), ImageItem(self.tmp / "missing.png"), good[1]]
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(items)
        self.assertEqual(grid.cards[2].img_label.text(), "No Image")  # 画像がないものは、読まずにすぐ分かる
        self.assertTrue(wait_until(lambda: grid.cards[1].img_label.text() == "Error"))
        self.assertTrue(wait_until(lambda: not grid.cards[0].img_label.pixmap().isNull()
                                   and not grid.cards[3].img_label.pixmap().isNull()))

    def test_loaded_thumbnails_are_remembered_and_shown_at_once_next_time(self):
        items = self.make_items(6)
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(items)
        self.assertTrue(wait_until(lambda: self.all_loaded(grid)))
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        grid.clear()
        grid.set_items(items)     # 読み込み済みなので、スレッドを使わずにすぐ出る
        self.assertTrue(self.all_loaded(grid))
        self.assertEqual(get_thumbnail_loader()._running, {})

    def test_rebuilding_the_grid_drops_results_of_the_previous_one(self):
        old_items = self.make_items(30, prefix="old")
        new_items = self.make_items(5, prefix="new")
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(old_items)
        grid.set_items(new_items)     # 前の読み込みが終わる前に作り直す
        self.assertEqual([card.item for card in grid.cards], new_items)
        self.assertTrue(wait_until(lambda: self.all_loaded(grid)))
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.assertEqual(len(grid.cards), 5)

    def test_clear_while_loading_does_not_crash_and_the_thread_ends(self):
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(self.make_items(30))
        grid.clear()
        self.assertEqual(grid.cards, [])
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))

    def test_automatic_gc_is_paused_while_loading_and_restored_after(self):
        # 読み込みのスレッドで GC が走ると、GUI スレッドが消している最中の部品に触れて落ちる（v0.14.2）
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))  # ほかのテストの読み込みを待つ
        self.addCleanup(gc.enable)
        gc.enable()
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(self.make_items(20))
        self.assertTrue(get_thumbnail_loader()._running)
        self.assertFalse(gc.isenabled())
        grid.set_items(self.make_items(5, prefix="again"))   # 読み込み中に、もう 1 つ始めても止めたまま
        self.assertFalse(gc.isenabled())
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.assertTrue(gc.isenabled())

    def test_gc_stays_disabled_when_it_was_disabled_before_loading(self):
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.addCleanup(gc.enable)
        gc.disable()
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(self.make_items(5))
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.assertFalse(gc.isenabled())

    def test_thread_is_forgotten_even_if_it_was_deleted_before_the_finished_slot_runs(self):
        # 重いときは、終わったスレッドの後片付け（deleteLater）が、ThumbnailLoader の終わりの処理より先に動き、
        # 送り手（sender()）がもう分からない。送り手で見分けていたので、一覧から外れず、GC も止まったままだった
        # （全テストの 5 回に 1 回、stop_all が消えたスレッドを待とうとして RuntimeError になった）
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.addCleanup(gc.enable)
        gc.enable()
        grid = ThumbnailGrid(thumb_size=BOX)
        with mock.patch.object(ThumbnailLoader, "sender", lambda _self: None):   # 送り手が消えた状態
            grid.set_items(self.make_items(3))
            self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.assertTrue(gc.isenabled())
        get_thumbnail_loader().stop_all()

    def test_stop_all_ends_threads_without_an_event_loop(self):
        # アプリの終了時（atexit）は、イベントループが回らない。止める合図（quit）がイベントループ経由だと
        # 届かず、スレッドが動いたまま壊されて、プロセスが異常終了していた（v0.14.4）
        loader = get_thumbnail_loader()
        self.assertTrue(wait_until(lambda: not loader._running))
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(self.make_items(30))
        threads = list(loader._running)
        self.assertTrue(threads)
        loader.stop_all(timeout_ms=3000)          # イベントを処理しないまま止める
        self.assertTrue(all(not shiboken6.isValid(t) or t.isFinished() for t in threads))

    def test_stop_all_skips_threads_that_were_already_deleted(self):
        loader = get_thumbnail_loader()
        self.assertTrue(wait_until(lambda: not loader._running))
        grid = ThumbnailGrid(thumb_size=BOX)
        grid.set_items(self.make_items(3))
        thread, worker = next(iter(loader._running.items()))
        self.assertTrue(wait_until(lambda: not shiboken6.isValid(thread)))   # 後片付けで消える
        loader._running[thread] = worker   # 一覧に残ってしまった場合
        loader.stop_all()                  # 消えたスレッドを待とうとして、エラーにならない
        loader._running.clear()

    def test_pixmap_cache_put_and_cached(self):
        path = self.make_image("c.png", 100, 50)
        cache = ThumbnailPixmapCache(box=BOX, limit=2)
        self.assertIsNone(cache.cached_pixmap(path))
        pixmap = load_thumbnail_pixmap(path, BOX, 2)
        cache.put(path, pixmap)
        self.assertEqual(cache.cached_pixmap(path).size(), pixmap.size())
        self.assertTrue(cache.cached_pixmap(self.tmp / "missing.png").isNull())
        cache.put(self.tmp / "missing.png", pixmap)   # 読めないファイルは入れない
        self.assertEqual(len(cache), 1)
        for n in range(3):                              # 上限を超えると、古いものから捨てる
            other = self.make_image(f"o{n}.png", 50, 50)
            cache.put(other, load_thumbnail_pixmap(other, BOX, 2))
        self.assertEqual(len(cache), 2)
        self.assertIsNone(cache.cached_pixmap(path))


if __name__ == "__main__":
    unittest.main()
