"""Characterization tests for core.dataset."""

import unittest
from pathlib import Path

from tests.helpers import TempDirTestCase
from core.dataset import DatasetModel, ImageItem, list_image_files, natural_sort_key


class ListImageFilesTest(TempDirTestCase):
    def test_lists_supported_files_in_natural_order(self):
        folder = self.make_dataset_folder({"10.PNG": None, "2.jpg": "x", "a.txt.webp": None})
        (folder / "notes.md").write_text("x", encoding="utf-8")
        (folder / "dir.png").mkdir()
        self.assertEqual([path.name for path in list_image_files(folder)],
                         ["2.jpg", "10.PNG", "a.txt.webp"])
        self.assertEqual(list_image_files(str(folder)), list_image_files(folder))


class NaturalSortKeyTest(unittest.TestCase):
    def test_numbers_sort_numerically_and_text_case_insensitively(self):
        names = ["img (10).png", "img (2).png", "IMG (1).png"]
        self.assertEqual(sorted(names, key=natural_sort_key),
                         ["IMG (1).png", "img (2).png", "img (10).png"])

    def test_path_uses_name_only(self):
        self.assertEqual(natural_sort_key(Path("z/dir/a1.png")), natural_sort_key("a1.png"))


class ImageItemTest(TempDirTestCase):
    def test_loads_utf8_caption(self):
        folder = self.make_dataset_folder({"a.png": " 1girl, 笑顔 ,smile \n"})
        item = ImageItem(folder / "a.png")
        self.assertTrue(item.has_txt)
        self.assertEqual(item.original_caption, "1girl, 笑顔 ,smile")
        self.assertEqual(item.original_tags, ["1girl", "笑顔", "smile"])
        self.assertEqual(item.current_tags, item.original_tags)
        self.assertIsNot(item.current_tags, item.original_tags)
        self.assertFalse(item.is_modified)
        self.assertEqual(item.filename, "a.png")
        self.assertEqual(item.txt_path, folder / "a.txt")

    def test_falls_back_to_cp932(self):
        folder = self.make_dataset_folder({"a.png": "笑顔, smile".encode("cp932")})
        item = ImageItem(folder / "a.png")
        self.assertTrue(item.has_txt)
        self.assertEqual(item.original_tags, ["笑顔", "smile"])

    def test_unreadable_txt_is_logged_and_treated_as_missing(self):
        folder = self.make_dataset_folder({"a.png": None})
        (folder / "a.txt").mkdir()  # exists but cannot be opened as a file
        item_path = folder / "a.png"
        # is_file() is False for a directory, so force the read path.
        with self.assertLogs("core.dataset", level="WARNING") as logs:
            item = ImageItem.__new__(ImageItem)
            item.image_path = item_path
            item.txt_path = folder / "a.txt"
            item.has_txt = True
            item.deleted_tags, item.removed_always_tags, item.is_checked = [], [], False
            item._load_txt()
        self.assertIn("txt読み込みエラー", logs.output[0])
        self.assertFalse(item.has_txt)
        self.assertEqual(item.current_tags, [])

    def test_without_txt(self):
        folder = self.make_dataset_folder({"a.png": None})
        item = ImageItem(folder / "a.png")
        self.assertFalse(item.has_txt)
        self.assertEqual(item.original_tags, [])
        self.assertEqual(item.current_caption, "")

    def test_modification_and_caption(self):
        folder = self.make_dataset_folder({"a.png": "a, b"})
        item = ImageItem(folder / "a.png")
        item.current_tags = ["b", "a"]
        self.assertTrue(item.is_modified)
        self.assertEqual(item.current_caption, "b, a")

    def test_snapshot_round_trip(self):
        folder = self.make_dataset_folder({"a.png": "a, b"})
        item = ImageItem(folder / "a.png")
        item.is_checked = True
        item.deleted_tags = ["x"]
        snapshot = item.to_snapshot()
        self.assertEqual(snapshot, {
            "current_tags": ["a", "b"], "is_checked": True,
            "deleted_tags": ["x"], "removed_always_tags": [],
        })
        item.current_tags.append("c")
        item.is_checked = False
        item.deleted_tags.append("y")
        self.assertEqual(snapshot["current_tags"], ["a", "b"])
        item.restore_snapshot(snapshot)
        self.assertEqual(item.current_tags, ["a", "b"])
        self.assertTrue(item.is_checked)
        self.assertEqual(item.deleted_tags, ["x"])

    def test_restore_empty_snapshot_uses_defaults(self):
        folder = self.make_dataset_folder({"a.png": "a"})
        item = ImageItem(folder / "a.png")
        item.is_checked = True
        item.restore_snapshot({})
        self.assertEqual(item.current_tags, [])
        self.assertFalse(item.is_checked)


