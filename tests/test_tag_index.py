"""core/tag_index.py（全タグの件数を、変わった画像の分だけ数え直す）のテスト（v0.15 段階 3）。"""

import random
import unittest

from core.tag_edit_service import (
    MATCH_EXACT, add_tags, add_tags_at, move_tag, remove_tags, replace_tag, tag_usage,
)
from core.dataset import DatasetModel
from core.tag_index import (
    FILTER_ALL, FILTER_ANY, FILTER_NOT, FILTER_XOR, NEW_TAGS_FIRST, TagIndex, TagKeyCache, filter_items,
    keep_tag_order, summarize_selection,
)
from core.undo_stack import UndoStack
from tests.test_tag_edit_service import make_item, make_named_item


def expected_counts(items, match="normalized"):
    """毎回すべてを数え直した結果（tag_usage）を、TagIndex.tag_counts と同じ形にする。"""
    usages = tag_usage(items, match=match)
    return sorted(((u.key, tuple(u.variants), u.count) for u in usages), key=lambda e: (-e[2], e[0]))


def index_counts(index):
    return [(e.key, e.variants, e.count) for e in index.tag_counts()]


class TagIndexTest(unittest.TestCase):
    def test_counts_match_tag_usage_and_merge_spellings(self):
        items = [make_item(["long_hair", "Long Hair", "smile", " "]), make_item(["long hair", "solo"]),
                 make_item([])]
        index = TagIndex()
        self.assertEqual(index.sync(items), 3)
        self.assertEqual(index_counts(index), expected_counts(items))
        self.assertEqual(index.count("LONG_HAIR"), 2)
        self.assertEqual(index.count("missing"), 0)
        self.assertEqual(index.count(" "), 0)
        self.assertEqual(len(index), 3)
        self.assertEqual(index.tag_counts()[0].label, "Long Hair / long hair / long_hair")

    def test_sync_recounts_only_changed_items(self):
        items = [make_item(["a", "b"]), make_item(["b"]), make_item(["c"])]
        index = TagIndex()
        index.sync(items)
        self.assertEqual(index.sync(items), 0)
        add_tags([items[0]], ["c"])
        move_tag(items[1], "b", 0)          # 変わらない
        self.assertEqual(index.sync(items), 1)
        self.assertEqual(index.count("c"), 2)
        self.assertEqual(index_counts(index), expected_counts(items))

    def test_items_added_and_removed_from_the_dataset(self):
        items = [make_item(["a"]), make_item(["a", "b"])]
        index = TagIndex()
        index.sync(items)
        reloaded = [make_item(["b"])]        # 読み込み直し: 前の画像はすべて消える
        self.assertEqual(index.sync(reloaded), 3)
        self.assertEqual(index_counts(index), [("b", ("b",), 1)])
        self.assertEqual(index.sync([]), 1)
        self.assertEqual(index.tag_counts(), [])
        self.assertEqual(len(index), 0)

    def test_spaces_around_a_tag_do_not_make_another_spelling(self):
        items = [make_item([" smile", "smile "]), make_item(["smile"])]
        index = TagIndex()
        index.sync(items)
        self.assertEqual(index_counts(index), [("smile", ("smile",), 2)])
        self.assertEqual(index_counts(index), expected_counts(items))

    def test_exact_match_keeps_spellings_apart(self):
        items = [make_item(["Smile", "smile"])]
        index = TagIndex(TagKeyCache(MATCH_EXACT))
        index.sync(items)
        self.assertEqual(index_counts(index), expected_counts(items, MATCH_EXACT))
        self.assertEqual(index.count("Smile"), 1)

    def test_random_edits_and_undo_stay_equal_to_a_full_recount(self):
        rng = random.Random(15)
        vocabulary = [f"tag_{n}" for n in range(30)] + [f"Tag {n}" for n in range(10)]
        dataset = DatasetModel()
        dataset.items = items = [make_named_item(f"image{n}", rng.sample(vocabulary, rng.randint(0, 8)))
                                 for n in range(60)]
        for item in items:
            item.removed_always_tags = []
        undo = UndoStack()
        index = TagIndex()
        index.sync(items)
        for step in range(200):
            chosen = rng.sample(items, rng.randint(1, 10))
            operation = rng.randrange(5)
            if operation == 4:
                undo.undo(dataset)        # Undo は画像の tags を丸ごと戻す
            with undo.record(dataset):
                if operation == 0:
                    add_tags_at(chosen, rng.sample(vocabulary, 2), rng.choice(["start", "end", 2]))
                elif operation == 1:
                    remove_tags(chosen, rng.sample(vocabulary, 3))
                elif operation == 2:
                    replace_tag(chosen, rng.choice(vocabulary), rng.choice(vocabulary))
                elif operation == 3:
                    move_tag(chosen[0], rng.choice(chosen[0].current_tags or ["x"]), rng.choice([-1, 1]))
            index.sync(items)
            self.assertEqual(index_counts(index), expected_counts(items), f"step {step}")


