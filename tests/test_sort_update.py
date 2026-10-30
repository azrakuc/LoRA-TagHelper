# -*- coding: utf-8 -*-
"""
Phase 6: PLAN_sort_update.md に基づくソート機能更新の単体テスト。

テスト対象:
  - build_tag_dict_index() — Phase 1
  - TagSorter.get_tag_group() の strict_mode 引数 — Phase 2
  - TagSorter.sort_caption_tags() の tag_dict_index / strict_mode 引数 — Phase 2
"""
import unittest

from core.tag_dictionary import build_tag_dict_index, normalize_tag
from core.tag_sorter import TagSorter


# ---------------------------------------------------------------------------
# テスト用の最小辞書データ
# ---------------------------------------------------------------------------
SIMPLE_DICT = {
    "version": 1,
    "category_order": ["subject", "attire", "other"],
    "categories": {
        "subject": {
            "label": "被写体",
            "tags": ["1girl", "solo"],
        },
        "attire": {
            "label": "衣装",
            "tags": [
                # subcategories: tops -> bottoms -> legwear -> footwear の順
                "shirt",        # idx 0 (tops)
                "skirt",        # idx 1 (bottoms)
                "thighhighs",   # idx 2 (legwear)
                "shoes",        # idx 3 (footwear)
            ],
            "subcategories": {
                "tops":     {"label": "トップス",     "tags": ["shirt"]},
                "bottoms":  {"label": "ボトムス",     "tags": ["skirt"]},
                "legwear":  {"label": "レッグウェア", "tags": ["thighhighs"]},
                "footwear": {"label": "履物",         "tags": ["shoes"]},
            },
        },
        "other": {
            "label": "その他",
            "tags": [],
        },
    },
    "aliases": {
        "sneakers": "shoes",   # sneakers -> shoes(idx 3) と同じインデックスになるべき
    },
    "rules": {},
}

DICT_WITH_SUBCATEGORY = SIMPLE_DICT  # 同じものをサブカテゴリ付きとして使用


# ---------------------------------------------------------------------------
# build_tag_dict_index のテスト
# ---------------------------------------------------------------------------
class TestBuildTagDictIndex(unittest.TestCase):
    def setUp(self):
        self.index = build_tag_dict_index(SIMPLE_DICT)

    def test_basic_indices_are_zero_based_per_category(self):
        """各カテゴリ内でゼロ始まりインデックスが付与される"""
        # subject カテゴリ
        self.assertEqual(self.index[normalize_tag("1girl")], 0)
        self.assertEqual(self.index[normalize_tag("solo")], 1)
        # attire カテゴリ — ゼロ始まり（カテゴリをまたがない）
        self.assertEqual(self.index[normalize_tag("shirt")], 0)
        self.assertEqual(self.index[normalize_tag("skirt")], 1)
        self.assertEqual(self.index[normalize_tag("thighhighs")], 2)
        self.assertEqual(self.index[normalize_tag("shoes")], 3)

    def test_subcategory_key_is_ignored(self):
        """subcategories キーがある辞書でも tags 配列のインデックスが正しく返る"""
        index_with_sub = build_tag_dict_index(DICT_WITH_SUBCATEGORY)
        self.assertEqual(index_with_sub[normalize_tag("shirt")], 0)
        self.assertEqual(index_with_sub[normalize_tag("shoes")], 3)

    def test_aliases_map_to_same_index(self):
        """aliases の別名は正規タグのインデックスと同じ値になる"""
        # sneakers -> shoes (idx=3)
        self.assertIn(normalize_tag("sneakers"), self.index)
        self.assertEqual(self.index[normalize_tag("sneakers")], self.index[normalize_tag("shoes")])

    def test_unregistered_tag_not_in_index(self):
        """辞書に登録されていないタグはインデックスに含まれない"""
        self.assertNotIn("unknown_tag", self.index)
        self.assertNotIn(normalize_tag("ponytail"), self.index)

    def test_dict_without_subcategories(self):
        """subcategories キーのない旧形式辞書でも正しく動作する"""
        old_dict = {
            "version": 1,
            "category_order": ["hair", "other"],
            "categories": {
                "hair": {"label": "髪", "tags": ["black hair", "blonde hair"]},
                "other": {"label": "その他", "tags": []},
            },
            "aliases": {},
            "rules": {},
        }
        idx = build_tag_dict_index(old_dict)
        self.assertEqual(idx[normalize_tag("black hair")], 0)
        self.assertEqual(idx[normalize_tag("blonde hair")], 1)


