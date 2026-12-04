"""タグエディタ（v0.15 段階 3）の表示のモデルのテスト（画面は出さない）。"""

import os
import time
import unittest
from unittest import mock

from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QModelIndex, Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.dataset import ImageItem
    from core.tag_index import summarize_selection
    from core.tag_translation import SOURCE_CSV, SOURCE_MACHINE
    from ui.thumbnails import ThumbnailIconCache, get_thumbnail_loader
    from ui.views.tag_editor_models import (
        COUNT_ORDER_ASC, COUNT_ORDER_DESC, COUNT_ORDER_NAME, ImageListModel, ItemRole, SelectionTagsModel,
        TagCountsModel, TagKeyRole, arrange_entries,
    )

BOX = 32


def wait_until(predicate, seconds=10.0):
    deadline = time.time() + seconds
    while not predicate() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


class _SignalLog:
    """dataChanged の行と役割を記録する（モデルを持たない）。"""

    def __init__(self):
        self.changes = []

    def on_data_changed(self, top_left, _bottom_right, roles=()):
        self.changes.append((top_left.row(), list(roles)))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ImageListModelTest(TempDirTestCase):
    def tearDown(self):
        get_thumbnail_loader().stop_all()
        wait_until(lambda: not get_thumbnail_loader()._running)
        super().tearDown()

    def make_item(self, name, tags=None):
        """画像を作る。tags が None なら txt を作らない（txt のない画像）。"""
        path = self.tmp / f"{name}.png"
        image = QImage(64, 48, QImage.Format_RGB32)
        image.fill(QColor("blue"))
        self.assertTrue(image.save(str(path)))
        if tags is not None:
            path.with_suffix(".txt").write_text(", ".join(tags), encoding="utf-8")
        return ImageItem(path)

    def test_rows_text_and_items_without_txt_are_shown_gray(self):
        with_txt, without_txt = self.make_item("a", ["x", "y"]), self.make_item("b")
        model = ImageListModel(ThumbnailIconCache(box=BOX))
        model.set_items([with_txt, without_txt])
        self.assertEqual(model.rowCount(), 2)
        first, second = model.index(0), model.index(1)
        self.assertEqual(model.data(first), "a.png")
        self.assertIn("txt", model.data(second))
        self.assertIs(model.data(first, ItemRole), with_txt)
        self.assertIsNone(model.data(first, Qt.ForegroundRole))
        self.assertIsNotNone(model.data(second, Qt.ForegroundRole))   # Q1: 灰色。編集の対象にしない
        self.assertIn("txt", model.data(second, Qt.ToolTipRole))
        self.assertEqual(model.row_of(without_txt), 1)
        model.cancel_loading()

    def test_thumbnails_are_loaded_only_for_requested_rows_and_cached(self):
        items = [self.make_item(f"i{n}", ["t"]) for n in range(5)]
        cache = ThumbnailIconCache(box=BOX)
        model = ImageListModel(cache)
        log = _SignalLog()
        model.dataChanged.connect(log.on_data_changed)
        model.set_items(items)
        self.assertTrue(model.data(model.index(1), Qt.DecorationRole).isNull())   # まだ読んでいない
        model.data(model.index(3), Qt.DecorationRole)
        self.assertEqual(model.loading_count(), 2)
        self.assertTrue(wait_until(lambda: model.loading_count() == 0))
        self.assertEqual(sorted(row for row, roles in log.changes if Qt.DecorationRole in roles), [1, 3])
        self.assertEqual(len(cache), 2)                                       # 求められた行だけ
        self.assertFalse(model.data(model.index(1), Qt.DecorationRole).isNull())
        self.assertEqual(model.loading_count(), 0)                            # 読んだものは頼まない

    def test_rows_requested_close_together_are_loaded_in_one_batch(self):
        # スクロールの描き直しは 2 回に分かれることがある。少し待ってまとめ、読み込みを 1 回にする
        # （読み込みが終わるたびに、GUI スレッドでごみの回収が走るため）
        items = [self.make_item(f"b{n}", ["t"]) for n in range(4)]
        model = ImageListModel(ThumbnailIconCache(box=BOX))
        model.set_items(items)
        loader = get_thumbnail_loader()
        start = CallRecorder(side_effect=loader.start)
        with mock.patch.object(loader, "start", start):
            model.data(model.index(0), Qt.DecorationRole)
            QApplication.processEvents()          # すぐには頼まない
            model.data(model.index(2), Qt.DecorationRole)
            self.assertTrue(wait_until(lambda: model.loading_count() == 0))
        self.assertEqual(len(start.calls), 1)
        self.assertEqual(start.calls[0][0][0], [str(items[0].image_path), str(items[2].image_path)])

    def test_resetting_the_items_drops_results_of_the_previous_loading(self):
        items = [self.make_item(f"r{n}", ["t"]) for n in range(3)]
        cache = ThumbnailIconCache(box=BOX)
        model = ImageListModel(cache)
        model.set_items(items)
        model.data(model.index(0), Qt.DecorationRole)
        QApplication.processEvents()          # 読み込みを始める
        model.set_items(items[1:])            # 作り直すと、前の読み込みはやめる
        self.assertEqual(model.loading_count(), 0)
        self.assertTrue(wait_until(lambda: not get_thumbnail_loader()._running))
        self.assertEqual(model.rowCount(), 2)


