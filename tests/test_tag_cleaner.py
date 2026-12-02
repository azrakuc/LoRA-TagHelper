"""Characterization tests for core.tag_cleaner."""

from tests.helpers import TempDirTestCase
from core.dataset import DatasetModel
from core.tag_cleaner import CheckTagSummary, TagCleaner, exclude_always_delete_tags


class ExcludeAlwaysDeleteTagsTest(TempDirTestCase):
    def test_exact_match_exclusion_keeps_order_and_duplicates(self):
        self.assertEqual(
            exclude_always_delete_tags(["b", "a", "Solo", "solo", "b"], ["solo"]),
            ["b", "a", "Solo", "b"],
        )
        self.assertEqual(exclude_always_delete_tags([], ["x"]), [])
        self.assertEqual(exclude_always_delete_tags(["x"], []), ["x"])


class TagCleanerTest(TempDirTestCase):
    def load(self, captions):
        dataset = DatasetModel(str(self.make_dataset_folder(captions)))
        return dataset, TagCleaner(dataset)

    def test_auto_clean_removes_always_tags_and_builds_summaries(self):
        dataset, cleaner = self.load({
            "1.png": "masterpiece, 1girl, smile, masterpiece",
            "2.png": "1girl, solo",
            "3.png": None,
        })
        cleaner.auto_clean(["masterpiece", "solo"], ["1girl", "solo", "smile", "absent"])
        first, second, third = dataset.items
        self.assertEqual(first.current_tags, ["1girl", "smile"])
        self.assertEqual(first.removed_always_tags, ["masterpiece"])
        self.assertEqual(first.deleted_tags, ["masterpiece"])
        self.assertEqual(second.current_tags, ["1girl"])
        # Every removed occurrence is counted, including duplicates.
        self.assertEqual(cleaner.always_removed_count, 3)
        # Tags in both lists are treated as always-delete; zero-hit tags are skipped.
        self.assertEqual([s.tag for s in cleaner.get_summaries()], ["1girl", "smile"])
        self.assertEqual(cleaner.tag_summaries["1girl"].matching_items, [first, second])
        self.assertEqual(third.current_tags, [])

    def test_auto_clean_is_exact_match(self):
        dataset, cleaner = self.load({"1.png": "Masterpiece, masterpiece_x, masterpiece"})
        cleaner.auto_clean(["masterpiece"], [])
        self.assertEqual(dataset.items[0].current_tags, ["Masterpiece", "masterpiece_x"])

    def test_update_summaries_skips_items_without_txt(self):
        dataset, cleaner = self.load({"1.png": "a", "2.png": None})
        dataset.items[1].current_tags = ["a"]
        cleaner.update_summaries(["a"])
        self.assertEqual(cleaner.tag_summaries["a"].matching_items, [dataset.items[0]])

    def test_summary_counts_and_status(self):
        dataset, cleaner = self.load({"1.png": "a", "2.png": "a"})
        cleaner.update_summaries(["a"])
        summary = cleaner.tag_summaries["a"]
        dataset.items[0].is_checked = True
        self.assertEqual((summary.total_count, summary.checked_count, summary.unchecked_count), (2, 1, 1))
        self.assertEqual(summary.status_display, "保留")
        summary.action = "delete_all"
        self.assertEqual(summary.status_display, "全削除")
        summary.action = "delete_checked"
        self.assertEqual(summary.status_display, "確認済のみ削除")
        self.assertEqual(CheckTagSummary("x").action, "keep")

    def test_apply_delete_checked(self):
        dataset, cleaner = self.load({"1.png": "a, b", "2.png": "a"})
        cleaner.update_summaries(["a"])
        dataset.items[0].is_checked = True
        records = cleaner.apply_action_to_tag("a", "delete_checked")
        self.assertEqual(records, [{
            "filename": "1.png", "deleted_tag": "a",
            "before_caption": "a, b", "after_caption": "b", "is_checked": True,
        }])
        self.assertEqual(dataset.items[0].current_tags, ["b"])
        self.assertEqual(dataset.items[0].deleted_tags, ["a"])
        self.assertEqual(dataset.items[1].current_tags, ["a"])
        self.assertEqual(cleaner.tag_summaries["a"].action, "delete_checked")

    def test_apply_delete_all_and_keep(self):
        dataset, cleaner = self.load({"1.png": "a, b", "2.png": "a"})
        cleaner.update_summaries(["a"])
        self.assertEqual(cleaner.apply_action_to_tag("a", "keep"), [])
        self.assertEqual(dataset.items[0].current_tags, ["a", "b"])
        records = cleaner.apply_action_to_tag("a", "delete_all")
        self.assertEqual([r["filename"] for r in records], ["1.png", "2.png"])
        self.assertEqual(dataset.items[1].current_tags, [])
        # Second run finds nothing left to delete.
        self.assertEqual(cleaner.apply_action_to_tag("a", "delete_all"), [])

    def test_apply_unknown_tag(self):
        _, cleaner = self.load({"1.png": "a"})
        self.assertEqual(cleaner.apply_action_to_tag("missing", "delete_all"), [])

    def test_strip_weighted_tags(self):
        dataset, cleaner = self.load({"1.png": "(smile:1.2), a", "2.png": "b", "3.png": None})
        dataset.items[2].current_tags = ["(c)"]
        self.assertEqual(cleaner.strip_weighted_tags(), 1)
        self.assertEqual(dataset.items[0].current_tags, ["smile", "a"])
        self.assertEqual(dataset.items[2].current_tags, ["(c)"])

    def test_strip_weighted_tags_skips_protected_tags(self):
        # 重み除去の誤削除から除外したタグは、正規化して比べ、重みの除去で変えない
        dataset, cleaner = self.load({"1.png": "Foo_Bar:1.2, baz:1.2"})
        self.assertEqual(cleaner.strip_weighted_tags(["foo bar:1.2"]), 1)
        self.assertEqual(dataset.items[0].current_tags, ["Foo_Bar:1.2", "baz"])

    def test_deduplicate_dataset_tags(self):
        dataset, cleaner = self.load({"1.png": "a, b, a, a", "2.png": "c, C"})
        self.assertEqual(cleaner.deduplicate_dataset_tags(), 2)
        self.assertEqual(dataset.items[0].current_tags, ["a", "b"])
        self.assertEqual(dataset.items[1].current_tags, ["c", "C"])

    def test_add_tags_to_items(self):
        dataset, cleaner = self.load({"1.png": "a", "2.png": None})
        first, second = dataset.items
        self.assertEqual(cleaner.add_tags_to_items("a, b , ,c", [first, second]), 2)
        self.assertEqual(first.current_tags, ["a", "b", "c"])
        self.assertEqual(second.current_tags, ["a", "b", "c"])
        self.assertTrue(second.has_txt)
        # Already present when compared normalized (Issue #1): case and "_"/space variants.
        self.assertEqual(cleaner.add_tags_to_items("A", [first]), 0)
        self.assertEqual(cleaner.add_tags_to_items("a", [first]), 0)
        self.assertEqual(cleaner.add_tags_to_items(" , ", [first]), 0)
        # The same tag typed twice is added once.
        self.assertEqual(cleaner.add_tags_to_items("new tag, new_tag, new tag", [first]), 1)
        self.assertEqual(first.current_tags, ["a", "b", "c", "new tag"])


