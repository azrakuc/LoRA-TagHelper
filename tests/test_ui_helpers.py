"""Tests for shared UI helpers (Tasks 014-017). Skipped when PySide6 is unavailable."""

import gc
import os
import threading
import time
import unittest
import weakref
from unittest import mock
from pathlib import Path

from tests.helpers import PNG_GRAY_ALPHA, PNG_RGB, CallRecorder, TempDirTestCase, write_png16

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, QObject, Slot
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication, QMessageBox

    APP = QApplication.instance() or QApplication([])

    from ui.dialogs import confirm_with_unsaved_changes, warn_failed_txt_creations
    from ui.thumbnails import (
        ThumbnailIconCache, ThumbnailPixmapCache, is_grayscale16, load_scaled_image, load_thumbnail_pixmap,
    )
    from ui.widgets.tag_autocomplete_line_edit import TagAutocompleteLineEdit
    from ui.widgets.tag_autocomplete_text_edit import TagAutocompleteTextEdit
    from ui.widgets.tag_completion import comma_token_bounds, completion_suffix
    from ui.workers import FunctionWorker, finished_thread_is_current, running_worker_count, start_worker


def wait_until(predicate, seconds=5.0):
    deadline = time.time() + seconds
    while not predicate() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class CommaTokenTest(unittest.TestCase):
    def test_token_bounds(self):
        self.assertEqual(comma_token_bounds("1girl, lon", 10), (7, 10, "lon"))
        self.assertEqual(comma_token_bounds("a,  lon  , c", 7), (4, 7, "lon"))
        # Trailing spaces are trimmed only beyond the cursor (original behaviour).
        self.assertEqual(comma_token_bounds("a,  lon  , c", 9), (4, 9, "lon"))
        self.assertEqual(comma_token_bounds("", 0), (0, 0, ""))
        self.assertEqual(comma_token_bounds("abc", 1), (0, 3, "a"))

    def test_completion_suffix(self):
        self.assertEqual(completion_suffix(""), ", ")
        self.assertEqual(completion_suffix(" x"), ", ")
        self.assertEqual(completion_suffix("  , c"), "")


class _Suggestion:
    def __init__(self, tag, translation=""):
        self.tag, self.translation = tag, translation


class _FakeSuggester:
    def suggest(self, query, limit=12):
        tags = ["long hair", "looking at viewer"]
        return [_Suggestion(t, "長髪" if t == "long hair" else "") for t in tags if t.startswith(query)]


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class AutocompleteWidgetTest(unittest.TestCase):
    def test_line_edit_completes_last_and_middle_tokens(self):
        edit = TagAutocompleteLineEdit()
        edit.set_suggester(_FakeSuggester())
        edit.setText("1girl, lon")
        edit.setCursorPosition(10)
        edit._update_suggestions(edit.text())
        self.assertEqual(edit._model.rowCount(), 1)
        self.assertEqual(edit._model.item(0).text(), "long hair  — 長髪")
        edit._complete_tag("long hair")
        self.assertEqual(edit.text(), "1girl, long hair, ")
        self.assertEqual(edit.cursorPosition(), len("1girl, long hair, "))

        edit.setText("a, lo, c")
        edit.setCursorPosition(5)
        edit._update_suggestions(edit.text())
        self.assertEqual(edit._model.rowCount(), 2)
        edit._complete_tag("looking at viewer")
        self.assertEqual(edit.text(), "a, looking at viewer, c")

    def test_line_edit_without_suggester_does_nothing(self):
        edit = TagAutocompleteLineEdit()
        edit.setText("lon")
        edit._update_suggestions("lon")
        self.assertEqual(edit._model.rowCount(), 0)

    def test_text_edit_completes_token(self):
        edit = TagAutocompleteTextEdit()
        edit.set_suggester(_FakeSuggester())
        edit.setPlainText("smile, lon, x")
        cursor = edit.textCursor()
        cursor.setPosition(10)
        edit.setTextCursor(cursor)
        edit._update_suggestions()
        self.assertEqual(edit._model.rowCount(), 1)
        edit._complete_tag("long hair")
        self.assertEqual(edit.toPlainText(), "smile, long hair, x")


