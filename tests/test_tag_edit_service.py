"""Tests for core.tag_edit_service (Issue #1)."""

import unittest

from core.dataset import ImageItem
from core.tag_edit_service import (
    MATCH_EXACT,
    MATCH_NORMALIZED,
    add_tags,
    plan_additions,
    remove_tags,
    replace_tag,
    set_tags,
    tag_key_function,
    tags_on_every_item,
    unique_tags,
)
from tests.helpers import TempDirTestCase


def make_item(tags, original=None, has_txt=True):
    item = ImageItem.__new__(ImageItem)  # no file needed for tag list operations
    item.current_tags = list(tags)
    item.original_tags = list(original if original is not None else tags)
    item.has_txt = has_txt
    return item


class KeyFunctionTest(unittest.TestCase):
    def test_match_modes(self):
        self.assertEqual(tag_key_function(MATCH_EXACT)("Long_Hair"), "Long_Hair")
        self.assertEqual(tag_key_function(MATCH_NORMALIZED)("Long_Hair"), "long hair")
        self.assertEqual(tag_key_function()("  a   b "), "a b")
        custom = str.upper
        self.assertIs(tag_key_function(custom), custom)
        with self.assertRaises(ValueError):
            tag_key_function("fuzzy")

    def test_unique_tags_keeps_first_spelling_and_drops_empty(self):
        self.assertEqual(unique_tags(["Smile", "smile", " ", "long_hair", "long hair", "x "]),
                         ["Smile", "long_hair", "x"])
        self.assertEqual(unique_tags(["Smile", "smile"], MATCH_EXACT), ["Smile", "smile"])


class AddTagsTest(unittest.TestCase):
    def test_normalized_match_skips_spelling_variants(self):
        item = make_item(["Smile", "long_hair"])
        result = add_tags([item], ["smile", "long hair", "blush"])
        self.assertEqual(result, [(item, ["blush"])])
        self.assertEqual(item.current_tags, ["Smile", "long_hair", "blush"])

    def test_duplicates_in_input_are_added_once(self):
        item = make_item(["a"])
        add_tags([item], ["new", "new", "NEW"])
        self.assertEqual(item.current_tags, ["a", "new"])

    def test_exact_match(self):
        item = make_item(["Smile"])
        add_tags([item], ["smile"], match=MATCH_EXACT)
        self.assertEqual(item.current_tags, ["Smile", "smile"])

    def test_unchanged_items_are_not_returned_and_has_txt_is_set(self):
        done = make_item(["a", "b"])
        empty = make_item([], has_txt=False)
        result = add_tags([done, empty], ["a", "b"])
        self.assertEqual(result, [(empty, ["a", "b"])])
        self.assertTrue(empty.has_txt)
        self.assertEqual(add_tags([done], []), [])

    def test_plan_does_not_modify(self):
        item = make_item(["a"])
        self.assertEqual(plan_additions([item], ["a", "b"]), [(item, ["b"])])
        self.assertEqual(item.current_tags, ["a"])

    def test_custom_key_function(self):
        item = make_item(["foo \\(bar\\)"])
        booru = lambda tag: tag.replace("\\", "").replace(" ", "_").lower()  # noqa: E731
        self.assertEqual(add_tags([item], ["foo_(bar)", "baz"], match=booru), [(item, ["baz"])])


class RemoveTagsTest(unittest.TestCase):
    def test_removes_every_spelling(self):
        item = make_item(["long_hair", "smile", "Long Hair"])
        other = make_item(["blush"])
        self.assertEqual(remove_tags([item, other], ["long hair"]), [item])
        self.assertEqual(item.current_tags, ["smile"])
        self.assertEqual(other.current_tags, ["blush"])

    def test_exact_removes_only_identical(self):
        item = make_item(["hat", "Hat", "red hat"])
        remove_tags([item], ["hat"], match=MATCH_EXACT)
        self.assertEqual(item.current_tags, ["Hat", "red hat"])

    def test_keep_original_removes_only_added_tags(self):
        item = make_item(["a", "b", "c"], original=["a"])
        self.assertEqual(remove_tags([item], ["a", "b"], keep_original=True), [item])
        self.assertEqual(item.current_tags, ["a", "c"])
        self.assertEqual(remove_tags([item], ["a"], keep_original=True), [])

    def test_empty_tag_removes_nothing(self):
        item = make_item(["a"])
        self.assertEqual(remove_tags([item], ["", " "]), [])


