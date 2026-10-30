# -*- coding: utf-8 -*-
import unittest
from core.tag_sorter import TagSorter, parse_fixed_tag_positions
from core.default_tag_dict import DEFAULT_GROUP_ORDER
from core.dataset import DatasetModel, ImageItem
import tempfile
import shutil
from pathlib import Path


class TestTagSorter(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_group_identification(self):
        # 1. 顔パーツ・髪
        self.assertEqual(TagSorter.get_tag_group("blonde hair"), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("twintails"), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("blue eyes"), "face_hair")
        self.assertEqual(TagSorter.get_tag_group("cat ears"), "face_hair")

        # 2. 衣装・装飾
        self.assertEqual(TagSorter.get_tag_group("school uniform"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("pleated skirt"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("necklace"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("glasses"), "clothing")
        self.assertEqual(TagSorter.get_tag_group("thighhighs"), "clothing")

        # 3. ポーズ・構図・動作・持ち物 (ユーザー指定: holding, umbrellaはポーズ)
        self.assertEqual(TagSorter.get_tag_group("standing"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("sitting"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("holding book"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("umbrella"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("cowboy shot"), "pose_action")
        self.assertEqual(TagSorter.get_tag_group("arm up"), "pose_action")

        # 4. 表情・視線
        self.assertEqual(TagSorter.get_tag_group("smile"), "expression")
        self.assertEqual(TagSorter.get_tag_group("open mouth"), "expression")
        self.assertEqual(TagSorter.get_tag_group("blush"), "expression")
        self.assertEqual(TagSorter.get_tag_group("looking at viewer"), "expression")

        # 5. 背景・風景
        self.assertEqual(TagSorter.get_tag_group("simple background"), "background_scene")
        self.assertEqual(TagSorter.get_tag_group("white background"), "background_scene")
        self.assertEqual(TagSorter.get_tag_group("outdoors"), "background_scene")
        self.assertEqual(TagSorter.get_tag_group("blue sky"), "background_scene")

        # 6. その他 (未登録)
        self.assertEqual(TagSorter.get_tag_group("unknown_custom_tag_xyz"), "other")

    def test_custom_dictionary_override(self):
        # ユーザーカスタム辞書で "unknown_custom_tag_xyz" を "clothing" に設定
        custom_dict = {"unknown_custom_tag_xyz": "clothing", "special_pose": "pose_action"}
        self.assertEqual(TagSorter.get_tag_group("unknown_custom_tag_xyz", custom_dict), "clothing")
        self.assertEqual(TagSorter.get_tag_group("special_pose", custom_dict), "pose_action")

    def test_sort_caption_tags_fixed_and_grouped(self):
        # 入力: [トリガー(1girl), 背景, ポーズ, 表情, 衣装, 髪, その他]
        tags = [
            "1girl",              # 固定先頭
            "white background",   # background_scene
            "holding umbrella",   # pose_action
            "smile",              # expression
            "school uniform",     # clothing
            "blonde hair",        # face_hair
            "custom_magic_tag"    # other
        ]

        # 先頭1個固定、ルール順: 顔パーツ > 衣装 > ポーズ > 表情 > 風景 > その他
        sorted_tags = TagSorter.sort_caption_tags(
            tags,
            fixed_count=1,
            group_order=DEFAULT_GROUP_ORDER
        )

        expected = [
            "1girl",              # 固定1番目
            "blonde hair",        # 1. 顔パーツ・髪
            "school uniform",     # 2. 衣装・装飾
            "holding umbrella",   # 3. ポーズ・動作・持ち物
            "smile",              # 4. 表情・視線
            "white background",   # 5. 背景・風景
            "custom_magic_tag"    # 6. その他
        ]

        self.assertEqual(sorted_tags, expected)

    def test_sort_caption_tags_fixed_count_zero(self):
        tags = ["white background", "blonde hair", "school uniform"]
        sorted_tags = TagSorter.sort_caption_tags(tags, fixed_count=0)
        self.assertEqual(sorted_tags, ["blonde hair", "school uniform", "white background"])

    def test_fixed_positions_override_category_order(self):
        tags = ["trigger", "smile", "school uniform", "blonde hair"]
        positions = parse_fixed_tag_positions("smile = 1")

        sorted_tags = TagSorter.sort_caption_tags(
            tags,
            fixed_count=0,
            group_order=DEFAULT_GROUP_ORDER,
            fixed_positions=positions,
        )

        self.assertEqual(
            sorted_tags,
            ["smile", "blonde hair", "school uniform", "trigger"],
        )

    def test_fixed_count_can_change_result_from_same_source_order(self):
        tags = ["1girl", "unknown tag", "blonde hair", "school uniform", "smile"]
        first_result = TagSorter.sort_caption_tags(tags, fixed_count=1)
        adjusted_result = TagSorter.sort_caption_tags(tags, fixed_count=3)

        self.assertNotEqual(first_result, adjusted_result)
        self.assertEqual(adjusted_result[:3], tags[:3])

    def test_fixed_position_parser_rejects_duplicate_positions(self):
        with self.assertRaises(ValueError):
            parse_fixed_tag_positions("swimsuit = 3\nbikini = 3")


if __name__ == "__main__":
    unittest.main()
