import unittest
import tempfile
import shutil
import os
from unittest.mock import patch
from pathlib import Path

# オフスクリーンモードでQtを実行
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtTest import QTest
from ui.main_window import MainWindow
from ui.views.preview_view import PreviewView
from ui.views.settings_view import SettingsView
from ui.views.dataset_view import DatasetView
from ui.views.tag_set_equalizer_view import TagSetEqualizerView
from core.dataset import DatasetModel, ImageItem
from core.backup_manager import BackupManager
from core.config_manager import ConfigManager
from core.tag_suggester import TagSuggester


class TestGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        # テスト用画像とtxtを作成
        img1 = self.test_dir / "001.png"
        img1.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
        txt1 = self.test_dir / "001.txt"
        txt1.write_text("masterpiece, 1girl, solo, smile", encoding="utf-8")

        img2 = self.test_dir / "002.png"
        img2.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
        txt2 = self.test_dir / "002.txt"
        txt2.write_text("best quality, 1girl, sitting", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_preview_lists_unchanged_files_without_cleaning(self):
        dataset = DatasetModel(str(self.test_dir))
        preview = PreviewView(dataset, BackupManager())

        preview.refresh_preview()

        self.assertEqual(preview.table_files.rowCount(), 2)
        self.assertEqual(len(preview.visible_items), 2)
        self.assertEqual(len(preview.modified_items), 0)
        self.assertFalse(preview.btn_save.isEnabled())
        self.assertIn("masterpiece", preview.browser_diff.toPlainText())
        self.assertIn("【変更後】", preview.browser_diff.toPlainText())

    def test_tag_copy_allows_removing_and_adding_tags_before_paste(self):
        dataset = DatasetModel(str(self.test_dir))
        backup_mgr = BackupManager()
        view = TagSetEqualizerView(dataset, backup_mgr)

        view.table_source.selectRow(0)
        view.btn_select_all_categories.click()
        view.txt_copy_preview.setPlainText("solo, custom tag, solo")
        view.btn_copy.click()

        self.assertEqual(view._copied_tags, ["solo", "custom tag"])
        view.txt_copy_preview.setPlainText("solo, custom tag, final tag")
        self.assertFalse(view.btn_paste.isEnabled())
        view.btn_copy.click()
        self.assertEqual(view._copied_tags, ["solo", "custom tag", "final tag"])
        view.table_targets.selectRow(1)
        view._paste_to_targets()

        target_tags = dataset.items[1].current_tags
        self.assertIn("solo", target_tags)
        self.assertIn("custom tag", target_tags)
        self.assertIn("final tag", target_tags)
        self.assertNotIn("smile", target_tags)

    def test_tag_copy_editor_uses_dictionary_autocomplete(self):
        dictionary_path = self.test_dir / "tag-suggestions.csv"
        dictionary_path.write_text("blue eyes,青い目\n", encoding="utf-8")
        dataset = DatasetModel(str(self.test_dir))
        view = TagSetEqualizerView(dataset, BackupManager())
        view.set_suggester(TagSuggester(csv_path=dictionary_path))
        editor = view.txt_copy_preview

        view.show()
        self.app.processEvents()
        editor.setFocus()
        self.app.processEvents()
        editor.setPlainText("blue e")
        editor.moveCursor(QTextCursor.End)
        QTest.keyClicks(editor, "y")
        self.assertEqual(editor._model.rowCount(), 1)
        self.assertEqual(editor._model.item(0).data(Qt.UserRole), "blue eyes")

        editor._complete_tag("blue eyes")
        self.assertEqual(editor.toPlainText(), "blue eyes, ")

    def test_switching_folders_refreshes_preview_without_auto_clean(self):
        first_folder = self.test_dir / "first_project"
        second_folder = self.test_dir / "second_project"
        first_folder.mkdir()
        second_folder.mkdir()
        for folder, caption in (
            (first_folder, "first project caption"),
            (second_folder, "second project caption"),
        ):
            (folder / "image.png").write_bytes(b"image")
            (folder / "image.txt").write_text(caption, encoding="utf-8")

        window = MainWindow()
        window.config_mgr.config["ui_settings"]["auto_clean_on_load"] = False
        window.tabs.setCurrentIndex(2)

        window.dataset_view.load_folder(str(first_folder))
        self.assertEqual(window.preview_view.visible_items[0].image_path.parent, first_folder)
        self.assertIn("first project caption", window.preview_view.browser_diff.toPlainText())

        window.dataset_view.load_folder(str(second_folder))

        self.assertEqual(window.dataset.folder_path, second_folder)
        self.assertEqual(window.preview_view.visible_items[0].image_path.parent, second_folder)
        self.assertIn("second project caption", window.preview_view.browser_diff.toPlainText())
        self.assertNotIn("first project caption", window.preview_view.browser_diff.toPlainText())
        window.close()

    def test_folder_load_strips_weighted_tags_for_all_captions_on_save(self):
        weighted_folder = self.test_dir / "weighted_project"
        weighted_folder.mkdir()
        captions = {
            "001": "1girl, (upper body), (smile:1.2)",
            "002": "solo, ((blue eyes:1.4)), (blush)",
        }
        for stem, caption in captions.items():
            (weighted_folder / f"{stem}.png").write_bytes(b"image")
            (weighted_folder / f"{stem}.txt").write_text(caption, encoding="utf-8")

        window = MainWindow()
        window.config_mgr.config["ui_settings"]["auto_clean_on_load"] = False
        with patch.object(window.config_mgr, "add_recent_folder"), \
             patch.object(window.history_mgr, "register_project"), \
             patch.object(window.history_view, "refresh_history"):
            window.dataset_view.load_folder(str(weighted_folder))

        self.assertEqual(len(window.preview_view.modified_items), 2)
        self.assertEqual(
            window.dataset.items[0].current_tags,
            ["1girl", "upper body", "smile"],
        )
        for stem, original_caption in captions.items():
            self.assertEqual(
                (weighted_folder / f"{stem}.txt").read_text(encoding="utf-8"),
                original_caption,
            )

        with patch("ui.views.preview_view.QMessageBox.question", return_value=QMessageBox.Yes), \
             patch("ui.views.preview_view.QMessageBox.information"):
            window.preview_view._on_save_clicked()

        self.assertEqual(
            (weighted_folder / "001.txt").read_text(encoding="utf-8"),
            "1girl, upper body, smile",
        )
        self.assertEqual(
            (weighted_folder / "002.txt").read_text(encoding="utf-8"),
            "solo, blue eyes, blush",
        )
        window.close()

    def test_json_dictionary_category_order_can_be_reordered_and_saved(self):
        dictionary_path = self.test_dir / "dictionary.json"
        dictionary_path.write_text(
            '{"version":1,"category_order":["hair","eyes","face","other"],'
            '"categories":{"hair":{"tags":[]},"eyes":{"tags":[]},'
            '"face":{"tags":[]},"other":{"tags":[]}},"aliases":{}}',
            encoding="utf-8",
        )
        config_path = self.test_dir / "app_config.json"
        config = ConfigManager(config_path)
        config.tag_dictionary_path = str(dictionary_path)
        settings = SettingsView(config)
        order_widget = settings.sort_settings_tab

        self.assertTrue(order_widget.group_order_box.isEnabled())
        self.assertFalse(order_widget.custom_dictionary_box.isEnabled())
        self.assertEqual(order_widget.get_group_order(), ["hair", "eyes", "face", "other"])

        order_widget.list_group_order.setCurrentRow(2)
        order_widget._move_group_up()
        expected_order = ["hair", "face", "eyes", "other"]
        self.assertEqual(order_widget.get_group_order(), expected_order)

        with patch.object(QMessageBox, "information"):
            settings.save_to_config()

        reloaded = ConfigManager(config_path)
        self.assertEqual(reloaded.get_tag_dictionary_group_order(), expected_order)

    def test_preview_category_order_is_visible_and_editable_in_place(self):
        dictionary_path = self.test_dir / "dictionary.json"
        dictionary_path.write_text(
            '{"version":1,"category_order":["attire","expression","other"],'
            '"categories":{"attire":{"label":"衣装","tags":["swimsuit"]},'
            '"expression":{"label":"表情","tags":["smile"]},'
            '"other":{"label":"その他","tags":[]}},"aliases":{}}',
            encoding="utf-8",
        )
        config = ConfigManager(self.test_dir / "preview_config.json")
        config.tag_dictionary_path = str(dictionary_path)
        dataset = DatasetModel()
        item = ImageItem(self.test_dir / "sample.png")
        item.current_tags = ["swimsuit", "smile"]
        dataset.items = [item]
        preview = PreviewView(dataset, BackupManager(), config)
        preview.spin_fixed.setValue(0)

        self.assertEqual(preview.list_category_order.count(), 3)
        self.assertEqual(
            [preview.list_category_order.item(i).data(Qt.UserRole) for i in range(3)],
            ["attire", "expression", "other"],
        )
        preview.list_category_order.setCurrentRow(1)
        preview.btn_category_up.click()
        expected_order = ["expression", "attire", "other"]
        self.assertEqual(config.get_tag_dictionary_group_order(), expected_order)

        with patch("ui.views.preview_view.QMessageBox.information"):
            preview.btn_auto_sort.click()
        self.assertEqual(item.current_tags, ["smile", "swimsuit"])

    def test_recent_folder_history_can_be_cleared(self):
        config = ConfigManager(self.test_dir / "recent_config.json")
        config.add_recent_folder(str(self.test_dir / "project_a"))
        config.add_recent_folder(str(self.test_dir / "project_b"))
        view = DatasetView(DatasetModel(), config)

        self.assertEqual(view.combo_recent.count(), 3)
        self.assertTrue(view.btn_clear_recent.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            view.btn_clear_recent.click()

        self.assertEqual(config.recent_folders, [])
        self.assertEqual(view.combo_recent.count(), 1)
        self.assertFalse(view.btn_clear_recent.isEnabled())
        self.assertEqual(ConfigManager(config.config_path).recent_folders, [])

    def test_main_window_flow(self):
        window = MainWindow()
        self.assertIsNotNone(window)

        # テスト用タグ設定
        window.config_mgr.always_delete_tags = ["masterpiece", "best quality"]
        window.config_mgr.check_before_delete_tags = ["1girl", "solo", "smile", "sitting"]

        # フォルダ読み込み
        window.dataset_view.load_folder(str(self.test_dir))
        self.assertEqual(window.dataset.total_images, 2)
        self.assertEqual(window.dataset.total_with_txt, 2)

        # 自動整理実行
        window.run_auto_clean()

        # masterpiece, best quality が削除されているか
        item1 = window.dataset.items[0]
        self.assertNotIn("masterpiece", item1.current_tags)
        self.assertIn("1girl", item1.current_tags)

        # 要チェックタグ一覧に 1girl, solo, smile, sitting が集計されているか
        summaries = window.cleaner.get_summaries()
        tag_names = [s.tag for s in summaries]
        self.assertIn("1girl", tag_names)

        # プレビュー表示の更新
        window.preview_view.refresh_preview()
        self.assertEqual(len(window.preview_view.modified_items), 2)

        # 要チェックタグ「1girl」を全削除するアクションを実行
        window.tag_check_view.current_tag = "1girl"
        window.backup_mgr.push_undo_state(window.dataset)
        window.cleaner.apply_action_to_tag("1girl", "delete_all")
        self.assertNotIn("1girl", window.dataset.items[0].current_tags)

        # Undoのテスト
        window._undo()
        # 元に戻ったか (1girl が復活していること)
        self.assertIn("1girl", window.dataset.items[0].current_tags)

        # タグ追加機能のテスト
        window.tag_check_view.current_tag = "1girl"
        window.tag_check_view.refresh_views()
        # 全解除して1枚目のみ選択
        window.tag_check_view.btn_unselect_all.click()
        self.assertEqual(len(window.tag_check_view.thumb_grid.get_action_selected_items()), 0)

        window.tag_check_view.thumb_grid.cards[0].chk_select.setChecked(True)
        self.assertEqual(len(window.tag_check_view.thumb_grid.get_action_selected_items()), 1)

        # タグ追加実行
        window.tag_check_view.txt_add_tag.setText("school uniform, hat")
        window.tag_check_view._action_add_tags()

        # 1枚目にタグが追加されたこと
        self.assertIn("school uniform", window.dataset.items[0].current_tags)
        self.assertIn("hat", window.dataset.items[0].current_tags)
        # 2枚目には追加されていないこと
        self.assertNotIn("school uniform", window.dataset.items[1].current_tags)

        # Undoでタグ追加が取り消せること
        window._undo()
        self.assertNotIn("school uniform", window.dataset.items[0].current_tags)

        # オートソートのテスト
        # img1のタグ: [1girl, solo, smile] に [white background, blonde hair, school uniform] を追加して並びをシャッフル
        window.dataset.items[0].current_tags = ["1girl", "white background", "smile", "school uniform", "blonde hair"]
        window.preview_view.spin_fixed.setValue(1)
        window.preview_view._on_auto_sort_clicked()

        # 1girl(固定1番目) -> blonde hair(顔/髪) -> school uniform(衣装) -> smile(表情) -> white background(背景)
        expected_order = ["1girl", "blonde hair", "school uniform", "smile", "white background"]
        self.assertEqual(window.dataset.items[0].current_tags, expected_order)

        # Undoでオートソート前の並びに戻せること
        window._undo()
        self.assertEqual(window.dataset.items[0].current_tags, ["1girl", "white background", "smile", "school uniform", "blonde hair"])


if __name__ == "__main__":
    unittest.main()
