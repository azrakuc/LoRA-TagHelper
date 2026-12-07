"""サムネイルのディスクのキャッシュ（core/thumbnail_disk_cache.py と ui/thumbnails.py の組み込み。v0.15 段階 6）のテスト。"""

import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from core.thumbnail_disk_cache import ThumbnailDiskCache
from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])

    import ui.thumbnails as thumbnails


def write_bytes(path: Path, size: int) -> Path:
    path.write_bytes(b"x" * size)
    return path


class ThumbnailDiskCacheTest(TempDirTestCase):
    def make_cache(self, **kwargs):
        kwargs.setdefault("min_source_bytes", 100)
        return ThumbnailDiskCache(self.tmp / "cache", **kwargs)

    def source(self, name="a.png", size=500):
        return write_bytes(self.tmp / name, size)

    def put(self, cache, key, size=10):
        temp = cache.temp_path_for(key)
        write_bytes(temp, size)
        return cache.commit(key, temp)

    def test_key_depends_on_the_file_and_the_size_and_skips_small_or_missing_files(self):
        cache = self.make_cache()
        source = self.source()
        key = cache.key_for(source, 128)
        self.assertEqual(key, cache.key_for(source, 128))
        self.assertNotEqual(key, cache.key_for(source, 256))                      # 縮小の大きさ
        os.utime(source, ns=(1, 1_000_000_000))                                    # 更新日時
        self.assertNotEqual(key, cache.key_for(source, 128))
        key = cache.key_for(source, 128)
        source.write_bytes(b"y" * 600)                                             # 大きさ（と更新日時）
        self.assertNotEqual(key, cache.key_for(source, 128))
        self.assertNotEqual(cache.key_for(source, 128), cache.key_for(self.source("b.png", 600), 128))   # パス
        self.assertIsNone(cache.key_for(self.tmp / "missing.png", 128))
        self.assertIsNone(cache.key_for(self.source("small.png", 50), 128))        # 小さいファイルは残さない

    def test_commit_makes_the_file_readable_and_leaves_no_temporary_file(self):
        cache = self.make_cache()
        key = cache.key_for(self.source(), 64)
        self.assertIsNone(cache.cached_path(key))
        self.assertTrue(self.put(cache, key, 10))
        self.assertEqual(cache.cached_path(key), cache.path_for(key))
        self.assertEqual([p.name for p in cache.path_for(key).parent.iterdir()], [cache.path_for(key).name])
        self.assertEqual(cache.total_size(), (1, 10))

    def test_commit_of_a_missing_temporary_file_fails_quietly(self):
        cache = self.make_cache()
        key = cache.key_for(self.source(), 64)
        self.assertFalse(cache.commit(key, cache.temp_path_for(key)))
        self.assertIsNone(cache.cached_path(key))

    def test_oldest_files_are_removed_when_over_the_limit(self):
        cache = self.make_cache(limit_bytes=100, scan_every_bytes=1)
        keys = [f"{i:02d}" + "0" * 38 for i in range(10)]
        for number, key in enumerate(keys[:8]):
            self.put(cache, key, 10)
            os.utime(cache.path_for(key), ns=(number, (number + 1) * 1_000_000_000))   # 書いた順を固定する
        self.assertEqual(cache.total_size()[0], 8)                                     # 80 バイトまでは消さない
        self.put(cache, keys[8], 10)
        os.utime(cache.path_for(keys[8]), ns=(9, 9_000_000_000))
        self.put(cache, keys[9], 30)                                                   # 合計 120 > 100 → 90 まで
        remaining = {p.parent.name + p.stem for p in (self.tmp / "cache").rglob("*.png")}
        self.assertIn(keys[9], remaining)                                              # 新しいものは残る
        self.assertNotIn(keys[0], remaining)                                           # いちばん古いものから消える
        count, size = cache.total_size()
        self.assertLessEqual(size, 90)
        self.assertGreater(count, 0)

    def test_clear_removes_everything_including_leftover_temporary_files(self):
        cache = self.make_cache()
        for number in range(3):
            self.put(cache, f"{number:02d}" + "1" * 38, 20)
        leftover = cache.temp_path_for("ff" + "2" * 38)
        write_bytes(leftover, 5)
        self.assertEqual(cache.clear(), (3, 60))
        self.assertEqual(cache.total_size(), (0, 0))
        self.assertFalse(leftover.exists())
        self.assertEqual(list((self.tmp / "cache").iterdir()), [])
        self.assertEqual(cache.clear(), (0, 0))                                        # 何もないときも壊れない
        ThumbnailDiskCache(self.tmp / "never_made").clear()

    def test_writing_from_several_threads(self):
        cache = self.make_cache()
        errors = []

        def work(number):
            try:
                for index in range(20):
                    self.put(cache, f"{(number * 20 + index) % 256:02x}" + f"{number:038d}", 10)
            except Exception as error:    # noqa: BLE001 - テストで集めて確かめる
                errors.append(error)

        threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(cache.total_size(), (120, 1200))
        self.assertEqual([p for p in (self.tmp / "cache").rglob("*.tmp")], [])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class LoadScaledImageWithDiskCacheTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(thumbnails.configure_disk_cache, None)       # ほかのテストに影響を残さない
        self.cache = thumbnails.configure_disk_cache(self.tmp / "cache")
        self.decodes = []
        real = thumbnails._decode_scaled_image

        def counting(path, box):
            self.decodes.append((str(path), box))
            return real(path, box)

        patcher = mock.patch.object(thumbnails, "_decode_scaled_image", counting)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.image_path = self.make_noisy_png("big.png", 300)

    def make_noisy_png(self, name, side, big=True):
        path = self.tmp / name
        data = os.urandom(side * side * 4)               # 縮められない中身（ファイルが大きくなる）
        image = QImage(data, side, side, QImage.Format_RGB32).copy()
        self.assertTrue(image.save(str(path), "PNG"))
        if big:
            self.assertGreater(path.stat().st_size, self.cache.min_source_bytes)
        return path

    def test_second_load_reads_the_cache_and_gives_the_same_image(self):
        first = thumbnails.load_scaled_image(self.image_path, 64)
        self.assertEqual(len(self.decodes), 1)
        self.assertEqual(self.cache.total_size()[0], 1)
        second = thumbnails.load_scaled_image(self.image_path, 64)
        self.assertEqual(len(self.decodes), 1)             # 読み直さない
        self.assertEqual((second.width(), second.height()), (first.width(), first.height()))
        self.assertTrue(second == first)
        thumbnails.load_scaled_image(self.image_path, 32)  # 大きさが違えば別のキャッシュ
        self.assertEqual((len(self.decodes), self.cache.total_size()[0]), (2, 2))

    def test_pixmap_and_icon_loaders_use_the_cache_too(self):
        thumbnails.load_thumbnail_image(self.image_path, 64)
        thumbnails.load_thumbnail_image(self.image_path, 64)
        self.assertEqual(len(self.decodes), 1)
        self.assertFalse(thumbnails.load_thumbnail_pixmap(self.image_path, 64, oversample=1).isNull())
        self.assertEqual(len(self.decodes), 1)

    def test_changed_image_is_decoded_again(self):
        thumbnails.load_scaled_image(self.image_path, 64)
        time.sleep(0.01)
        self.make_noisy_png("big.png", 320)                # 同じパスで、中身を変える
        image = thumbnails.load_scaled_image(self.image_path, 64)
        self.assertEqual(len(self.decodes), 2)
        self.assertFalse(image.isNull())

    def test_broken_cache_file_is_decoded_and_rewritten(self):
        thumbnails.load_scaled_image(self.image_path, 64)
        cached = next((self.tmp / "cache").rglob("*.png"))
        cached.write_bytes(b"not a png")
        image = thumbnails.load_scaled_image(self.image_path, 64)
        self.assertFalse(image.isNull())
        self.assertEqual(len(self.decodes), 2)
        self.assertFalse(QImage(str(cached)).isNull())     # 読み直して書き直した

    def test_small_images_and_missing_files_are_not_cached(self):
        small = self.make_noisy_png("small.png", 4, big=False)
        self.cache.min_source_bytes = small.stat().st_size + 1
        thumbnails.load_scaled_image(small, 64)
        self.assertEqual(self.cache.total_size()[0], 0)
        self.assertTrue(thumbnails.load_scaled_image(self.tmp / "missing.png", 64).isNull())
        self.assertEqual(self.cache.total_size()[0], 0)

    def test_nothing_is_written_when_the_cache_is_off(self):
        thumbnails.configure_disk_cache(None)
        self.assertIsNone(thumbnails.get_disk_cache())
        thumbnails.load_scaled_image(self.image_path, 64)
        thumbnails.load_scaled_image(self.image_path, 64)
        self.assertEqual(len(self.decodes), 2)
        self.assertEqual(self.cache.total_size()[0], 0)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ThumbnailCacheSettingsTest(TempDirTestCase):
    def make_view(self):
        from core.config_manager import ConfigManager
        from ui.views.settings_view import SettingsView
        self.view = SettingsView(ConfigManager(self.tmp / "config.json"))     # 持ち続ける（消えないように）
        self.addCleanup(setattr, self, "view", None)
        return self.view

    def test_button_is_disabled_while_the_cache_is_off(self):
        thumbnails.configure_disk_cache(None)
        view = self.make_view()
        self.assertFalse(view.btn_clear_thumbnail_cache.isEnabled())

    def test_button_clears_the_cache_and_reports(self):
        self.addCleanup(thumbnails.configure_disk_cache, None)
        cache = thumbnails.configure_disk_cache(self.tmp / "cache")
        for number in range(3):
            temp = cache.temp_path_for(f"{number:02d}" + "3" * 38)
            temp.write_bytes(b"x" * 1024)
            cache.commit(f"{number:02d}" + "3" * 38, temp)
        view = self.make_view()
        self.assertTrue(view.btn_clear_thumbnail_cache.isEnabled())
        info = CallRecorder()
        with mock.patch.object(QMessageBox, "information", staticmethod(info)):
            view.btn_clear_thumbnail_cache.click()
        self.assertEqual(cache.total_size(), (0, 0))
        self.assertEqual(len(info.calls), 1)
        self.assertIn("3", info.calls[0][0][2])

    def test_only_the_app_entry_point_turns_the_cache_on(self):
        source = (Path(__file__).resolve().parent.parent / "lora-taghelper.py").read_text(encoding="utf-8")
        self.assertIn("configure_disk_cache(THUMBNAIL_CACHE_DIR)", source)
        self.assertIn('data_dir() / "output" / "thumbnail_cache"', source)
        self.assertIsNone(thumbnails.get_disk_cache())        # テストでは使わない


if __name__ == "__main__":
    unittest.main()
