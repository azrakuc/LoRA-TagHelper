"""Shared fixtures for characterization tests.

All file-system work happens inside a TemporaryDirectory so that the
repository's own config.json / history.json are never touched.

テストの書き方の規則（Issue #23・#35）:
- 画面の部品の後始末に ``addCleanup(x.deleteLater)`` を使わない。``deleteLater`` を呼ぶと持ち主が Qt 側に移るが、
  テストではそのあとイベントループが動かないので削除されず、部品がプロセスの終了まで残る（終了時に落ちる原因になる）。
  変数に ``None`` を入れるなどして参照を手放し、Python 側で消えるようにする。
"""

import gc
import struct
import sys
import tempfile
import unittest
import weakref
import zlib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# keyring の最初の初期化は、浅い場所（モジュールの読み込み時）で先に済ませる。テストの途中で初めて呼ばれると、
# そのときの呼び出し元（MainWindow など）が消えなくなる（Issue #25）。pydantic などがない環境では飛ばす
try:
    from core.ai_assist.settings import prepare_keyring
except ImportError:
    pass
else:
    prepare_keyring()

# Smallest valid PNG is not needed: the core layer only checks file suffixes.
DUMMY_IMAGE_BYTES = b"not-a-real-image"


PNG_GRAY = 0
PNG_RGB = 2
PNG_GRAY_ALPHA = 4
_PNG_CHANNELS = {PNG_GRAY: 1, PNG_RGB: 3, PNG_GRAY_ALPHA: 2}


def write_png16(path, width, height, pixel, color_type=PNG_GRAY):
    """Write a 16-bit-per-channel PNG without Pillow (Pillow cannot save every 16-bit mode).

    ``pixel(x, y)`` returns a tuple of 0-65535 values, one per channel of ``color_type``.
    """
    fmt = ">" + "H" * _PNG_CHANNELS[color_type]
    raw = b"".join(
        b"\x00" + b"".join(struct.pack(fmt, *pixel(x, y)) for x in range(width))
        for y in range(height)
    )

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 16, color_type, 0, 0, 0)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    )
    return Path(path)


class TempDirTestCase(unittest.TestCase):
    """TestCase that provides ``self.tmp`` (a Path to an empty directory)."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def make_dataset_folder(self, captions, name="dataset"):
        """Create image files and optional sidecar txt files.

        ``captions`` maps an image filename to its caption text, or to ``None``
        when the image must not have a sidecar txt file.
        Text values may also be ``bytes`` to write raw encoded content.
        """
        folder = self.tmp / name
        folder.mkdir(parents=True, exist_ok=True)
        for image_name, caption in captions.items():
            image_path = folder / image_name
            image_path.write_bytes(DUMMY_IMAGE_BYTES)
            if caption is None:
                continue
            txt_path = image_path.with_suffix(".txt")
            if isinstance(caption, bytes):
                txt_path.write_bytes(caption)
            else:
                txt_path.write_text(caption, encoding="utf-8")
        return folder


def _is_qt_object(value) -> bool:
    """value が QObject（部品など）か。PySide6 を読み込んでいなければ False（画面のないテストでも使える）。"""
    qt_core = sys.modules.get("PySide6.QtCore")
    return qt_core is not None and isinstance(value, qt_core.QObject)


class CallRecorder:
    """テストで差し替える関数（ダイアログなど）の代わり。呼び出しの引数を記録し、return_value を返す。

    ``mock.MagicMock`` で差し替えると、呼び出しの記録（call_args_list）が、引数で渡された親の部品を持ち続ける。
    MagicMock はそれ自体が循環参照を持つので、その部品が GC まで消えなくなる（#41）。
    ここでは、QObject（親の部品など）は ``None`` に置き換えて記録し、持たない。
    side_effect を渡すと、呼ばれるたびに side_effect(*args, **kwargs) の戻り値を返す。
    """

    def __init__(self, return_value=None, side_effect=None):
        self.return_value = return_value
        self.side_effect = side_effect
        self.calls = []   # [(args, kwargs)]。QObject は None

    def __call__(self, *args, **kwargs):
        self.calls.append((tuple(None if _is_qt_object(v) else v for v in args),
                           {k: None if _is_qt_object(v) else v for k, v in kwargs.items()}))
        if self.side_effect is not None:
            return self.side_effect(*args, **kwargs)
        return self.return_value

    @property
    def called(self) -> bool:
        return bool(self.calls)

    @property
    def last_args(self) -> tuple:
        return self.calls[-1][0]


class _Marker:
    """caller_is_released_without_gc の目印（弱参照を作れるオブジェクト）。"""


def caller_is_released_without_gc(call) -> bool:
    """call() を呼んだ関数のローカル変数が、関数を抜けたら GC なしで消えるか（#40）。

    call() の中で、例外のトレースバックが循環参照になると、実行状態（フレーム）は呼び出し元を順に持つので、
    呼び出し元のローカル変数（画面部品など）が、GC が走るまで消えなくなる。目印を持つ関数の中で call() を呼び、
    自動の GC を止めたまま、関数を抜けた時点で目印が消えたかを返す。
    """
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        def caller():
            marker = _Marker()
            call()
            return weakref.ref(marker)
        return caller()() is None
    finally:
        if was_enabled:
            gc.enable()
