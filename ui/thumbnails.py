"""Scaled thumbnail loading (QImageReader based) with optional LRU caches.

EXIF の回転情報は反映しない（ファイルに保存されたままの向きで表示する）。拡大画面・タブ3の
プレビュー・AI に送る画像（Pillow）と同じ向きにそろえるため。多くの LoRA 学習スクリプトも
回転を反映せずに読み込むので、タグ付けで見る向きと学習される向きが一致する（Issue #6）。
"""

from collections import OrderedDict
from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap


def load_scaled_image(path: Union[str, Path], box: int) -> QImage:
    """Decode ``path`` scaled to fit a ``box`` x ``box`` square (EXIF rotation is not applied).

    Scaling happens while decoding, so large photos are not fully decoded.
    Returns a null QImage if the file cannot be read.
    """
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
        self._entries[key] = value
        if self.limit is not None:
            while len(self._entries) > self.limit:
                self._entries.popitem(last=False)
        return value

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


__all__ = [
    "ThumbnailIconCache",
    "ThumbnailPixmapCache",
    "is_grayscale16",
    "load_scaled_image",
    "load_thumbnail_icon",
    "load_thumbnail_pixmap",
]
