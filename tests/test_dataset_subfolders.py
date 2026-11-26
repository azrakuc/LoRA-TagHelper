"""データセットのサブフォルダを、指定した階層まで読み込む（Issue #26）。

読み込む範囲（階層・隠しフォルダ・リンク）、同じ名前の画像の区別、サブフォルダありのバックアップと復元、
以前の（直下だけの）バックアップの復元、設定の保存、タブ1の「読み込む階層」を確かめる。
"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from tests.helpers import DUMMY_IMAGE_BYTES, CallRecorder, TempDirTestCase
from core.backup_manager import BACKUP_DIR_NAME, BACKUP_INFO_NAME, BackupManager, read_backup_depth
from core.config_manager import ConfigManager
from core.dataset import MAX_SCAN_DEPTH, DatasetModel, _is_folder_link, clamp_scan_depth, list_image_files

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False


class SubfolderTestCase(TempDirTestCase):
    def make_tree(self, captions, name="dataset"):
        """``{"sub/1.png": "a, b", "2.png": None}`` の形で、サブフォルダごと画像と txt を作る。"""
        root = self.tmp / name
        root.mkdir(parents=True, exist_ok=True)
        for relative, caption in captions.items():
            image = root / relative
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(DUMMY_IMAGE_BYTES)
            if caption is not None:
                image.with_suffix(".txt").write_text(caption, encoding="utf-8")
        return root

    def names(self, root, depth):
        return [path.relative_to(root).as_posix() for path in list_image_files(root, depth)]


class ListImageFilesDepthTest(SubfolderTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.make_tree({
            "10.png": None, "2.png": None,
            "a/1.png": None, "a/deep/1.png": None, "a/deep/deeper/1.png": None,
            "b10/1.png": None, "b2/1.png": None,
        })

    def test_depth_zero_is_the_folder_itself_only(self):
        self.assertEqual(self.names(self.root, 0), ["2.png", "10.png"])

    def test_each_depth_adds_one_level(self):
        self.assertEqual(self.names(self.root, 1), ["2.png", "10.png", "a/1.png", "b2/1.png", "b10/1.png"])
        self.assertEqual(self.names(self.root, 2), [
            "2.png", "10.png", "a/1.png", "a/deep/1.png", "b2/1.png", "b10/1.png"])
        self.assertEqual(self.names(self.root, 3)[-3:], ["a/deep/deeper/1.png", "b2/1.png", "b10/1.png"])

    def test_depth_is_clamped(self):
        self.assertEqual(MAX_SCAN_DEPTH, 5)
        self.assertEqual([clamp_scan_depth(v) for v in (-1, 0, 3, 5, 9, "2", "x", None)], [0, 0, 3, 5, 5, 2, 0, 0])
        self.assertEqual(self.names(self.root, -3), self.names(self.root, 0))

    def test_hidden_folders_are_never_read(self):
        self.make_tree({".hidden/1.png": None, f"{BACKUP_DIR_NAME}/x/1.png": None,
                        ".lora_taghelper_ai/1.png": None})
        self.assertFalse([name for name in self.names(self.root, 5) if name.startswith(".")])

    @unittest.skipUnless(sys.platform == "win32", "隠し属性は Windows だけ")
    def test_folders_with_the_hidden_attribute_are_not_read(self):
        self.make_tree({"secret/1.png": None})
        subprocess.run(["attrib", "+h", str(self.root / "secret")], check=True)
        self.assertNotIn("secret/1.png", self.names(self.root, 1))

    def test_folder_links_are_not_followed(self):
        outside = self.make_tree({"1.png": None}, name="outside")
        link = self.root / "link"
        try:
            if sys.platform == "win32":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                               check=True, capture_output=True)
            else:
                os.symlink(outside, link, target_is_directory=True)
        except (OSError, subprocess.CalledProcessError) as error:
            self.skipTest(f"リンクを作れません: {error}")
        self.assertNotIn("link/1.png", self.names(self.root, 2))

    def test_folder_link_check_works_without_the_windows_constant(self):
        # #34: stat.IO_REPARSE_TAG_MOUNT_POINT は Windows の Python にしかない。ない環境でも落ちず、
        # 普通のフォルダは False、シンボリックリンクは True を返す
        import core.dataset as dataset_module

        plain = self.make_tree({"1.png": None}, name="plain")
        with mock.patch.object(dataset_module, "_MOUNT_POINT_TAG", None):
            self.assertFalse(_is_folder_link(plain))
            if sys.platform != "win32":
                link = self.root / "symlink"
                try:
                    os.symlink(plain, link, target_is_directory=True)
                except OSError as error:
                    self.skipTest(f"リンクを作れません: {error}")
                self.assertTrue(_is_folder_link(link))

    def test_unreadable_subfolder_is_skipped_but_unreadable_root_raises(self):
        original = os.scandir

        def scandir(path):
            if os.path.basename(path) == "a":
                raise PermissionError("denied")
            return original(path)

        with mock.patch("core.dataset.os.scandir", scandir), self.assertLogs("core.dataset", "WARNING"):
            names = self.names(self.root, 2)
        self.assertNotIn("a/1.png", names)
        self.assertIn("b2/1.png", names)
        with self.assertRaises(OSError):
            list_image_files(self.tmp / "missing", 1)


class DatasetModelDepthTest(SubfolderTestCase):
    def test_same_file_names_in_different_folders_are_told_apart(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a", "b/1.png": "in b"})
        dataset = DatasetModel(str(root), depth=1)
        self.assertEqual([item.filename for item in dataset.items], ["1.png", "a/1.png", "b/1.png"])
        self.assertEqual([item.original_caption for item in dataset.items], ["root", "in a", "in b"])
        self.assertEqual(dataset.folder_count, 3)
        self.assertEqual(len(dataset.create_snapshot()), 3)

    def test_depth_zero_keeps_the_old_names(self):
        root = self.make_tree({"1.png": "x", "a/2.png": "y"})
        dataset = DatasetModel(str(root))
        self.assertEqual(dataset.depth, 0)
        self.assertEqual([item.filename for item in dataset.items], ["1.png"])
        self.assertEqual(dataset.folder_count, 1)

    def test_reload_without_depth_keeps_the_last_depth(self):
        root = self.make_tree({"1.png": "x", "a/2.png": "y"})
        dataset = DatasetModel()
        dataset.load(str(root), depth=1)
        dataset.load()
        self.assertEqual(len(dataset.items), 2)
        dataset.load(str(root), depth=0)
        self.assertEqual(len(dataset.items), 1)

    def test_missing_txt_is_created_in_subfolders_within_the_depth_only(self):
        root = self.make_tree({"1.png": None, "a/2.png": None, "a/b/3.png": None})
        dataset = DatasetModel()
        dataset.load(str(root), depth=1, create_missing_txt=True)
        self.assertEqual(dataset.created_txt_count, 2)
        self.assertTrue((root / "a" / "2.txt").is_file())
        self.assertFalse((root / "a" / "b" / "3.txt").exists())


class SubfolderBackupTest(SubfolderTestCase):
    def test_backup_keeps_the_folder_structure_and_records_the_depth(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a", "b/1.png": "in b"})
        dataset = DatasetModel(str(root), depth=1)
        backup = BackupManager().create_backup(dataset)
        self.assertEqual((backup / "1.txt").read_text(encoding="utf-8"), "root")
        self.assertEqual((backup / "a" / "1.txt").read_text(encoding="utf-8"), "in a")
        self.assertEqual((backup / "b" / "1.txt").read_text(encoding="utf-8"), "in b")
        self.assertEqual(read_backup_depth(backup), 1)

    def test_backup_before_empty_txt_uses_the_same_depth(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a", "a/2.png": None, "a/b/1.png": "deep"})
        backup = BackupManager().create_backup_before_empty_txt_creation(root, depth=1)
        self.assertEqual(sorted(p.relative_to(backup).as_posix() for p in backup.rglob("*.txt")),
                         ["1.txt", "a/1.txt"])
        self.assertEqual(read_backup_depth(backup), 1)

    def test_save_and_restore_round_trip_with_subfolders(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a", "b/1.png": "in b"})
        dataset = DatasetModel(str(root), depth=1)
        manager = BackupManager()
        for item in dataset.items:
            item.current_tags = ["changed"]
        result = manager.save_changes(dataset)
        self.assertEqual(result.success_count, 3)
        self.assertEqual((root / "a" / "1.txt").read_text(encoding="utf-8"), "changed")

        self.assertEqual(manager.restore_from_backup(result.backup_path, dataset), (3, 0))
        self.assertEqual([item.original_caption for item in dataset.items], ["root", "in a", "in b"])
        self.assertEqual(dataset.depth, 1)

    def test_restore_does_not_delete_txt_deeper_than_the_backup(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a"})
        manager = BackupManager()
        backup = manager.create_backup(DatasetModel(str(root), depth=0))
        dataset = DatasetModel(str(root), depth=1)
        (root / "1.txt").write_text("changed", encoding="utf-8")
        dataset.load()
        self.assertEqual(manager.restore_from_backup(backup, dataset), (1, 0))
        self.assertEqual((root / "1.txt").read_text(encoding="utf-8"), "root")
        self.assertEqual((root / "a" / "1.txt").read_text(encoding="utf-8"), "in a")

    def test_restore_deletes_txt_missing_from_the_backup_within_its_depth(self):
        root = self.make_tree({"1.png": "root", "a/1.png": "in a", "a/2.png": None})
        manager = BackupManager()
        dataset = DatasetModel(str(root), depth=1)
        backup = manager.create_backup(dataset)
        (root / "a" / "2.txt").write_text("created later", encoding="utf-8")
        dataset.load()
        manager.restore_from_backup(backup, dataset)
        self.assertFalse((root / "a" / "2.txt").exists())

    def test_old_flat_backup_restores_as_depth_zero(self):
        root = self.make_tree({"1.png": "now", "a/1.png": "in a"})
        old = root / BACKUP_DIR_NAME / "20260101_000000_000000"
        old.mkdir(parents=True)
        (old / "1.txt").write_text("old", encoding="utf-8")
        self.assertEqual(read_backup_depth(old), 0)
        dataset = DatasetModel(str(root), depth=1)
        self.assertEqual(BackupManager().restore_from_backup(old, dataset), (1, 0))
        self.assertEqual((root / "1.txt").read_text(encoding="utf-8"), "old")
        self.assertEqual((root / "a" / "1.txt").read_text(encoding="utf-8"), "in a")

    def test_restore_into_a_removed_subfolder_counts_as_failure(self):
        root = self.make_tree({"1.png": "root", "gone/1.png": "x"})
        manager = BackupManager()
        dataset = DatasetModel(str(root), depth=1)
        backup = manager.create_backup(dataset)
        (root / "gone" / "1.txt").unlink()
        (root / "gone" / "1.png").unlink()
        (root / "gone").rmdir()
        dataset.load()
        with self.assertLogs("core.backup_manager", "WARNING"):
            self.assertEqual(manager.restore_from_backup(backup, dataset), (1, 1))
        self.assertFalse((root / "gone").exists())

    def test_broken_backup_info_counts_as_depth_zero(self):
        backup = self.tmp / "b"
        backup.mkdir()
        (backup / BACKUP_INFO_NAME).write_text("{broken", encoding="utf-8")
        self.assertEqual(read_backup_depth(backup), 0)
        (backup / BACKUP_INFO_NAME).write_text(json.dumps({"depth": 99}), encoding="utf-8")
        self.assertEqual(read_backup_depth(backup), MAX_SCAN_DEPTH)


class ScanDepthConfigTest(TempDirTestCase):
    def test_default_is_zero_and_value_is_saved_and_clamped(self):
        path = self.tmp / "config.json"
        manager = ConfigManager(path)
        self.assertEqual(manager.dataset_scan_depth, 0)
        manager.dataset_scan_depth = 3
        manager.save()
        self.assertEqual(ConfigManager(path).dataset_scan_depth, 3)
        manager.config["ui_settings"]["dataset_scan_depth"] = "bad"
        self.assertEqual(manager.dataset_scan_depth, 0)
        manager.dataset_scan_depth = 42
        self.assertEqual(manager.dataset_scan_depth, MAX_SCAN_DEPTH)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DatasetViewDepthTest(SubfolderTestCase):
    def setUp(self):
        super().setUp()
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.views.dataset_view import DatasetView
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.dataset_scan_depth = 2
        self.dataset = DatasetModel()
        self.view = DatasetView(self.dataset, self.config)
        self.addCleanup(setattr, self, "view", None)

    def test_combo_lists_zero_to_five_and_shows_the_saved_depth(self):
        combo = self.view.combo_depth
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], [0, 1, 2, 3, 4, 5])
        self.assertEqual(combo.currentData(), 2)
        self.assertEqual(combo.itemText(0), "0（フォルダ直下のみ）")

    def test_choosing_a_depth_without_an_open_folder_only_saves_it(self):
        question = CallRecorder()   # MagicMock は、引数の親の部品を記録して持ち続ける（#41）
        with mock.patch("ui.views.dataset_view.QMessageBox.question", question):
            self.view._on_depth_selected(1)
        self.assertFalse(question.called)
        self.assertEqual(ConfigManager(self.tmp / "config.json").dataset_scan_depth, 1)

    def test_choosing_a_depth_with_an_open_folder_asks_and_reloads(self):
        from PySide6.QtWidgets import QMessageBox
        root = self.make_tree({"1.png": "x", "a/1.png": "y"})
        self.dataset.load(str(root), depth=2)
        with mock.patch("ui.views.dataset_view.QMessageBox.question", CallRecorder(QMessageBox.Yes)), \
                mock.patch.object(self.view, "load_folder") as load_folder:
            self.view._on_depth_selected(0)
        load_folder.assert_called_once_with(str(root))

    def test_declining_to_discard_unsaved_changes_does_not_reload(self):
        from PySide6.QtWidgets import QMessageBox
        root = self.make_tree({"1.png": "x"})
        self.dataset.load(str(root), depth=2)
        self.dataset.items[0].current_tags = ["edited"]
        answers = iter([QMessageBox.Yes, QMessageBox.No])
        with mock.patch("ui.views.dataset_view.QMessageBox.question",
                        CallRecorder(side_effect=lambda *a, **k: next(answers))), \
                mock.patch.object(self.view, "load_folder") as load_folder:
            self.view._on_depth_selected(0)
        load_folder.assert_not_called()

    def test_worker_body_loads_with_the_depth(self):
        from ui.views.dataset_view import _load_dataset_folder
        root = self.make_tree({"1.png": "x", "a/2.png": None, "a/b/3.png": None})
        backup = _load_dataset_folder(lambda *args: None, self.dataset, BackupManager(), root, 1)
        self.assertEqual([item.filename for item in self.dataset.items], ["1.png", "a/2.png"])
        self.assertEqual(read_backup_depth(backup), 1)
        self.assertTrue((root / "a" / "2.txt").is_file())


if __name__ == "__main__":
    unittest.main()