def _item(name, tags):
    item = ImageItem.__new__(ImageItem)
    from pathlib import Path
    item.image_path = Path(f"/data/{name}.png")
    item.relative_path = Path(f"{name}.png")
    item.current_tags = list(tags)
    item.has_txt = True
    return item


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class SelectionTagsModelTest(unittest.TestCase):
    def test_tags_with_counts_and_the_items_that_have_them(self):
        first, second = _item("a", ["solo", "smile"]), _item("b", ["smile"])
        model = SelectionTagsModel()
        model.set_summary(summarize_selection([first, second], classify=lambda tag: "expr"), 2,
                          category_label=lambda category: f"<{category}>")
        self.assertEqual(model.rowCount(), 2)
        smile = model.index(1, SelectionTagsModel.COLUMN_TAG)
        self.assertEqual(model.data(smile), "smile")
        self.assertEqual(model.data(model.index(1, SelectionTagsModel.COLUMN_COUNT)), "2/2")
        self.assertEqual(model.data(model.index(0, SelectionTagsModel.COLUMN_COUNT)), "1/2")
        self.assertEqual(model.data(model.index(0, SelectionTagsModel.COLUMN_CATEGORY)), "<expr>")
        self.assertEqual(model.data(smile, TagKeyRole), "smile")
        self.assertEqual(model.rowCount(smile), 2)
        child = model.index(1, 0, smile)
        self.assertEqual(model.data(child), "b.png")
        self.assertIs(model.item_at(child), second)
        self.assertEqual(model.usage_at(child).key, "smile")
        self.assertEqual(model.parent(child).row(), 1)
        self.assertFalse(model.parent(smile).isValid())
        self.assertEqual(model.rowCount(child), 0)
        self.assertFalse(model.index(5, 0).isValid())
        self.assertEqual(model.row_of_key("solo"), 0)
        self.assertEqual(model.row_of_key("missing"), -1)

    def test_translation_column_marks_machine_translations(self):
        model = SelectionTagsModel()
        table = {"smile": ("笑顔", SOURCE_CSV), "solo": ("ひとり", SOURCE_MACHINE)}
        model.set_summary(summarize_selection([_item("a", ["solo", "smile", "blush"])]), 1,
                          translate=lambda key: table.get(key, ("", "")))
        solo, smile, blush = (model.index(row, SelectionTagsModel.COLUMN_TRANSLATION) for row in range(3))
        self.assertEqual([model.data(index) for index in (solo, smile, blush)], ["ひとり", "笑顔", ""])
        self.assertEqual(model.headerData(SelectionTagsModel.COLUMN_TRANSLATION, Qt.Horizontal), "訳")
        self.assertIn("笑顔", model.data(smile, Qt.ToolTipRole))
        self.assertTrue(model.data(solo, Qt.FontRole).italic())              # 自動翻訳は色と斜体で分ける
        self.assertIsNotNone(model.data(solo, Qt.ForegroundRole))
        self.assertIsNone(model.data(smile, Qt.FontRole))
        self.assertIsNone(model.data(smile, Qt.ForegroundRole))
        self.assertEqual(model.data(smile, TagKeyRole), "smile")
        child = model.index(0, SelectionTagsModel.COLUMN_TRANSLATION, model.index(1, 0))
        self.assertIsNone(model.data(child))                                 # 画像の行には出さない
        log = _SignalLog()
        model.dataChanged.connect(log.on_data_changed)
        model.set_translate(None)
        self.assertEqual(model.data(model.index(1, SelectionTagsModel.COLUMN_TRANSLATION)), "")
        self.assertEqual(len(log.changes), 1)

    def test_single_selection_hides_the_count(self):
        model = SelectionTagsModel()
        model.set_summary(summarize_selection([_item("a", ["solo"])]), 1)
        self.assertEqual(model.data(model.index(0, SelectionTagsModel.COLUMN_COUNT)), "")
        self.assertEqual(model.data(model.index(0, SelectionTagsModel.COLUMN_CATEGORY)), "")
        model.set_summary([], 0)
        self.assertEqual(model.rowCount(), 0)
        self.assertIsNone(model.usage_at(QModelIndex()))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagCountsModelTest(unittest.TestCase):
    def test_entries_are_shown_with_counts(self):
        model = TagCountsModel()
        model.set_entries([("long hair", "long_hair", 3), ("smile", "smile", 1)])
        self.assertEqual(model.rowCount(), 2)
        self.assertIn("long_hair", model.data(model.index(0)))
        self.assertIn("3", model.data(model.index(0)))
        self.assertEqual(model.data(model.index(1), TagKeyRole), "smile")
        self.assertIsNone(model.entry_at(5))