class DatasetModelTest(TempDirTestCase):
    def test_loads_only_supported_images_in_natural_order(self):
        folder = self.make_dataset_folder({
            "10.png": "a", "2.JPG": "b", "1.webp": None, "x.bmp": "c", "y.gif": "d", "z.jpeg": "e",
        })
        (folder / "note.txt").write_text("ignored", encoding="utf-8")
        (folder / "sub").mkdir()
        (folder / "sub" / "3.png").write_bytes(b"x")
        dataset = DatasetModel(str(folder))
        self.assertEqual([item.filename for item in dataset.items],
                         ["1.webp", "2.JPG", "10.png", "x.bmp", "y.gif", "z.jpeg"])
        self.assertEqual(dataset.total_images, 6)
        self.assertEqual(dataset.total_with_txt, 5)

    def test_missing_or_empty_folder(self):
        self.assertEqual(DatasetModel().items, [])
        self.assertEqual(DatasetModel(str(self.tmp / "missing")).items, [])
        self.assertIsNone(DatasetModel().folder_path)

    def test_create_missing_txt_creates_empty_files_only(self):
        folder = self.make_dataset_folder({"1.png": "keep", "2.png": None})
        dataset = DatasetModel()
        progress = []
        dataset.load(str(folder), create_missing_txt=True,
                     progress_callback=lambda *args: progress.append(args))
        self.assertEqual(dataset.created_txt_count, 1)
        self.assertEqual((folder / "1.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual((folder / "2.txt").read_text(encoding="utf-8"), "")
        self.assertTrue(all(item.has_txt for item in dataset.items))
        self.assertEqual(progress, [("画像確認・不足txt作成中", 1, 2), ("画像確認・不足txt作成中", 2, 2)])

    def test_load_without_create_does_not_write(self):
        folder = self.make_dataset_folder({"1.png": None})
        DatasetModel(str(folder))
        self.assertFalse((folder / "1.txt").exists())

    def test_total_modified(self):
        folder = self.make_dataset_folder({"1.png": "a", "2.png": "b", "3.png": None})
        dataset = DatasetModel(str(folder))
        self.assertEqual(dataset.total_modified, 0)
        dataset.items[0].current_tags = ["x"]
        dataset.items[2].current_tags = ["y"]
        self.assertEqual(dataset.total_modified, 2)

    def test_dataset_snapshot_round_trip(self):
        folder = self.make_dataset_folder({"1.png": "a", "2.png": "b"})
        dataset = DatasetModel(str(folder))
        snapshot = dataset.create_snapshot()
        self.assertEqual(set(snapshot), {str(item.image_path) for item in dataset.items})
        dataset.items[0].current_tags = ["changed"]
        dataset.restore_snapshot(snapshot)
        self.assertEqual(dataset.items[0].current_tags, ["a"])

    def test_reload_resets_counters(self):
        folder = self.make_dataset_folder({"1.png": None})
        dataset = DatasetModel()
        dataset.load(str(folder), create_missing_txt=True)
        self.assertEqual(dataset.created_txt_count, 1)
        dataset.load()
        self.assertEqual(dataset.created_txt_count, 0)
        self.assertEqual(dataset.failed_txt_creations, [])


if __name__ == "__main__":
    unittest.main()
