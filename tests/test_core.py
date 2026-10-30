import unittest
import tempfile
import shutil
from pathlib import Path

from core.tag_parser import parse_tags, format_tags, deduplicate_tags, remove_exact_tag, strip_tag_weight
from core.dataset import DatasetModel, ImageItem
from core.tag_cleaner import TagCleaner
from core.config_manager import ConfigManager
from core.backup_manager import BackupManager
from core.history_manager import HistoryManager


class TestCoreLogic(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_tag_parser_exact_match(self):
        tags_str = "masterpiece, best quality, 1girl, solo, smile, high quality, 1girls, smiling"
        tags = parse_tags(tags_str)
        self.assertEqual(len(tags), 8)
        
        # 完全一致削除のテスト (1girlを削除しても1girlsやsmilingは残る)
        cleaned = remove_exact_tag(tags, "1girl")
        self.assertNotIn("1girl", cleaned)
        self.assertIn("1girls", cleaned)
        self.assertIn("smile", cleaned)

        # 重複タグの整理テスト (順序維持)
        dup_tags = ["1girl", "solo", "1girl", "smile", "solo"]
        deduped = deduplicate_tags(dup_tags)
        self.assertEqual(deduped, ["1girl", "solo", "smile"])

    def test_strip_tag_weight_syntax(self):
        self.assertEqual(strip_tag_weight("(upper body)"), "upper body")
        self.assertEqual(strip_tag_weight("(upper body:1.2)"), "upper body")
        self.assertEqual(strip_tag_weight("((blue eyes:1.4))"), "blue eyes")
        self.assertEqual(strip_tag_weight("plain tag"), "plain tag")

    def test_strip_weighted_tags_across_dataset_without_writing_files(self):
        captions = {
            "001": "(upper body), (smile:1.2), ((blue eyes:1.4)), 1girl",
            "002": "((upper body)), (blush:0.8), solo",
        }
        for stem, caption in captions.items():
            (self.test_dir / f"{stem}.png").write_bytes(b"image")
            (self.test_dir / f"{stem}.txt").write_text(caption, encoding="utf-8")

        dataset = DatasetModel(str(self.test_dir))
        cleaner = TagCleaner(dataset)

        changed_count = cleaner.strip_weighted_tags()

        self.assertEqual(changed_count, 2)
        items = {item.image_path.stem: item for item in dataset.items}
        self.assertEqual(
            items["001"].current_tags,
            ["upper body", "smile", "blue eyes", "1girl"],
        )
        self.assertEqual(items["001"].original_tags[0], "(upper body)")
        self.assertEqual(
            (self.test_dir / "001.txt").read_text(encoding="utf-8"),
            captions["001"],
        )

    def test_natural_sort(self):
        # (1), (2), ..., (10), (11) 形式のファイルを作成
        filenames = ["img (1).png", "img (2).png", "img (9).png", "img (10).png", "img (11).png"]
        for name in reversed(filenames):
            (self.test_dir / name).write_text("fake png")

        dataset = DatasetModel(str(self.test_dir))
        loaded_names = [item.filename for item in dataset.items]
        # (1) の次に (10) ではなく、(1), (2), (9), (10), (11) と並ぶこと
        self.assertEqual(loaded_names, filenames)

    def test_dataset_and_tag_cleaner(self):
        # 3つの画像を作成（1つはtxtなし）
        img1 = self.test_dir / "001.png"
        img1.write_text("fake png")
        txt1 = self.test_dir / "001.txt"
        txt1.write_text("masterpiece, 1girl, solo, smile", encoding="utf-8")

        img2 = self.test_dir / "002.jpg"
        img2.write_text("fake jpg")
        txt2 = self.test_dir / "002.txt"
        txt2.write_text("best quality, 1girl, sitting", encoding="utf-8")

        img3 = self.test_dir / "003.webp"
        img3.write_text("fake webp")
        # txtなし

        dataset = DatasetModel(str(self.test_dir))
        self.assertEqual(dataset.total_images, 3)
        self.assertEqual(dataset.total_with_txt, 2)

        # クリーナーのテスト
        cleaner = TagCleaner(dataset)
        always_delete = ["masterpiece", "best quality"]
        check_tags = ["1girl", "smile"]

        cleaner.auto_clean(always_delete, check_tags)

        # img1からmasterpieceが削除されていること
        item1 = next(item for item in dataset.items if item.filename == "001.png")
        self.assertNotIn("masterpiece", item1.current_tags)
        self.assertIn("1girl", item1.current_tags)

        # 要チェックタグ集計
        summaries = cleaner.get_summaries()
        summary_1girl = next(s for s in summaries if s.tag == "1girl")
        self.assertEqual(summary_1girl.total_count, 2)
        self.assertEqual(summary_1girl.checked_count, 0)
        self.assertEqual(summary_1girl.unchecked_count, 2)

        # 確認状態の変更
        item1.is_checked = True
        self.assertEqual(summary_1girl.checked_count, 1)

        # 確認済み画像のみ削除
        records = cleaner.apply_action_to_tag("1girl", "delete_checked")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["filename"], "001.png")
        self.assertNotIn("1girl", item1.current_tags)

        # img2は未確認なので1girlが残っていること
        item2 = next(item for item in dataset.items if item.filename == "002.jpg")
        self.assertIn("1girl", item2.current_tags)

    def test_backup_and_save(self):
        img1 = self.test_dir / "001.png"
        img1.write_text("fake png")
        txt1 = self.test_dir / "001.txt"
        txt1.write_text("masterpiece, 1girl", encoding="utf-8")

        img2 = self.test_dir / "002.png"
        img2.write_text("fake png")
        # txt2はなし

        dataset = DatasetModel(str(self.test_dir))
        backup_mgr = BackupManager()

        item1 = dataset.items[0]
        item1.current_tags = ["1girl"]  # masterpieceを削除

        # 保存実行
        result = backup_mgr.save_changes(dataset)
        self.assertEqual(result.success_count, 1)
        self.assertEqual(result.fail_count, 0)
        self.assertIsNotNone(result.backup_path)

        # ファイルが更新されたか
        self.assertEqual(txt1.read_text(encoding="utf-8"), "1girl")

        # txt2が生成されていないこと
        self.assertFalse((self.test_dir / "002.txt").exists())

        # バックアップから復元
        backups = backup_mgr.list_backups(self.test_dir)
        self.assertEqual(len(backups), 1)
        succ, fail = backup_mgr.restore_from_backup(backups[0], dataset)
        self.assertEqual(succ, 1)
        self.assertEqual(txt1.read_text(encoding="utf-8"), "masterpiece, 1girl")

    def test_project_restore_keeps_safety_point_and_removes_new_txt(self):
        img1 = self.test_dir / "001.png"
        img1.write_bytes(b"image")
        txt1 = self.test_dir / "001.txt"
        txt1.write_text("original caption", encoding="utf-8")
        img2 = self.test_dir / "002.png"
        img2.write_bytes(b"image")

        dataset = DatasetModel(str(self.test_dir))
        backup_mgr = BackupManager()
        original_point = backup_mgr.create_backup(dataset)
        self.assertIsNotNone(original_point)

        txt1.write_text("new caption", encoding="utf-8")
        txt2 = self.test_dir / "002.txt"
        txt2.write_text("new file caption", encoding="utf-8")
        dataset.items[1].has_txt = True

        success, fail = backup_mgr.restore_from_backup(original_point, dataset)

        self.assertEqual((success, fail), (1, 0))
        self.assertEqual(txt1.read_text(encoding="utf-8"), "original caption")
        self.assertFalse(txt2.exists())
        restore_points = backup_mgr.list_backups(self.test_dir)
        self.assertEqual(len(restore_points), 2)
        safety_point = next(point for point in restore_points if point != original_point)
        self.assertEqual((safety_point / "001.txt").read_text(encoding="utf-8"), "new caption")
        self.assertEqual((safety_point / "002.txt").read_text(encoding="utf-8"), "new file caption")

    def test_restore_rejects_point_outside_project(self):
        img = self.test_dir / "001.png"
        img.write_bytes(b"image")
        txt = self.test_dir / "001.txt"
        txt.write_text("keep me", encoding="utf-8")
        dataset = DatasetModel(str(self.test_dir))
        outside = self.test_dir.parent / f"outside_restore_point_{self.test_dir.name}"
        outside.mkdir()
        (outside / "001.txt").write_text("wrong project", encoding="utf-8")

        success, fail = BackupManager().restore_from_backup(outside, dataset)

        self.assertEqual((success, fail), (0, 1))
        self.assertEqual(txt.read_text(encoding="utf-8"), "keep me")

    def test_priority_conflict(self):
        # 同じタグが両方にある場合
        config_mgr = ConfigManager(self.test_dir / "config.json")
        config_mgr.always_delete_tags = ["masterpiece", "conflict_tag"]
        config_mgr.check_before_delete_tags = ["conflict_tag", "1girl"]
        
        duplicates = config_mgr.get_duplicate_tags()
        self.assertEqual(duplicates, ["conflict_tag"])

        # クリーナー側でも問答無用削除タグが優先される
        img = self.test_dir / "img.png"
        img.write_text("img")
        txt = self.test_dir / "img.txt"
        txt.write_text("conflict_tag, 1girl", encoding="utf-8")

        dataset = DatasetModel(str(self.test_dir))
        cleaner = TagCleaner(dataset)
        cleaner.auto_clean(config_mgr.always_delete_tags, config_mgr.check_before_delete_tags)

        item = dataset.items[0]
        # conflict_tag は問答無用で即座に削除される
        self.assertNotIn("conflict_tag", item.current_tags)
        # 要チェックタグ一覧には conflict_tag は含まれず、1girl のみ
        summaries = cleaner.get_summaries()
        tag_names = [s.tag for s in summaries]
        self.assertNotIn("conflict_tag", tag_names)
        self.assertIn("1girl", tag_names)

    def test_add_tags_to_items(self):
        img1 = self.test_dir / "001.png"
        img1.write_text("fake png")
        txt1 = self.test_dir / "001.txt"
        txt1.write_text("1girl, solo", encoding="utf-8")

        img2 = self.test_dir / "002.png"
        img2.write_text("fake png")
        txt2 = self.test_dir / "002.txt"
        txt2.write_text("1boy, solo", encoding="utf-8")

        dataset = DatasetModel(str(self.test_dir))
        cleaner = TagCleaner(dataset)

        # img1のみに "smile, white background" を追加
        target = [dataset.items[0]]
        modified = cleaner.add_tags_to_items("smile, white background, solo", target)
        self.assertEqual(modified, 1)

        # 既にsoloがあるため重複せず追加されていること
        self.assertEqual(dataset.items[0].current_tags, ["1girl", "solo", "smile", "white background"])
        # img2は変更されていないこと
        self.assertEqual(dataset.items[1].current_tags, ["1boy", "solo"])


if __name__ == "__main__":
    unittest.main()