@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ArrangeEntriesTest(unittest.TestCase):
    ENTRIES = [("smile", "smile", 3), ("long hair", "long_hair", 2), ("Blush", "Blush", 2), ("solo", "solo", 1)]

    def keys(self, *args):
        return [entry[0] for entry in arrange_entries(self.ENTRIES, *args)]

    def test_orders(self):
        self.assertEqual(self.keys("", COUNT_ORDER_DESC), ["smile", "long hair", "Blush", "solo"])
        self.assertEqual(self.keys("", COUNT_ORDER_ASC), ["solo", "long hair", "Blush", "smile"])   # 同数は元の順
        self.assertEqual(self.keys("", COUNT_ORDER_NAME), ["Blush", "long hair", "smile", "solo"])

    def test_name_descending_and_kana_order(self):
        self.assertEqual(self.keys("", "name_desc"), ["solo", "smile", "long hair", "Blush"])
        entries = [("ね", "ねこ", 1), ("イ", "イヌ", 1), ("あ", "あめ", 1), ("ウ", "ウマ", 1)]
        self.assertEqual([entry[1] for entry in arrange_entries(entries, "", "name")],
                         ["あめ", "イヌ", "ウマ", "ねこ"])                     # カタカナも 50音の順に混ぜる

    def test_category_order_then_count(self):
        rank = {"smile": 1, "long hair": 0, "Blush": 1, "solo": 0}
        keys = [entry[0] for entry in arrange_entries(self.ENTRIES, "", "category", lambda entry: rank[entry[0]])]
        self.assertEqual(keys, ["long hair", "solo", "smile", "Blush"])

    def test_filter_by_label_or_key_ignoring_case(self):
        self.assertEqual(self.keys("  BL ", COUNT_ORDER_DESC), ["Blush"])
        self.assertEqual(self.keys("g_h"), ["long hair"])      # 表記
        self.assertEqual(self.keys("g h"), ["long hair"])      # キー
        self.assertEqual(self.keys("zzz"), [])
        self.assertEqual(len(self.keys("   ")), 4)

    def test_does_not_change_the_given_list(self):
        entries = list(self.ENTRIES)
        arrange_entries(entries, "s", COUNT_ORDER_NAME)
        self.assertEqual(entries, self.ENTRIES)

if __name__ == "__main__":
    unittest.main()