class ReplaceTagTest(unittest.TestCase):
    def test_replaces_first_position_and_drops_other_spellings(self):
        item = make_item(["1girl", "long_hair", "smile", "Long Hair"])
        self.assertEqual(replace_tag([item], "long hair", "long hair"), [item])
        self.assertEqual(item.current_tags, ["1girl", "long hair", "smile"])

    def test_does_not_duplicate_existing_replacement(self):
        item = make_item(["short hair", "long_hair", "smile"])
        replace_tag([item], "long hair", "short hair")
        self.assertEqual(item.current_tags, ["short hair", "smile"])

    def test_unchanged_and_unrelated_items(self):
        already = make_item(["long hair"])
        unrelated = make_item(["smile"])
        self.assertEqual(replace_tag([already, unrelated], "long_hair", "long hair"), [])
        self.assertEqual(already.current_tags, ["long hair"])
        self.assertEqual(unrelated.current_tags, ["smile"])

    def test_matches_previous_tab6_behavior(self):
        """The old inline implementation in TagCleansingView._replace_finding_tag, kept as reference."""
        from core.tag_dictionary import normalize_tag

        def old(tags, key, replacement):
            replacement_key = normalize_tag(replacement)
            inserted = any(normalize_tag(t) == replacement_key and normalize_tag(t) != key for t in tags)
            out = []
            for tag in tags:
                if normalize_tag(tag) == key:
                    if not inserted:
                        out.append(replacement); inserted = True
                else:
                    out.append(tag)
            return out

        cases = [
            (["a", "long_hair", "Long Hair"], "long hair", "long hair"),
            (["short hair", "long_hair"], "long hair", "short_hair"),
            (["x", "long hair", "y"], "long hair", "twintails"),
            (["twintails", "long hair"], "long hair", "Twintails"),
        ]
        for tags, key, replacement in cases:
            item = make_item(tags)
            replace_tag([item], key, replacement)
            self.assertEqual(item.current_tags, old(tags, key, replacement), (tags, key, replacement))


class OtherHelpersTest(unittest.TestCase):
    def test_set_tags(self):
        item = make_item(["a"])
        self.assertFalse(set_tags(item, ["a"]))
        self.assertTrue(set_tags(item, ["a", "b"]))
        self.assertEqual(item.current_tags, ["a", "b"])

    def test_tags_on_every_item(self):
        items = [make_item(["trigger", "Smile"]), make_item(["trigger", "smile", "x"])]
        self.assertEqual(tags_on_every_item(items, ["trigger", "smile", "x", ""]), {"trigger", "smile"})
        self.assertEqual(tags_on_every_item(items, ["x"]), set())
        self.assertEqual(tags_on_every_item([], ["trigger"]), set())


class BooruRoundTripTest(TempDirTestCase):
    """AIタグ補完は、Danbooru 形式のキーをデータセットの表記に直してから add_tags に渡し、
    to_booru で判定する。表記を直してもキーが変わらないこと（判定が以前と同じこと）を確かめる。"""

    def test_caption_conversion_keeps_booru_key(self):
        try:
            from core.ai_assist.tag_format import CaptionStyle, to_booru, to_caption
        except ImportError as error:  # pragma: no cover - AI deps are optional
            self.skipTest(f"AI dependencies are not installed: {error}")
        keys = ["long_hair", "foo_(bar)", "^_^", "o_o", "1girl", "hand_on_own_cheek", "x"]
        for style in (CaptionStyle(True, False), CaptionStyle(True, True), CaptionStyle(False, False),
                      CaptionStyle(False, True)):
            for key in keys:
                self.assertEqual(to_booru(to_caption(key, style)), key, (key, style))


if __name__ == "__main__":
    unittest.main()


def make_named_item(name, tags, checked=False):
    """削除履歴の形式を確かめるため、ファイル名と deleted_tags を持つ画像を作る。"""
    from pathlib import Path
    item = make_item(tags)
    item.image_path = Path(f"/data/{name}.png")
    item.relative_path = Path(f"{name}.png")  # データセットのフォルダ直下にある画像（#26）
    item.deleted_tags = []
    item.is_checked = checked
    return item


