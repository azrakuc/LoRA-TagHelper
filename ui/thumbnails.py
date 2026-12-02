"""Scaled thumbnail loading (QImageReader based) with optional LRU caches.

EXIF の回転情報は反映しない（ファイルに保存されたままの向きで表示する）。拡大画面・タブ3の
プレビュー・AI に送る画像（Pillow）と同じ向きにそろえるため。多くの LoRA 学習スクリプトも
回転を反映せずに読み込むので、タグ付けで見る向きと学習される向きが一致する（Issue #6）。
"""

import atexit
import logging
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, Optional, Sequence, Union

import shiboken6
from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap

from core.thumbnail_disk_cache import ThumbnailDiskCache
from ui.workers import FunctionWorker, start_worker

logger = logging.getLogger(__name__)

# 一覧のサムネイルを並べて読むスレッドの数（デコードは Qt の中で GIL を手放すので、コア数に比例して速くなる）
THUMBNAIL_THREADS = max(2, min(8, os.cpu_count() or 4))


# ディスクのキャッシュ（core/thumbnail_disk_cache.py）。None なら使わない。アプリの起動だけが設定する
# （テストは今までどおり、毎回ファイルから読む）
_disk_cache: Optional[ThumbnailDiskCache] = None


def configure_disk_cache(directory: Optional[Union[str, Path]]) -> Optional[ThumbnailDiskCache]:
    """サムネイルのディスクのキャッシュの置き場所を決める（None で使わない）。作ったキャッシュを返す。"""
    global _disk_cache
    _disk_cache = ThumbnailDiskCache(directory) if directory is not None else None
    return _disk_cache


def get_disk_cache() -> Optional[ThumbnailDiskCache]:
    return _disk_cache


def load_scaled_image(path: Union[str, Path], box: int) -> QImage:
    """Decode ``path`` scaled to fit a ``box`` x ``box`` square (EXIF rotation is not applied).

    Scaling happens while decoding, so large photos are not fully decoded.
    Returns a null QImage if the file cannot be read.

    ディスクのキャッシュが有効なら、縮小した画像を残し、2 回目からはそれを読む（スレッドから呼べる）。
    キャッシュが読めない・書けないときは、ないときと同じに読み込む。
    """
    cache = _disk_cache
    key = cache.key_for(path, box) if cache is not None else None
    if key is not None:
        cached = cache.cached_path(key)
        if cached is not None:
            image = QImage(str(cached))
            if not image.isNull():
                return image
    image = _decode_scaled_image(path, box)
    if key is not None and not image.isNull():
        temp = cache.temp_path_for(key)
        if image.save(str(temp), "PNG"):
            cache.commit(key, temp)
        else:
            temp.unlink(missing_ok=True)
    return image


def _decode_scaled_image(path: Union[str, Path], box: int) -> QImage:
    reader = QImageReader(str(path))
    reader.setAutoTransform(False)
    size = reader.size()
    if size.isValid() and size.width() and size.height():
        scale = min(box / size.width(), box / size.height())
        reader.setScaledSize(QSize(
            max(1, round(size.width() * scale)),
            max(1, round(size.height() * scale)),
        ))
    return reader.read()


def is_grayscale16(path: Union[str, Path]) -> bool:
    """16ビットのグレースケール画像（透過なし）なら True。ファイルの先頭だけを読み、デコードしない。

    この形式は Pillow で RGB に変換すると、ほぼ真っ白になる（Issue #9）。Pillow で読み込む
    学習スクリプトでも同じことが起こり得るため、集計・確認で知らせる。透過ありの16ビット
    グレースケールや16ビットのカラー画像は、Pillow でも正しく読める。
    """
    return QImageReader(str(path)).imageFormat() == QImage.Format_Grayscale16


def load_thumbnail_image(path: Union[str, Path], box: int, oversample: int = 1) -> QImage:
    """load_thumbnail_pixmap と同じ縮小を、QImage のまま行う（スレッドから呼べる）。読めなければ null の QImage。"""
    image = load_scaled_image(path, box * max(1, oversample))
    if image.isNull():
        return image
    if max(image.width(), image.height()) != box:
        image = image.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


def load_thumbnail_pixmap(path: Union[str, Path], box: int, oversample: int = 1) -> QPixmap:
    """QPixmap that fits in ``box`` x ``box``; a null QPixmap if unreadable.

    ``oversample`` > 1 decodes at that multiple of ``box`` and then smooth-scales down,
    which gives a sharper result for small thumbnails (as the old Pillow loader did).
    The result always fits the box, even if the decoder could not report the original size.
    """
    image = load_scaled_image(path, box * max(1, oversample))
    if image.isNull():
        return QPixmap()
    pixmap = QPixmap.fromImage(image)
    if max(pixmap.width(), pixmap.height()) != box:
        pixmap = pixmap.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pixmap


