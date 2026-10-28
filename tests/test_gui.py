import unittest
import tempfile
import shutil
import os
from pathlib import Path

# オフスクリーンモードでQtを実行
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow
from core.dataset import ImageItem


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

