"""Characterization tests for core.dataset."""

import unittest
import unittest.mock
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

    def test_matches_the_previous_listing_method_on_awkward_names(self):
        # v0.14.2: scandir に変えても、対象・並び順は、iterdir + Path で数えた結果と同じ
        names = ["(10).PNG", "(2).png", "a.JPEG", "A1.webp", "a10.gif", "a2.bmp", ".png", "..png", "x.tar.png",
                 "noext", "trail.", "日本語 (3).png", "日本語 (11).png", "z.txt"]
        folder = self.make_dataset_folder({name: None for name in names})
        (folder / "dir.png").mkdir()
        expected = [path for path in sorted(folder.iterdir(), key=natural_sort_key)
                    if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}]
        self.assertEqual(list_image_files(folder), expected)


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

    def test_caption_text_equals_what_text_mode_reading_gives(self):
        # v0.14.2: バイトで読んで自分で変換するようにしたが、改行・BOM・文字コードの扱いは今までと同じ
        samples = {
            "crlf.png": b"a, b\r\nc, d\r\n",
            "cr.png": b"a, b\rc\r",
            "lf.png": b"a\nb\n",
            "bom.png": b"\xef\xbb\xbfa, b",
            "sjis.png": "笑顔,\r\nsmile".encode("cp932"),
            "empty.png": b"",
        }
        folder = self.make_dataset_folder(samples)
        for name in samples:
            txt = (folder / name).with_suffix(".txt")
            with open(txt, "r", encoding="cp932" if name == "sjis.png" else "utf-8") as f:
                expected = f.read()
            item = ImageItem(folder / name)
            self.assertEqual(item.original_caption, expected.strip(), name)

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

    def test_exchange_snapshot_swaps_without_copying(self):
        folder = self.make_dataset_folder({"a.png": "a, b"})
        item = ImageItem(folder / "a.png")
        before = item.to_snapshot()
        item.current_tags.append("c")
        item.is_checked = True
        current_list = item.current_tags
        previous = item.exchange_snapshot(before)
        self.assertEqual(previous, {
            "current_tags": ["a", "b", "c"], "is_checked": True,
            "deleted_tags": [], "removed_always_tags": [],
        })
        self.assertIs(previous["current_tags"], current_list)        # handed over, not copied
        self.assertIs(item.current_tags, before["current_tags"])
        self.assertEqual(item.current_tags, ["a", "b"])
        self.assertFalse(item.is_checked)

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

    def test_parallel_load_matches_loading_each_item_alone(self):
        # v0.14.2: txt を並べて読んでも、1 枚ずつ ImageItem を作った結果・進み具合の順序と同じ
        captions = {f"{n}.png": f"tag{n}, 笑顔, smile" for n in range(1, 61)}
        captions["7.png"] = "笑顔, cp932".encode("cp932")
        captions["8.png"] = None
        captions["9.png"] = b"\x81\x20"  # UTF-8 でも CP932 でも読めない
        folder = self.make_dataset_folder(captions)
        progress = []
        dataset = DatasetModel()
        with self.assertLogs("core.dataset", "WARNING") as logs:
            dataset.load(str(folder), progress_callback=lambda *args: progress.append(args))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("txt読み込みエラー", logs.output[0])
        self.assertEqual(progress, [("画像確認・不足txt作成中", n, 60) for n in range(1, 61)])
        self.assertEqual([item.filename for item in dataset.items],
                         [path.name for path in list_image_files(folder)])
        with self.assertLogs("core.dataset", "WARNING"):
            alone = [ImageItem(item.image_path, folder) for item in dataset.items]
        for loaded, expected in zip(dataset.items, alone):
            self.assertEqual(loaded.__dict__, expected.__dict__, loaded.filename)
        self.assertFalse(dataset.items[[i.filename for i in dataset.items].index("9.png")].has_txt)

    def test_failed_txt_creations_are_collected_in_image_order(self):
        folder = self.make_dataset_folder({"1.png": None, "2.png": None, "3.png": None})
        original_open = Path.open

        def failing_open(path, *args, **kwargs):
            if path.name == "2.txt":
                raise PermissionError("denied")
            return original_open(path, *args, **kwargs)

        dataset = DatasetModel()
        with unittest.mock.patch.object(Path, "open", failing_open):
            dataset.load(str(folder), create_missing_txt=True)
        self.assertEqual(dataset.created_txt_count, 2)
        self.assertEqual(dataset.failed_txt_creations, [(folder / "2.txt", "denied")])
        self.assertEqual([item.has_txt for item in dataset.items], [True, False, True])

    def test_load_without_create_does_not_write(self):
        folder = self.make_dataset_folder({"1.png": None})
        DatasetModel(str(folder))
        self.assertFalse((folder / "1.txt").exists())

    def test_differs_from_snapshot_equals_comparing_two_snapshots(self):
        # v0.14.2: Undo に積むかの判断を、新しい辞書を作らずに行う。結果は「create_snapshot() != 前の状態」と同じ
        folder = self.make_dataset_folder({f"{n}.png": f"a{n}, b, c" for n in range(1, 9)})
        dataset = DatasetModel(str(folder))
        before = dataset.create_snapshot()
        self.assertFalse(dataset.differs_from_snapshot(before))
        changes = {
            "tags": lambda: dataset.items[3].current_tags.append("x"),
            "tags replaced": lambda: setattr(dataset.items[0], "current_tags", ["z"]),
            "checked": lambda: setattr(dataset.items[5], "is_checked", True),
            "deleted": lambda: dataset.items[2].deleted_tags.append("gone"),
            "removed always": lambda: dataset.items[7].removed_always_tags.append("gone"),
        }
        for name, change in changes.items():
            dataset.restore_snapshot(before)
            self.assertFalse(dataset.differs_from_snapshot(before), name)
            change()
            self.assertTrue(dataset.differs_from_snapshot(before), name)
            self.assertEqual(dataset.differs_from_snapshot(before), dataset.create_snapshot() != before, name)
        dataset.restore_snapshot(before)
        dataset.items.pop()  # 画像が減った
        self.assertTrue(dataset.differs_from_snapshot(before))
        self.assertEqual(dataset.create_snapshot() != before, True)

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