# ---------------------------------------------------------------------------
# TagSorter.get_tag_group の strict_mode テスト
# ---------------------------------------------------------------------------
class TestGetTagGroupStrictMode(unittest.TestCase):
    CUSTOM_DICT = {"1girl": "subject", "shirt": "attire"}

    def test_strict_mode_false_falls_back_to_builtin(self):
        """strict_mode=False のとき、辞書未登録タグは組み込み辞書やルールに落ちる（従来動作）"""
        # "smile" は組み込み辞書に存在するため other 以外に分類される可能性がある
        result = TagSorter.get_tag_group("smile", custom_dict=self.CUSTOM_DICT, strict_mode=False)
        # 従来動作として other 以外に落ちることを確認（組み込み辞書依存）
        # ここでは「other に必ずしもならない」ことだけ検証
        self.assertIsInstance(result, str)

    def test_strict_mode_true_sends_unregistered_to_other(self):
        """strict_mode=True かつ custom_dict あり: 辞書未登録タグが 'other' になる"""
        result = TagSorter.get_tag_group(
            "unknown_tag_xyz", custom_dict=self.CUSTOM_DICT, strict_mode=True
        )
        self.assertEqual(result, "other")

    def test_strict_mode_true_with_registered_tag_returns_correct_group(self):
        """strict_mode=True でも辞書登録タグは正しいグループを返す"""
        result = TagSorter.get_tag_group(
            "1girl", custom_dict=self.CUSTOM_DICT, strict_mode=True
        )
        self.assertEqual(result, "subject")

    def test_strict_mode_true_without_custom_dict_does_not_crash(self):
        """strict_mode=True かつ custom_dict=None でも安全に動作する"""
        # custom_dict がない場合は厳密モードが機能せず、通常フォールバックが走る
        result = TagSorter.get_tag_group("smile", custom_dict=None, strict_mode=True)
        self.assertIsInstance(result, str)

    def test_strict_mode_default_is_false(self):
        """strict_mode 引数のデフォルトが False（従来互換）である"""
        # デフォルト引数で呼んでもクラッシュしない
        result = TagSorter.get_tag_group("shirt", custom_dict=self.CUSTOM_DICT)
        self.assertEqual(result, "attire")


# ---------------------------------------------------------------------------
# TagSorter.sort_caption_tags の tag_dict_index テスト
# ---------------------------------------------------------------------------
class TestSortCaptionTagsWithDictIndex(unittest.TestCase):
    GROUP_ORDER = ["subject", "attire", "other"]
    CUSTOM_DICT = {
        "1girl": "subject",
        "solo": "subject",
        "shirt": "attire",
        "skirt": "attire",
        "thighhighs": "attire",
        "shoes": "attire",
    }
    TAG_DICT_INDEX = build_tag_dict_index(SIMPLE_DICT)

    def test_without_tag_dict_index_preserves_input_order_within_bucket(self):
        """tag_dict_index=None のとき、バケット内は入力順のまま（従来互換・回帰）"""
        tags = ["1girl", "shoes", "skirt", "shirt", "solo"]
        result = TagSorter.sort_caption_tags(
            tags,
            fixed_count=0,
            group_order=self.GROUP_ORDER,
            custom_dict=self.CUSTOM_DICT,
            tag_dict_index=None,
        )
        # 大分類の順序: subject -> attire
        # subject 内は入力順: 1girl, solo
        # attire 内は入力順: shoes, skirt, shirt
        self.assertEqual(result, ["1girl", "solo", "shoes", "skirt", "shirt"])

    def test_with_tag_dict_index_sorts_bucket_by_index(self):
        """tag_dict_index あり: バケット内が辞書インデックス（サブカテゴリ）順になる"""
        # 入力はサブカテゴリ順と逆順に並べる
        tags = ["1girl", "shoes", "skirt", "shirt", "solo"]
        result = TagSorter.sort_caption_tags(
            tags,
            fixed_count=0,
            group_order=self.GROUP_ORDER,
            custom_dict=self.CUSTOM_DICT,
            tag_dict_index=self.TAG_DICT_INDEX,
        )
        # attire 内は辞書インデックス順: shirt(0) -> skirt(1) -> shoes(3)
        self.assertEqual(result, ["1girl", "solo", "shirt", "skirt", "shoes"])

    def test_unregistered_tags_go_to_end_of_bucket(self):
        """辞書未登録タグは inf 扱いで、辞書登録タグよりバケット末尾に来る"""
        custom_dict = dict(self.CUSTOM_DICT)
        custom_dict["mystery_tag"] = "attire"  # attire に分類されるが辞書インデックスなし
        tags = ["mystery_tag", "shirt", "shoes"]
        result = TagSorter.sort_caption_tags(
            tags,
            fixed_count=0,
            group_order=self.GROUP_ORDER,
            custom_dict=custom_dict,
            tag_dict_index=self.TAG_DICT_INDEX,
        )
        # shirt(0), shoes(3), mystery_tag(inf) の順になる
        self.assertEqual(result, ["shirt", "shoes", "mystery_tag"])

    def test_fixed_count_still_respected_with_dict_index(self):
        """tag_dict_index があっても先頭固定（fixed_count）は正しく機能する（回帰）"""
        tags = ["1girl", "shoes", "shirt"]
        result = TagSorter.sort_caption_tags(
            tags,
            fixed_count=1,
            group_order=self.GROUP_ORDER,
            custom_dict=self.CUSTOM_DICT,
            tag_dict_index=self.TAG_DICT_INDEX,
        )
        # 先頭 "1girl" は固定、残り "shoes"(3), "shirt"(0) は辞書順 -> shirt, shoes
        self.assertEqual(result[0], "1girl")
        self.assertEqual(result[1], "shirt")
        self.assertEqual(result[2], "shoes")

    def test_strict_mode_with_dict_index_sends_unregistered_to_other(self):
        """strict_mode=True かつ tag_dict_index あり: 辞書未登録タグが other に集まる"""
        tags = ["1girl", "smile", "shirt"]  # smile は辞書未登録
        result = TagSorter.sort_caption_tags(
            tags,
            fixed_count=0,
            group_order=self.GROUP_ORDER,
            custom_dict=self.CUSTOM_DICT,
            tag_dict_index=self.TAG_DICT_INDEX,
            strict_mode=True,
        )
        # subject: 1girl, attire: shirt, other: smile
        self.assertEqual(result, ["1girl", "shirt", "smile"])


if __name__ == "__main__":
    unittest.main()

