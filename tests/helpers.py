"""Shared fixtures for characterization tests.

All file-system work happens inside a TemporaryDirectory so that the
repository's own config.json / history.json are never touched.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Smallest valid PNG is not needed: the core layer only checks file suffixes.
DUMMY_IMAGE_BYTES = b"not-a-real-image"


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