class _Receiver(QObject if HAS_QT else object):
    def __init__(self):
        super().__init__()
        self.results, self.progress, self.threads_ok, self.thread_done = [], [], [], False

    if HAS_QT:
        @Slot(object, str)
        def on_finished(self, result, error):
            self.threads_ok.append(threading.current_thread() is threading.main_thread())
            self.results.append((result, error))

        @Slot(str, int, int)
        def on_progress(self, phase, current, total):
            self.threads_ok.append(threading.current_thread() is threading.main_thread())
            self.progress.append((phase, current, total))

        @Slot()
        def on_thread_finished(self):
            self.thread_done = True


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FunctionWorkerTest(unittest.TestCase):
    def run_worker(self, fn, *args):
        receiver = _Receiver()
        worker = FunctionWorker(fn, *args)
        start_worker(receiver, worker, receiver.on_finished, receiver.on_progress,
                     receiver.on_thread_finished)
        self.assertTrue(wait_until(lambda: receiver.thread_done))
        return receiver

    def test_success_reports_progress_and_result_on_gui_thread(self):
        worker_threads = []

        def job(report, value):
            worker_threads.append(threading.current_thread() is not threading.main_thread())
            report("phase", 1, 2)
            report("phase", 2, 2)
            return value * 2

        receiver = self.run_worker(job, 21)
        self.assertEqual(receiver.results, [(42, "")])
        self.assertEqual(receiver.progress, [("phase", 1, 2), ("phase", 2, 2)])
        self.assertEqual(worker_threads, [True])
        self.assertTrue(all(receiver.threads_ok))

    def test_exception_is_reported_as_error_message(self):
        def job(report):
            raise OSError("disk full")

        receiver = self.run_worker(job)
        self.assertEqual(receiver.results, [(None, "disk full")])


class _Cyclic:
    """自分自身を持つ（参照カウントでは消えず、GC でしか消えない）。"""

    def __init__(self):
        self.myself = self


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WorkerGcPauseTest(unittest.TestCase):
    """別スレッドの処理が動いている間は自動の GC を止め、すべて終わったら GUI スレッドで戻して集める（v0.14.3）。

    別スレッドで GC が走ると、GUI スレッドが消している最中の部品に触れて落ちる（データセットの読み込みと、
    一覧の作り直しを重ねる試験で 6 回中 2 回）。
    """

    def setUp(self):
        self.assertTrue(wait_until(lambda: running_worker_count() == 0))   # ほかのテストの処理を待つ
        self.addCleanup(gc.enable)
        self.workers = []
        self.releases = []
        self.threads = []
        self.addCleanup(self.finish_workers)

    def finish_workers(self):
        """テストが途中で失敗しても、スレッドを終わらせてから worker を手放す（動いている worker を消すと落ちる）。"""
        for release in self.releases:
            release.set()
        wait_until(lambda: running_worker_count() == 0)
        self.workers = self.releases = self.threads = None

    def start_blocked(self):
        """release.set() するまで終わらない処理を始める。"""
        release = threading.Event()
        receiver = _Receiver()
        worker = FunctionWorker(_wait_for, release)
        self.threads.append(start_worker(receiver, worker, receiver.on_finished,
                                         on_thread_finished=receiver.on_thread_finished))
        # スレッドが終わるまで worker と、スレッドの持ち主を持つ（start_worker の決まり。持ち主が先に消えると、
        # 動いているスレッドごと消えて落ちる）
        self.workers.append((worker, receiver))
        self.releases.append(release)
        return release, receiver

    def test_gc_is_paused_while_a_worker_runs_and_collected_after(self):
        gc.enable()
        release, receiver = self.start_blocked()
        self.assertFalse(gc.isenabled())
        garbage = weakref.ref(_Cyclic())
        release.set()
        self.assertTrue(wait_until(lambda: receiver.thread_done and running_worker_count() == 0))
        self.assertTrue(wait_until(gc.isenabled))
        self.assertIsNone(garbage())   # 戻すときに、止めていた間のごみを集める

    def test_only_young_generations_are_collected_when_resuming(self):
        # 全部の世代を集めると、データが多いときに 1 回 0.2 秒ほど画面が止まる。若い世代だけを集める（v0.15）
        gc.enable()
        collect = CallRecorder(side_effect=_real_collect)
        with mock.patch.object(gc, "collect", collect):
            release, receiver = self.start_blocked()
            release.set()
            self.assertTrue(wait_until(lambda: receiver.thread_done and running_worker_count() == 0))
            self.assertTrue(wait_until(gc.isenabled))
        self.assertEqual([call[0] for call in collect.calls], [(1,)])

    def test_gc_stays_paused_until_the_last_worker_ends(self):
        gc.enable()
        first, first_receiver = self.start_blocked()
        second, second_receiver = self.start_blocked()
        first.set()
        self.assertTrue(wait_until(lambda: first_receiver.thread_done and running_worker_count() == 1))
        self.assertFalse(gc.isenabled())
        second.set()
        self.assertTrue(wait_until(lambda: second_receiver.thread_done and running_worker_count() == 0))
        self.assertTrue(wait_until(gc.isenabled))

    def test_gc_is_restored_when_the_next_worker_starts_before_the_finished_slot_runs(self):
        # 前の処理が終わってから、GC を戻す処理（GUI スレッドに届く）が動くまでの間に、次の処理を始めると、
        # 「最初の処理」とみなして「止める前も止まっていた」と覚え、GC が戻らなくなっていた（v0.14.4）
        gc.enable()
        release, receiver = self.start_blocked()
        thread = self.threads[-1]
        release.set()
        thread.quit()     # 終わりの合図はイベントループ経由で届くので、ここでは直接送る
        deadline = time.time() + 5
        while not thread.isFinished() and time.time() < deadline:   # イベントを処理しないで待つ
            time.sleep(0.005)
        self.assertTrue(thread.isFinished())
        self.assertFalse(gc.isenabled())
        second, second_receiver = self.start_blocked()          # 戻す処理が動く前に、次の処理を始める
        second.set()
        self.assertTrue(wait_until(lambda: receiver.thread_done and second_receiver.thread_done
                                   and running_worker_count() == 0))
        self.assertTrue(wait_until(gc.isenabled))

    def test_gc_stays_disabled_when_it_was_disabled_before(self):
        gc.disable()
        release, receiver = self.start_blocked()
        release.set()
        self.assertTrue(wait_until(lambda: receiver.thread_done and running_worker_count() == 0))
        self.assertFalse(gc.isenabled())


