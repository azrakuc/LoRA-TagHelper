"""Scaled thumbnail loading (QImageReader based) with an optional LRU icon cache."""

from collections import OrderedDict
from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap


def load_scaled_image(path: Union[str, Path], box: int) -> QImage:
    """Decode ``path`` scaled to fit a ``box`` x ``box`` square (EXIF rotation applied).

    Scaling happens while decoding, so large photos are not fully decoded.
    Returns a null QImage if the file cannot be read.
    """
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() and size.height():
        scale = min(box / size.width(), box / size.height())
        reader.setScaledSize(QSize(
            max(1, round(size.width() * scale)),
            max(1, round(size.height() * scale)),
        ))
    return reader.read()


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


class ThumbnailIconCache:
    """Cache thumbnail icons per (path, mtime, size, box).

    A changed file is reloaded automatically. ``limit=None`` keeps every entry;
    otherwise the least recently used entries are dropped beyond ``limit``.
    """

    def __init__(self, box: int, limit: Optional[int] = None, fit_to_box: bool = False):
        self.box = box
        self.limit = limit
        self.fit_to_box = fit_to_box
        self._icons: "OrderedDict[tuple, QIcon]" = OrderedDict()

    def icon(self, path: Union[str, Path]) -> QIcon:
        """Return the cached icon, loading it if needed. Missing files give an empty icon."""
        path = Path(path)
        try:
            stat = path.stat()
        except OSError:
            return QIcon()
        key = (str(path), stat.st_mtime_ns, stat.st_size, self.box)
        icon = self._icons.get(key)
        if icon is not None:
            self._icons.move_to_end(key)
            return icon
        icon = load_thumbnail_icon(path, self.box, self.fit_to_box)
        self._icons[key] = icon
        if self.limit is not None:
            while len(self._icons) > self.limit:
                self._icons.popitem(last=False)
        return icon

    def clear(self) -> None:
        self._icons.clear()

    def __len__(self) -> int:
        return len(self._icons)


__all__ = ["ThumbnailIconCache", "load_scaled_image", "load_thumbnail_icon"]