class SummarizeSelectionTest(unittest.TestCase):
    def test_keeps_first_seen_order_and_counts_each_item_once(self):
        first = make_item(["solo", "smile", "Smile", "long_hair"])
        second = make_item(["long hair", "blush", " "])
        third = make_item([])
        summary = summarize_selection([first, second, third], classify=lambda tag: f"cat:{tag}")
        self.assertEqual([u.key for u in summary], ["solo", "smile", "long hair", "blush"])
        long_hair = summary[2]
        self.assertEqual(long_hair.variants, ["long_hair", "long hair"])
        self.assertEqual(long_hair.items, [first, second])
        self.assertEqual(long_hair.count, 2)
        self.assertEqual(long_hair.label, "long_hair / long hair")
        self.assertEqual(summary[1].count, 1)          # 同じ画像の表記ゆれは 1 つ
        self.assertEqual(summary[1].items, [first])
        self.assertEqual(summary[1].category, "cat:smile")
        self.assertEqual(summarize_selection([]), [])
        exact = summarize_selection([first], TagKeyCache(MATCH_EXACT))
        self.assertEqual(exact[2].variants, ["Smile"])

    def test_cache_is_shared_and_reused_after_undo(self):
        cache = TagKeyCache()
        item = make_item(["a", "b"])
        first = cache.keys(item.current_tags)
        self.assertIs(cache.keys(["a", "b"]), first)          # 同じ並びは覚えた結果
        item.current_tags.append("c")
        self.assertEqual(summarize_selection([item], cache)[2].key, "c")
        item.current_tags.pop()                                # Undo で元の並びに戻った
        self.assertIs(cache.keys(item.current_tags), first)

    def test_cache_forgets_everything_past_its_limit(self):
        cache = TagKeyCache(limit=2)
        cache.keys(["a"])
        cache.keys(["b"])
        third = cache.keys(["c"])                             # 上限を超えたので、覚え直す
        self.assertEqual(third.ordered, ("c",))
        self.assertEqual(len(cache._entries), 1)



class FilterItemsTest(unittest.TestCase):
    def setUp(self):
        self.a = make_item(["1girl", "long_hair", "smile"])
        self.b = make_item(["1girl", "short hair"])
        self.c = make_item(["1boy", "Smile"])
        self.items = [self.a, self.b, self.c]

    def test_and_or(self):
        self.assertEqual(filter_items(self.items, ["1girl", "smile"], FILTER_ALL), [self.a])
        self.assertEqual(filter_items(self.items, ["1girl", "smile"], FILTER_ANY), [self.a, self.b, self.c])
        self.assertEqual(filter_items(self.items, ["1boy", "short_hair"], FILTER_ANY), [self.b, self.c])

    def test_xor_keeps_images_with_exactly_one_of_the_tags(self):
        self.assertEqual(filter_items(self.items, ["1girl", "smile"], FILTER_XOR), [self.b, self.c])   # a は両方
        self.assertEqual(filter_items(self.items, ["1girl", "1boy", "smile"], FILTER_XOR), [self.b])   # a・c は 2 つ持つ
        self.assertEqual(filter_items(self.items, ["1girl", "1boy"], FILTER_XOR), [self.a, self.b, self.c])
        self.assertEqual(filter_items(self.items, ["smile"], FILTER_XOR), [self.a, self.c])   # 1 つなら OR と同じ
        self.assertEqual(filter_items(self.items, ["red_eyes", "blue_eyes"], FILTER_XOR), [])

    def test_not_keeps_images_with_none_of_the_tags(self):
        self.assertEqual(filter_items(self.items, ["1girl", "smile"], FILTER_NOT), [])
        self.assertEqual(filter_items(self.items, ["1boy", "long hair"], FILTER_NOT), [self.b])
        self.assertEqual(filter_items(self.items, ["red_eyes"], FILTER_NOT), self.items)
        self.assertEqual(filter_items(self.items, [], FILTER_NOT), self.items)        # タグがなければ絞り込まない

    def test_spelling_variants_are_the_same_tag(self):
        self.assertEqual(filter_items(self.items, ["long hair"]), [self.a])
        self.assertEqual(filter_items(self.items, [" SMILE "]), [self.a, self.c])

    def test_no_match_and_no_tags(self):
        self.assertEqual(filter_items(self.items, ["red_eyes"]), [])
        self.assertEqual(filter_items(self.items, ["red_eyes", "smile"], FILTER_ALL), [])
        self.assertEqual(filter_items(self.items, []), self.items)
        self.assertEqual(filter_items(self.items, ["", "  "]), self.items)
        self.assertIsNot(filter_items(self.items, []), self.items)

    def test_shares_the_cache(self):
        cache = TagKeyCache()
        filter_items(self.items, ["smile"], FILTER_ALL, cache)
        self.assertEqual(len(cache._entries), 3)

class KeepTagOrderTest(unittest.TestCase):
    def test_shown_rows_keep_their_order_and_new_ones_go_to_the_position(self):
        shown = ["a", "b", "c"]
        keys = ["n", "c", "a"]
        self.assertEqual(keep_tag_order(shown, keys), ["a", "c", "n"])
        self.assertEqual(keep_tag_order(shown, keys, NEW_TAGS_FIRST), ["n", "a", "c"])
        self.assertEqual(keep_tag_order(shown, keys, 1), ["a", "n", "c"])
        self.assertEqual(keep_tag_order(shown, keys, 99), ["a", "c", "n"])
        self.assertEqual(keep_tag_order([], keys), keys)


if __name__ == "__main__":
    unittest.main()