_real_collect = gc.collect


def _wait_for(report, event):
    event.wait(5)


class _ChainedOwner(QObject if HAS_QT else object):
    """Starts a second worker from the first worker's on_finished (before the first thread's cleanup)."""

    def __init__(self, guarded):
        super().__init__()
        self.guarded = guarded
        self.results = []
        self.thread = self.worker = None
        self.cleanups = []

    def start(self, value):
        self.worker = FunctionWorker(lambda report, v=value: v)
        self.thread = start_worker(self, self.worker, on_finished=self.on_finished,
                                   on_thread_finished=self.on_thread_finished)

    @Slot(object, str)
    def on_finished(self, result, error):
        self.results.append(result)
        if result == "first":
            self.start("second")  # like sending again right after a reply

    @Slot()
    def on_thread_finished(self):
        current = (not self.guarded) or finished_thread_is_current(self, self.thread)
        self.cleanups.append(current)
        if current:
            self.thread = self.worker = None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FinishedThreadIsCurrentTest(unittest.TestCase):
    """The first thread's cleanup arrives after the second worker started; it must not drop the second."""

    def test_old_cleanup_keeps_the_new_worker(self):
        owner = _ChainedOwner(guarded=True)
        owner.start("first")
        self.assertTrue(wait_until(lambda: owner.results == ["first", "second"] and owner.thread is None))
        self.assertEqual(owner.cleanups, [False, True])  # first cleanup ignored, second one clears

    def test_direct_call_counts_as_current(self):
        owner = _ChainedOwner(guarded=True)
        self.assertTrue(finished_thread_is_current(owner, None))