def load_thumbnail_icon(path: Union[str, Path], box: int, fit_to_box: bool = False) -> QIcon:
    """QIcon of the scaled image; empty QIcon if unreadable.

    ``fit_to_box`` additionally scales the result into the box (used when the decoder
    could not report the original size and returned a full-size image).
    """
    image = load_scaled_image(path, box)
    if image.isNull():
        return QIcon()
    pixmap = QPixmap.fromImage(image)
    if fit_to_box:
        pixmap = pixmap.scaled(box, box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return QIcon(pixmap)


class _ThumbnailCache:
    """Cache per (path, mtime, size, box). A changed file is reloaded automatically.

    ``limit=None`` keeps every entry; otherwise the least recently used entries are dropped
    beyond ``limit``. Subclasses implement ``_load`` and ``_missing``.
    """

    def __init__(self, box: int, limit: Optional[int] = None):
        self.box = box
        self.limit = limit
        self._entries: "OrderedDict[tuple, object]" = OrderedDict()

    def _load(self, path: Path):
        raise NotImplementedError

    def _missing(self):
        raise NotImplementedError

    def _peek(self, path: Union[str, Path]):
        """読み込み済みの値を返す。まだなら None（読み込まない）。ファイルがなければ「空」の値を返す。"""
        path = Path(path)
        try:
            stat = path.stat()
        except OSError:
            return self._missing()
        value = self._entries.get((str(path), stat.st_mtime_ns, stat.st_size, self.box))
        if value is not None:
            self._entries.move_to_end((str(path), stat.st_mtime_ns, stat.st_size, self.box))
        return value

    def _get(self, path: Union[str, Path]):
        path = Path(path)
        try:
            stat = path.stat()
        except OSError:
            return self._missing()
        key = (str(path), stat.st_mtime_ns, stat.st_size, self.box)
        value = self._entries.get(key)
        if value is not None:
            self._entries.move_to_end(key)
            return value
        value = self._load(path)
        self._store(key, value)
        return value

    def _store(self, key: tuple, value) -> None:
        self._entries[key] = value
        if self.limit is not None:
            while len(self._entries) > self.limit:
                self._entries.popitem(last=False)

    def put(self, path: Union[str, Path], value) -> None:
        """別のところで読み込んだ値を入れる（ファイルが読めなければ何もしない）。"""
        path = Path(path)
        try:
            stat = path.stat()
        except OSError:
            return
        self._store((str(path), stat.st_mtime_ns, stat.st_size, self.box), value)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


class ThumbnailIconCache(_ThumbnailCache):
    """QIcon thumbnails (list and table rows). Missing files give an empty icon."""

    def __init__(self, box: int, limit: Optional[int] = None, fit_to_box: bool = False):
        super().__init__(box, limit)
        self.fit_to_box = fit_to_box

    def _load(self, path: Path) -> QIcon:
        return load_thumbnail_icon(path, self.box, self.fit_to_box)

    def _missing(self) -> QIcon:
        return QIcon()

    def icon(self, path: Union[str, Path]) -> QIcon:
        """Return the cached icon, loading it if needed. Missing files give an empty icon."""
        return self._get(path)

    def cached_icon(self, path: Union[str, Path]) -> Optional[QIcon]:
        """Return the icon if it is already loaded, else None (nothing is loaded). Missing files give an empty icon."""
        return self._peek(path)


class ThumbnailPixmapCache(_ThumbnailCache):
    """QPixmap thumbnails (thumbnail cards). Missing or unreadable files give a null pixmap."""

    def __init__(self, box: int, limit: Optional[int] = None, oversample: int = 2):
        super().__init__(box, limit)
        self.oversample = oversample

    def _load(self, path: Path) -> QPixmap:
        return load_thumbnail_pixmap(path, self.box, self.oversample)

    def _missing(self) -> QPixmap:
        return QPixmap()

    def pixmap(self, path: Union[str, Path]) -> QPixmap:
        return self._get(path)

    def cached_pixmap(self, path: Union[str, Path]) -> Optional[QPixmap]:
        """読み込み済みなら返す。まだなら None（読み込まない）。ファイルがなければ null の QPixmap。"""
        return self._peek(path)


class ThumbnailLoadToken:
    """非同期の読み込み 1 回分の目印。cancel() すると、まだ読んでいない画像は読まず、結果も使われない。"""

    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class ThumbnailLoadWorker(FunctionWorker):
    """画像を並べて読み、一覧の順に image_ready で渡す（画面の部品に触らない）。"""

    image_ready = Signal(object, int, QImage)   # (token, paths の中の番号, 読み込んだ画像。読めなければ null)

    def __init__(self, token: ThumbnailLoadToken, paths: Sequence[str], box: int, oversample: int):
        super().__init__(_unused_function)   # 自分のメソッドを渡すと、自分を持つ循環になるので、run を置き換える
        self.token = token
        self._paths = list(paths)
        self._box = box
        self._oversample = oversample

    def run(self) -> None:
        try:
            self._load_all()
        except Exception as error:
            self.finished.emit(None, str(error))
            return
        self.finished.emit(None, "")

    def _load_all(self) -> None:
        token = self.token

        def load(entry):
            index, path = entry
            if token.cancelled:
                return index, QImage()
            return index, load_thumbnail_image(path, self._box, self._oversample)

        with ThreadPoolExecutor(THUMBNAIL_THREADS) as pool:
            for index, image in pool.map(load, enumerate(self._paths)):
                if token.cancelled:
                    return
                self.image_ready.emit(token, index, image)


def _unused_function(report_progress):
    raise NotImplementedError


class ThumbnailLoader(QObject):
    """画像を別のスレッドで並べて読む窓口。アプリに 1 つ（get_thumbnail_loader）。

    スレッドの持ち主を、画面の部品ではなくこのオブジェクトにする。一覧が作り直されたり、部品が消えたり
    しても、読み込み中のスレッドが先に壊れない（読み込み中のスレッドが消えると、Qt が異常終了する）。

    読み込み中は、Python の自動のごみ回収（GC）が止まる（``start_worker`` が止め、すべて終わったら GUI
    スレッドで戻す。理由は ``ui/workers.py`` の ``_GcPause``）。
    """

    def __init__(self) -> None:
        super().__init__()
        self._running: Dict[QThread, ThumbnailLoadWorker] = {}

    def start(self, paths: Sequence[str], box: int, oversample: int,
              on_image: Callable[[object, int, QImage], None]) -> ThumbnailLoadToken:
        """paths を読み始める。画像が 1 枚読めるたびに on_image(token, 番号, 画像) が GUI スレッドで呼ばれる。
        on_image は QObject のメソッドを渡すこと（部品が消えると、つなぎも自動で切れる）。"""
        token = ThumbnailLoadToken()
        worker = ThumbnailLoadWorker(token, paths, box, oversample)
        worker.image_ready.connect(on_image)
        thread = start_worker(self, worker, on_finished=self._on_worker_finished,
                              on_thread_finished=self._on_thread_finished)
        self._running[thread] = worker
        return token

    def _on_worker_finished(self, _result, error: str) -> None:
        if error:
            logger.warning("サムネイルの読み込みを途中でやめました: %s", error)

    def _forget_finished_threads(self) -> None:
        """終わったスレッド（後片付けで消えたものも）を一覧から外す。

        送り手（``sender()``）では見分けない。重いときは、スレッドの後片付け（``deleteLater``）がこの処理より
        先に動き、送り手がもう分からない（``None``）。それで一覧から外れず、``stop_all`` が消えたスレッドを
        待とうとしてエラーになっていた。
        """
        for thread in list(self._running):
            if not shiboken6.isValid(thread) or thread.isFinished():
                del self._running[thread]

    def _on_thread_finished(self) -> None:
        self._forget_finished_threads()

    def stop_all(self, timeout_ms: int = 10000) -> None:
        """読み込み中のものをやめさせ、スレッドが終わるのを待つ（アプリの終了前に呼ぶ）。

        スレッドを止める合図（``quit``）は、ここで直接送る。``start_worker`` では、worker の終わりから
        ``quit`` が GUI スレッドのイベントループ経由で届くが、終了時（atexit）はイベントループが回らないので
        届かず、スレッドが動いたまま壊されて、プロセスが異常終了していた（v0.14.4）。
        """
        running = list(self._running.items())
        for _thread, worker in running:
            worker.token.cancel()
        for thread, _worker in running:
            if shiboken6.isValid(thread):   # 後片付けで消えたスレッドは、もう終わっている
                thread.quit()               # 読み終える（やめる）と、スレッドのイベントループを抜ける
                thread.wait(timeout_ms)


_loader: Optional[ThumbnailLoader] = None


def get_thumbnail_loader() -> ThumbnailLoader:
    """アプリで共通の ThumbnailLoader（GUI スレッドで最初に呼ぶこと）。終了時に、読み込み中のスレッドの終わりを待つ。"""
    global _loader
    if _loader is None:
        _loader = ThumbnailLoader()
        atexit.register(_loader.stop_all)
    return _loader


__all__ = [
    "THUMBNAIL_THREADS",
    "ThumbnailIconCache",
    "ThumbnailLoadToken",
    "ThumbnailLoader",
    "ThumbnailPixmapCache",
    "get_thumbnail_loader",
    "is_grayscale16",
    "configure_disk_cache",
    "get_disk_cache",
    "load_scaled_image",
    "load_thumbnail_icon",
    "load_thumbnail_image",
    "load_thumbnail_pixmap",
]