class TagUsageTest(unittest.TestCase):
    def test_groups_variants_counts_images_and_sorts_rare_first(self):
        a = make_named_item("a", ["1girl", "zxzx", "long_hair"])
        b = make_named_item("b", ["1girl", "ZXZX", "long hair", "long_hair"])
        c = make_named_item("c", ["1girl", "smile"])
        from core.tag_edit_service import tag_usage
        usage = tag_usage([a, b, c], classify=lambda tag: "other" if tag.lower() == "zxzx" else "body")
        self.assertEqual([(u.key, u.count) for u in usage],
                         [("smile", 1), ("long hair", 2), ("zxzx", 2), ("1girl", 3)])
        zxzx = next(u for u in usage if u.key == "zxzx")
        self.assertEqual(zxzx.variants, ["ZXZX", "zxzx"])
        self.assertEqual(zxzx.label, "ZXZX / zxzx")
        self.assertEqual(zxzx.category, "other")
        self.assertEqual(zxzx.items, [a, b])
        # 同じ画像に表記ゆれが2つあっても、画像は1回だけ数える
        self.assertEqual(next(u for u in usage if u.key == "long hair").items, [a, b])

    def test_matches_the_plain_per_tag_computation(self):
        # v0.14.2: 表記ごとにキーを覚える作りに変えても、結果（キー・表記・画像・順序・分類）は同じ
        import random
        from core.tag_edit_service import tag_usage
        rng = random.Random(5)
        words = ["Long_Hair", "long hair", "LONG HAIR", " smile ", "smile", "1girl", "", "  ", "Saber \\(Fate\\)",
                 "saber (fate)", "a", "A", "b_c", "b c"]
        items = [make_named_item(f"i{n}", [rng.choice(words) for _ in range(rng.randint(0, 12))]) for n in range(60)]
        classify = lambda tag: "cat:" + tag

        key = tag_key_function(MATCH_NORMALIZED)
        expected = {}
        variants = {}
        for item in items:
            seen = set()
            for tag in item.current_tags:
                text = tag.strip()
                k = key(text) if text else ""
                if not k:
                    continue
                variants.setdefault(k, set()).add(text)
                if k not in seen:
                    seen.add(k)
                    expected.setdefault(k, []).append(item)
        expected_rows = sorted(
            ((k, sorted(variants[k]), classify(sorted(variants[k])[0]), holders) for k, holders in expected.items()),
            key=lambda r: (len(r[3]), r[0]))

        actual = tag_usage(items, classify)
        self.assertEqual([(u.key, u.variants, u.category, u.items) for u in actual], expected_rows)

    def test_without_classifier_and_empty(self):
        from core.tag_edit_service import tag_usage
        self.assertEqual(tag_usage([]), [])
        self.assertEqual(tag_usage([make_item(["x", " "])])[0].category, "")


class RemoveTagsWithHistoryTest(unittest.TestCase):
    def test_removes_every_spelling_and_returns_tab2_style_records(self):
        from core.tag_edit_service import remove_tags_with_history
        a = make_named_item("a", ["1girl", "zxzx", "smile", "ZXZX"], checked=True)
        b = make_named_item("b", ["1girl", "smile"])
        c = make_named_item("c", ["my_memo", "1girl"])
        records = remove_tags_with_history([a, b, c], ["zxzx", "my memo"])
        self.assertEqual(a.current_tags, ["1girl", "smile"])
        self.assertEqual(b.current_tags, ["1girl", "smile"])
        self.assertEqual(c.current_tags, ["1girl"])
        self.assertEqual(a.deleted_tags, ["zxzx", "ZXZX"])
        self.assertEqual(c.deleted_tags, ["my_memo"])
        self.assertEqual(records[0], {
            "filename": "a.png", "deleted_tag": "zxzx",
            "before_caption": "1girl, zxzx, smile, ZXZX", "after_caption": "1girl, smile",
            "is_checked": True,
        })
        self.assertEqual([(r["filename"], r["deleted_tag"]) for r in records],
                         [("a.png", "zxzx"), ("a.png", "ZXZX"), ("c.png", "my_memo")])

    def test_nothing_to_remove(self):
        from core.tag_edit_service import remove_tags_with_history
        item = make_named_item("a", ["1girl"])
        self.assertEqual(remove_tags_with_history([item], ["zxzx", ""]), [])
        self.assertEqual(item.deleted_tags, [])