if HAS_QT:
    class _ShowSpy(QObject):
        """別のウインドウとして表示された部品を記録する（Issue #10 のテスト用）。

        テストの中でクラスを作ると、クラスはそれ自体が循環参照を持つので、テストのたびに GC まで残る（#41）。
        """

        def __init__(self):
            super().__init__()
            self.shown = []

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow():
                self.shown.append(type(obj).__name__)
            return False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ThumbnailTest(TempDirTestCase):
    def make_image(self, name, width, height, color="red"):
        path = self.tmp / name
        image = QImage(width, height, QImage.Format_RGB32)
        image.fill(QColor(color))
        self.assertTrue(image.save(str(path)))
        return path

    def test_load_scaled_image_fits_box(self):
        path = self.make_image("wide.png", 400, 200)
        image = load_scaled_image(path, 80)
        self.assertEqual((image.width(), image.height()), (80, 40))
        self.assertTrue(load_scaled_image(self.tmp / "missing.png", 80).isNull())

    def test_cache_hit_reload_and_eviction(self):
        first = self.make_image("1.png", 100, 100)
        second = self.make_image("2.png", 100, 100)
        cache = ThumbnailIconCache(box=64, limit=1, fit_to_box=True)
        icon = cache.icon(first)
        self.assertFalse(icon.isNull())
        self.assertIs(cache.icon(first), icon)
        stat = first.stat()
        self.make_image("1.png", 120, 100, "blue")
        os.utime(first, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))
        self.assertIsNot(cache.icon(first), icon)
        cache.icon(second)
        self.assertEqual(len(cache), 1)

    def test_unbounded_cache_and_missing_file(self):
        cache = ThumbnailIconCache(box=64)
        for index in range(5):
            cache.icon(self.make_image(f"{index}.png", 10, 10))
        self.assertEqual(len(cache), 5)
        self.assertTrue(cache.icon(self.tmp / "missing.png").isNull())
        self.assertEqual(len(cache), 5)

    def test_cached_icon_does_not_load(self):
        path = self.make_image("1.png", 100, 100)
        cache = ThumbnailIconCache(box=64, fit_to_box=True)
        self.assertIsNone(cache.cached_icon(path))  # まだ読み込んでいない。読み込みもしない
        self.assertEqual(len(cache), 0)
        icon = cache.icon(path)
        self.assertIs(cache.cached_icon(path), icon)
        self.assertTrue(cache.cached_icon(self.tmp / "missing.png").isNull())  # ファイルがなければ「空」。待たせない
        # ファイルが変わったら、古い値は返さない
        stat = path.stat()
        self.make_image("1.png", 120, 100, "blue")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))
        self.assertIsNone(cache.cached_icon(path))

    def test_exif_rotation_is_not_applied(self):
        # Issue #6: thumbnails keep the stored orientation, like the large views and training scripts.
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        path = self.tmp / "rotated.jpg"
        exif = Image.Exif()
        exif[0x0112] = 6  # "rotate 90 degrees when displayed"
        Image.new("RGB", (300, 100), (200, 30, 30)).save(path, exif=exif.tobytes())
        image = load_scaled_image(path, 150)
        self.assertEqual((image.width(), image.height()), (150, 50))
        icon = ThumbnailIconCache(box=60).icon(path)
        self.assertEqual(icon.availableSizes()[0].toTuple(), (60, 20))

    def test_thumbnail_pixmap_fits_box_with_oversampling(self):
        wide = self.make_image("wide.png", 400, 200)
        tiny = self.make_image("tiny.png", 20, 10)
        for oversample in (1, 2):
            pixmap = load_thumbnail_pixmap(wide, 140, oversample)
            self.assertEqual((pixmap.width(), pixmap.height()), (140, 70))
        # Small images are scaled up to the box, as the previous Pillow loader did.
        pixmap = load_thumbnail_pixmap(tiny, 140, 2)
        self.assertEqual((pixmap.width(), pixmap.height()), (140, 70))
        broken = self.tmp / "broken.png"
        broken.write_bytes(b"not an image")
        self.assertTrue(load_thumbnail_pixmap(broken, 140).isNull())

    def test_pixmap_cache(self):
        path = self.make_image("1.png", 100, 50)
        cache = ThumbnailPixmapCache(box=40, limit=2)
        pixmap = cache.pixmap(path)
        self.assertEqual((pixmap.width(), pixmap.height()), (40, 20))
        self.assertIs(cache.pixmap(path), pixmap)
        self.assertTrue(cache.pixmap(self.tmp / "missing.png").isNull())
        self.assertEqual(len(cache), 1)

    def test_is_grayscale16(self):
        gray16 = write_png16(self.tmp / "g16.png", 4, 4, lambda x, y: (30000,))
        self.assertTrue(is_grayscale16(gray16))
        # Formats Pillow reads correctly are not flagged.
        self.assertFalse(is_grayscale16(write_png16(self.tmp / "rgb48.png", 4, 4, lambda x, y: (1, 2, 3), PNG_RGB)))
        self.assertFalse(is_grayscale16(write_png16(self.tmp / "la16.png", 4, 4, lambda x, y: (1, 2), PNG_GRAY_ALPHA)))
        self.assertFalse(is_grayscale16(self.make_image("rgb8.png", 4, 4)))
        self.assertFalse(is_grayscale16(self.tmp / "missing.png"))
        # Thumbnails show the real levels (Pillow used to show this image white).
        pixmap = load_thumbnail_pixmap(write_png16(self.tmp / "dark.png", 40, 40, lambda x, y: (60 * 257,)), 20)
        self.assertEqual(pixmap.toImage().pixelColor(10, 10).red(), 60)

    def test_thumbnail_card_shows_no_separate_window_while_built(self):
        # Issue #10: the "確認済" checkbox was made visible before it had a parent, so it
        # flashed as a small top-level window for every card.
        from core.dataset import ImageItem
        from ui.widgets.thumbnail_grid import ThumbnailCard

        spy = _ShowSpy()
        shown = spy.shown
        APP.installEventFilter(spy)
        try:
            path = self.make_image("card.png", 50, 50)
            with_confirm = ThumbnailCard(ImageItem(path), thumb_size=40, show_confirm=True)
            without_confirm = ThumbnailCard(ImageItem(path), thumb_size=40, show_confirm=False)
        finally:
            APP.removeEventFilter(spy)
        self.assertEqual(shown, [])
        self.assertFalse(with_confirm.chk_confirm.isHidden())
        self.assertTrue(without_confirm.chk_confirm.isHidden())
        self.assertIs(with_confirm.chk_confirm.window(), with_confirm)

    def test_thumbnail_card_is_freed_when_released(self):
        # Issue #23: カード自身をつかんだ lambda を子の部品のシグナルにつなぐと、Qt 側の参照で循環ができて
        # カードが消えず、Python の終了処理で QApplication より後に消されてプロセスが落ちていた
        import gc
        import weakref

        from core.dataset import ImageItem
        from ui.widgets.thumbnail_grid import ThumbnailCard

        card = ThumbnailCard(ImageItem(self.make_image("free.png", 40, 40)), thumb_size=40)
        zoomed = []
        card.zoom_requested.connect(zoomed.append)
        card.btn_zoom.click()                     # 拡大ボタンは今までどおり zoom_requested を出す
        self.assertEqual(zoomed, [card])
        zoomed.clear()
        ref = weakref.ref(card)
        del card
        gc.collect()
        self.assertIsNone(ref())

    def test_thumbnail_card_uses_shared_loader(self):
        from core.dataset import ImageItem
        from ui.widgets.thumbnail_grid import ThumbnailCard

        path = self.make_image("card.png", 300, 150)
        card = ThumbnailCard(ImageItem(path), thumb_size=140)
        pixmap = card.img_label.pixmap()
        self.assertEqual((pixmap.width(), pixmap.height()), (140, 70))
        broken = self.tmp / "broken.png"
        broken.write_bytes(b"not an image")
        # カードを変数で持つ（持たないと、ラベルを読む前にカードごと消える。#23 でカードが正しく消えるようになった）
        broken_card = ThumbnailCard(ImageItem(broken), thumb_size=140)
        self.assertEqual(broken_card.img_label.text(), "Error")
        missing = ImageItem(self.tmp / "missing.png")
        missing_card = ThumbnailCard(missing, thumb_size=140)
        self.assertEqual(missing_card.img_label.text(), "No Image")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DialogTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._originals = (QMessageBox.question, QMessageBox.warning)

        def fake(kind, answer):
            def show(*args, **kwargs):
                self.calls.append((kind,) + args[1:])
                return answer
            return staticmethod(show)

        QMessageBox.question = fake("question", QMessageBox.No)
        QMessageBox.warning = fake("warning", QMessageBox.Ok)

    def tearDown(self):
        QMessageBox.question, QMessageBox.warning = self._originals

    def test_confirm_with_unsaved_changes_text_and_default(self):
        self.assertFalse(confirm_with_unsaved_changes(None, "題", 3, "続行しますか？"))
        kind, title, text, buttons, default = self.calls[0]
        self.assertEqual((kind, title, text), ("question", "題", "アプリ内に未保存の変更が 3 枚あります。\n続行しますか？"))
        self.assertEqual(default, QMessageBox.No)

    def test_warn_failed_txt_creations_matches_previous_messages(self):
        failures = [(Path(f"/x/{i}.txt"), "denied") for i in range(7)]
        warn_failed_txt_creations(None, failures)
        warn_failed_txt_creations(None, failures[:1], note="該当画像は使えません。")
        details = "\n".join(f"{i}.txt: denied" for i in range(5))
        self.assertEqual(self.calls[0][1:], (
            "空txtを作成できませんでした", f"7 件のtxtを作成できませんでした。\n\n{details}"))
        self.assertEqual(self.calls[1][2],
                         "1 件のtxtを作成できませんでした。\n該当画像は使えません。\n\n0.txt: denied")


if __name__ == "__main__":
    unittest.main()