class UpdateSummariesSinglePassTest(TempDirTestCase):
    """要チェックタグの集計は、要チェックタグごとに全画像を見ていたときと同じ結果になる（v0.15 段階 6）。"""

    VOCAB = ["a", "A", "b", "c", "long hair", "long_hair", "", "d", "e"]

    @staticmethod
    def one_tag_at_a_time(dataset, check_tags):
        result = {}
        for tag in check_tags:
            matching = [item for item in dataset.items if item.has_txt and tag in item.current_tags]
            if matching:
                result[tag] = matching
        return result

    def test_same_summaries_as_one_pass_per_tag(self):
        import random
        rng = random.Random(3)
        captions = {f"{n}.png": ", ".join(rng.sample(self.VOCAB, rng.randint(1, 6))) for n in range(40)}
        captions["none.png"] = None                        # txt のない画像は数えない
        dataset = DatasetModel(str(self.make_dataset_folder(captions)))
        cleaner = TagCleaner(dataset)
        dataset.items[3].current_tags.append("a")          # 同じタグが 2 回ある画像は 1 回だけ数える
        for check_tags in (["a", "b", "zzz"], ["long hair", "long_hair", "A", "a", "a"], [], ["", "d"]):
            cleaner.update_summaries(check_tags)
            expected = self.one_tag_at_a_time(dataset, check_tags)
            self.assertEqual(list(cleaner.tag_summaries), list(dict.fromkeys(t for t in check_tags if t in expected)))
            for tag, matching in expected.items():
                self.assertEqual(cleaner.tag_summaries[tag].matching_items, matching)
