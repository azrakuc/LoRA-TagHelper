"""タブ4「タグ編集」（TagEditorView、v0.15 段階 3）のテスト。画面は出さない。"""

import os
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
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QListView, QWidget

    APP = QApplication.instance() or QApplication([])

    from core.backup_manager import BackupManager
    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.tag_index import summarize_selection
    from core.tag_sorter import TagSorter, sort_options
    from core.tag_suggester import TagSuggestion
    from core.tag_translation import TagTranslator, TranslationStore
    from core.undo_stack import UndoStack
    from ui.dataset_events import Change, DatasetChange
    from ui.thumbnails import get_thumbnail_loader
    from ui.widgets import translation_ui
    from ui.views.tag_editor_dialogs import SET_EMPTY_ONLY, SET_REPLACE_ALL, ReplaceTagDialog
    from ui.views.tag_editor_models import COUNT_ORDERS, IMAGE_ROW_BACKGROUND, IMAGE_ROW_TEXT, WORK_DONE_COLOR
    from ui.views.tag_editor_view import (
        FILTER_MODES, POSITION_CHOICES, TARGET_ALL, TARGET_FILTERED, TARGETS, TagEditorView,
    )

CAPTIONS = {
    "a": "1girl, solo, smile",
    "b": "1girl, long_hair",
    "c": "1boy, smile",
}


def _accept_with_new_tag(dialog):
    """ReplaceTagDialog.exec の代わり: 置き換えた後のタグを入れて OK にする（部品を持たない）。"""
    dialog.edit_new.setText("grin")
    return QDialog.Accepted


def _cancel(_dialog):
    return QDialog.Rejected


class _Answer:
    """ask_set_to_all_mode の代わり: 決めた答えを返し、聞かれた内容を覚える（部品を持たない）。"""

    def __init__(self, mode):
        self.mode = mode
        self.asked = None

    def __call__(self, _parent, name, tag_count, empty_count, total):
        self.asked = (name, tag_count, empty_count, total)
        return self.mode


class _Log:
    """シグナルの回数を数える（部品を持たない）。"""

    def __init__(self):
        self.count = 0

    def on_signal(self, *_args):
        self.count += 1


class _EditorTestBase(TempDirTestCase):
    """タグエディタのテストの準備（3 枚のデータセットとエディタ）。"""

    def setUp(self):
        super().setUp()
        folder = self.tmp / "dataset"
        folder.mkdir()
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(QColor("green"))
        for name, caption in CAPTIONS.items():
            self.assertTrue(image.save(str(folder / f"{name}.png")))
            (folder / f"{name}.txt").write_text(caption, encoding="utf-8")
        self.dataset = DatasetModel()
        self.dataset.load(str(folder))
        self.undo = UndoStack()
        self.view = TagEditorView(self.dataset, self.undo, ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "view", None)
        self.log = _Log()
        self.view.data_changed.connect(self.log.on_signal)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def item(self, name):
        return next(item for item in self.dataset.items if item.image_path.stem == name)

    def tags(self, name):
        return self.item(name).current_tags

    def select(self, *names):
        self.view.select_items([self.item(name) for name in names])

    def select_tag(self, key, image_name=None):
        """中央の一覧で、タグの行（image_name を渡すとその画像の子の行）を選ぶ。"""
        model, tree = self.view.tags_model, self.view.tree_tags
        row = model.row_of_key(key)
        self.assertGreaterEqual(row, 0, key)
        index = model.index(row, 0)
        if image_name is not None:
            usage = model.usage_at(index)
            index = model.index(usage.items.index(self.item(image_name)), 0, index)
        tree.selectionModel().clearSelection()
        tree.setCurrentIndex(index)

    def undo_and_refresh(self):
        self.assertTrue(self.undo.undo(self.dataset))
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))



@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorViewTest(_EditorTestBase):
    def test_selected_tags_are_listed_with_counts(self):
        self.select("a", "b")
        model = self.view.tags_model
        self.assertEqual([usage.key for usage in model.usages()], ["1girl", "solo", "smile", "long hair"])
        self.assertEqual(model.data(model.index(0, model.COLUMN_COUNT)), "2/2")
        self.assertIn("2", self.view.lbl_status.text())

    def test_add_at_end_and_start_and_one_undo_restores(self):
        self.select("a", "b")
        self.view.edit_tag.setText("blush, smile")
        self.assertTrue(self.view.btn_add.isEnabled())
        self.assertTrue(self.view.add_from_input())
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile", "blush"])   # smile はあるので飛ばす
        self.assertEqual(self.tags("b"), ["1girl", "long_hair", "blush", "smile"])
        self.assertEqual(self.view.edit_tag.text(), "")
        self.assertEqual(self.log.count, 1)
        self.view.combo_position.setCurrentIndex(POSITION_CHOICES.index("start"))
        self.view.edit_tag.setText("masterpiece")
        self.view.add_from_input()
        self.assertEqual(self.tags("b")[0], "masterpiece")
        self.undo_and_refresh()
        self.assertEqual(self.tags("b"), ["1girl", "long_hair", "blush", "smile"])
        self.undo_and_refresh()
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])

    def test_add_at_a_given_position(self):
        self.select("a")
        self.view.combo_position.setCurrentIndex(POSITION_CHOICES.index("index"))
        self.assertTrue(self.view.spin_position.isEnabled())
        self.view.spin_position.setValue(2)
        self.view.edit_tag.setText("blue_eyes")
        self.view.add_from_input()
        self.assertEqual(self.tags("a"), ["1girl", "blue_eyes", "solo", "smile"])

    def test_remove_a_tag_from_the_selection_or_from_one_image(self):
        self.select("a", "b", "c")
        self.select_tag("1girl")
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.tags("a"), ["solo", "smile"])
        self.assertEqual(self.tags("b"), ["long_hair"])
        self.select_tag("smile", image_name="c")       # c だけから
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.tags("c"), ["1boy"])
        self.assertEqual(self.tags("a"), ["solo", "smile"])
        self.assertEqual(self.undo.depth, 2)

    def test_rename_only_the_selected_images(self):
        self.select("a")
        self.select_tag("smile")
        self.view.edit_tag.setText("grin")
        self.assertTrue(self.view.btn_rename.isEnabled())
        self.assertTrue(self.view.rename_selected_tag())
        self.assertEqual(self.tags("a"), ["1girl", "solo", "grin"])
        self.assertEqual(self.tags("c"), ["1boy", "smile"])

    def test_move_a_tag_when_one_image_is_selected(self):
        self.select("a")
        self.select_tag("smile")
        self.assertTrue(self.view.btn_up.isEnabled())
        self.assertTrue(self.view.move_selected_tag_up())
        self.assertEqual(self.tags("a"), ["1girl", "smile", "solo"])
        self.assertTrue(self.view.move_selected_tag_up())     # 動かしたタグを選んだまま
        self.assertEqual(self.tags("a"), ["smile", "1girl", "solo"])
        self.assertFalse(self.view.move_selected_tag_up())    # 先頭より上はない
        self.select("a", "b")
        self.select_tag("1girl")
        self.assertFalse(self.view.btn_up.isEnabled())        # 2 枚のときは動かせない
        self.assertFalse(self.view.move_selected_tag_down())

    def test_all_tags_and_common_tags_lists(self):
        counts = self.view.counts_model
        entries = [counts.entry_at(row) for row in range(counts.rowCount())]
        self.assertEqual(entries[0][0], "1girl")
        self.assertEqual(entries[0][2], 2)
        self.select("a", "c")
        self.view.radio_common.setChecked(True)
        self.assertEqual([counts.entry_at(row)[0] for row in range(counts.rowCount())], ["smile"])
        self.view.list_counts.setCurrentIndex(counts.index(0))
        self.select("b")
        self.view.radio_all.setChecked(True)
        row = next(row for row in range(counts.rowCount()) if counts.entry_at(row)[0] == "solo")
        self.view.list_counts.setCurrentIndex(counts.index(row))
        self.assertTrue(self.view.add_listed_tags())
        self.assertEqual(self.tags("b"), ["1girl", "long_hair", "solo"])
        self.assertTrue(self.view.remove_listed_tags())
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        solo = next(counts.entry_at(r) for r in range(counts.rowCount()) if counts.entry_at(r)[0] == "solo")
        self.assertEqual(solo[2], 1)                         # 全タグの件数も変わる

    def counts_keys(self):
        counts = self.view.counts_model
        return [counts.entry_at(row)[0] for row in range(counts.rowCount())]

    def test_counts_list_can_be_filtered_and_sorted(self):
        self.assertEqual(self.counts_keys(), ["1girl", "smile", "1boy", "long hair", "solo"])
        self.view.combo_count_order.setCurrentIndex(2)                  # 名前順
        self.assertEqual(self.counts_keys(), ["1boy", "1girl", "long hair", "smile", "solo"])
        self.view.combo_count_order.setCurrentIndex(1)                  # 件数の少ない順
        self.assertEqual(self.counts_keys(), ["1boy", "long hair", "solo", "1girl", "smile"])
        self.view.edit_count_filter.setText("S")                        # 大文字・小文字を区別しない
        self.assertEqual(self.counts_keys(), ["solo", "smile"])
        self.view.edit_count_filter.setText("long_")                    # 表記（下線あり）でも絞り込める
        self.assertEqual(self.counts_keys(), ["long hair"])
        self.view.edit_count_filter.clear()
        self.assertEqual(len(self.counts_keys()), 5)

    def test_counts_filter_works_on_common_tags_and_keeps_the_selection(self):
        self.select("a", "b")
        self.view.radio_common.setChecked(True)
        self.assertEqual(self.counts_keys(), ["1girl"])
        self.view.radio_all.setChecked(True)
        counts = self.view.counts_model
        self.view.list_counts.setCurrentIndex(counts.index(self.counts_keys().index("smile")))
        self.view.edit_count_filter.setText("i")                        # smile は残る
        selected = [index.row() for index in self.view.list_counts.selectionModel().selectedRows()]
        self.assertEqual([self.counts_keys()[row] for row in selected], ["smile"])
        self.view.edit_count_filter.setText("girl")
        self.view.radio_common.setChecked(True)
        self.assertEqual(self.counts_keys(), ["1girl"])
        self.view.edit_count_filter.setText("solo")
        self.assertEqual(self.counts_keys(), [])
        self.assertFalse(self.view.btn_add_listed.isEnabled())

    def shown(self):
        return [item.image_path.stem for item in self.view.image_model.items()]

    def selected_names(self):
        return [item.image_path.stem for item in self.view.selected_items()]

    def select_listed(self, key):
        counts = self.view.counts_model
        self.view.list_counts.setCurrentIndex(counts.index(self.counts_keys().index(key)))

    def test_filter_images_by_tags_and_or(self):
        self.view.edit_image_filter.setText("1girl, smile")
        self.assertEqual(self.shown(), ["a", "b", "c"])          # 打ち終わるまでは絞り込まない
        self.view.apply_image_filter()
        self.assertEqual(self.shown(), ["a"])
        self.assertTrue(self.view.is_filtered())
        self.assertIn("1", self.view.lbl_status.text())
        self.view.filter_mode_buttons["any"].click()              # OR（右の一覧で選んでいなければ、入力欄のタグで）
        self.assertEqual(self.shown(), ["a", "b", "c"])
        self.view.edit_image_filter.setText("long hair, 1boy")    # 表記ゆれも同じタグ
        self.view.apply_image_filter()
        self.assertEqual(self.shown(), ["b", "c"])
        self.view.edit_image_filter.setText("red_eyes")
        self.view.apply_image_filter()
        self.assertEqual(self.shown(), [])
        self.view.clear_image_filter()
        self.assertEqual(self.shown(), ["a", "b", "c"])
        self.assertFalse(self.view.is_filtered())
        self.assertFalse(self.view.btn_clear_filter.isEnabled())

    def test_filter_modes_xor_and_not(self):
        self.assertEqual(FILTER_MODES, ("all", "any", "xor", "not"))      # ボタンの並びと同じ
        self.assertEqual(list(self.view.filter_mode_buttons), list(FILTER_MODES))
        self.assertEqual(self.view.filter_mode(), "all")                  # 何も押していなければ AND
        self.assertEqual(self.pressed(), [])                              # 初めは、どれも押されていない
        self.view.edit_image_filter.setText("1girl, smile")
        self.view.filter_mode_buttons["xor"].click()
        self.assertEqual(self.view.filter_mode(), "xor")
        self.assertIn("XOR", self.view.lbl_filter_mode.text())
        self.assertEqual(self.shown(), ["b", "c"])               # a は両方持つので外れる
        self.view.filter_mode_buttons["not"].click()
        self.assertEqual(self.shown(), [])
        self.view.edit_image_filter.setText("1boy, smile")
        self.view.apply_image_filter()
        self.assertEqual(self.shown(), ["b"])

    def test_filter_by_the_tags_chosen_in_the_right_list(self):
        self.assertFalse(self.view.filter_by_listed_tags())          # 選んでいなければ何もしない
        self.view.filter_mode_buttons["not"].click()                 # タグも入力もなければ、条件が変わるだけ
        self.assertEqual(self.shown(), ["a", "b", "c"])
        self.select_listed("smile")
        self.view.filter_mode_buttons["all"].click()                 # 押した条件で、選んだタグを絞り込む
        self.assertEqual(self.view.edit_image_filter.text(), "smile")
        self.assertEqual(self.shown(), ["a", "c"])
        self.view.filter_mode_buttons["not"].click()                 # 同じタグで、条件だけ変える
        self.assertEqual(self.shown(), ["b"])
        self.view.filter_mode_buttons["xor"].click()
        self.assertEqual(self.shown(), ["a", "c"])

    def test_tag_rows_are_open_by_default_and_can_be_folded_all_at_once(self):
        self.select("a", "b")
        tree, model = self.view.tree_tags, self.view.tags_model
        parents = [model.index(row, 0) for row in range(model.rowCount())]
        self.assertTrue(parents)
        self.assertTrue(all(tree.isExpanded(index) for index in parents))
        self.view.btn_collapse_all.click()
        self.assertFalse(any(tree.isExpanded(index) for index in parents))
        self.view.btn_expand_all.click()
        self.assertTrue(all(tree.isExpanded(index) for index in parents))
        self.select("c")                                          # 選び直すと、また開いた状態で始まる
        parents = [model.index(row, 0) for row in range(model.rowCount())]
        self.assertTrue(all(tree.isExpanded(index) for index in parents))

    def test_filter_keeps_the_selection_of_remaining_images(self):
        self.select("a", "b", "c")
        self.view.filter_by_tags(["1girl"])
        self.assertEqual(self.shown(), ["a", "b"])
        self.assertEqual(self.selected_names(), ["a", "b"])
        self.assertEqual(self.undo.depth, 0)                      # 絞り込みは Undo に積まない

    def test_filter_by_the_selected_tag(self):
        self.select("a", "c")
        self.select_tag("smile")
        self.assertTrue(self.view.filter_by_selected_tags())
        self.assertEqual(self.view.edit_image_filter.text(), "smile")
        self.assertEqual(self.shown(), ["a", "c"])
        self.view.tree_tags.selectionModel().clearSelection()
        self.select_listed("long hair")                            # 中央で選んでいなければ右の一覧
        self.assertTrue(self.view.filter_by_selected_tags())
        self.assertEqual(self.shown(), ["b"])

    def test_edited_images_stay_in_the_filtered_list(self):
        self.view.filter_by_tags(["smile"])
        self.select_listed("smile")
        self.assertTrue(self.view.remove_listed_tags(TARGET_FILTERED))
        self.assertEqual(self.tags("a"), ["1girl", "solo"])
        self.assertEqual(self.tags("c"), ["1boy"])
        self.assertEqual(self.shown(), ["a", "c"])                # 条件に合わなくなっても消えない
        self.view.refresh_items()                                  # 読み込み直すと、絞り込み直す
        self.assertEqual(self.shown(), [])

    def test_add_and_remove_to_filtered_or_all_images_with_one_undo(self):
        self.view.filter_by_tags(["1girl"])
        self.select_listed("1boy")
        self.view.combo_listed_target.setCurrentIndex(TARGETS.index(TARGET_FILTERED))
        self.assertTrue(self.view.btn_add_listed.isEnabled())     # 画像を選んでいなくても
        self.view.btn_add_listed.click()
        self.assertEqual(self.tags("a")[-1], "1boy")
        self.assertEqual(self.tags("b")[-1], "1boy")
        self.assertEqual(self.tags("c"), ["1boy", "smile"])
        self.assertEqual(self.undo.depth, 1)
        self.select_listed("smile")
        self.view.combo_listed_target.setCurrentIndex(TARGETS.index(TARGET_ALL))
        self.view.btn_remove_listed.click()
        self.assertEqual(self.tags("c"), ["1boy"])                # 絞り込んでいない画像からも
        self.assertEqual(self.tags("a"), ["1girl", "solo", "1boy"])
        self.assertEqual(self.undo.depth, 2)
        self.assertEqual(len(self.undo._undo_steps[-1]), 2)       # 変わった画像だけを記録
        self.undo_and_refresh()
        self.assertEqual(self.tags("c"), ["1boy", "smile"])
        self.undo_and_refresh()
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        self.assertEqual(self.log.count, 2)

    def test_targets_skip_images_without_txt(self):
        self.item("c").has_txt = False
        self.view.refresh_items()
        self.assertEqual(self.view.add_tags_to(TARGET_ALL, ["blush"]), True)
        self.assertEqual(self.tags("c"), ["1boy", "smile"])
        self.assertEqual(self.tags("b")[-1], "blush")

    def test_replace_in_all_images_with_one_undo(self):
        self.select("a")
        self.assertEqual(self.view.replace_in_all_images("smile", "grin"), 2)   # 選んでいない c も
        self.assertEqual(self.tags("a"), ["1girl", "solo", "grin"])
        self.assertEqual(self.tags("c"), ["1boy", "grin"])
        self.assertEqual(self.undo.depth, 1)
        self.assertEqual(len(self.undo._undo_steps[-1]), 2)
        self.assertEqual(self.view.replace_in_all_images("red_eyes", "blue_eyes"), 0)
        self.assertEqual(self.undo.depth, 1)
        self.undo_and_refresh()
        self.assertEqual(self.tags("c"), ["1boy", "smile"])

    def test_replace_dialog_counts_and_enables_ok(self):
        self.view._sync_index()
        dialog = ReplaceTagDialog(self.view._index.count, "smile")
        ok = dialog.buttons.button(QDialogButtonBox.Ok)
        self.assertIn("2", dialog.lbl_count.text())
        self.assertFalse(ok.isEnabled())                 # 後のタグがない
        dialog.edit_new.setText("smile")
        self.assertFalse(ok.isEnabled())                 # 同じタグ
        dialog.edit_new.setText("grin")
        self.assertTrue(ok.isEnabled())
        self.assertEqual(dialog.tags(), ("smile", "grin"))
        dialog.edit_new.setText("grin, blush")
        self.assertFalse(ok.isEnabled())                 # 1 つずつ
        self.assertIsNone(dialog.tags())
        dialog.edit_new.setText("grin")
        dialog.edit_old.setText("red_eyes")
        self.assertIn("0", dialog.lbl_count.text())
        self.assertFalse(ok.isEnabled())                 # ある画像がない
        dialog.edit_old.setText("Long Hair")             # 表記ゆれも数える
        self.assertIn("1", dialog.lbl_count.text())
        self.assertTrue(ok.isEnabled())

    def test_replace_dialog_starts_with_the_selected_tag(self):
        self.select("a")
        self.select_tag("smile")
        with mock.patch.object(ReplaceTagDialog, "exec", _accept_with_new_tag):
            self.assertEqual(self.view.open_replace_dialog(), 2)
        self.assertEqual(self.tags("c"), ["1boy", "grin"])
        with mock.patch.object(ReplaceTagDialog, "exec", _cancel):
            self.assertEqual(self.view.open_replace_dialog(), 0)
        self.assertEqual(self.undo.depth, 1)

    def test_all_tags_are_recounted_after_the_replace_dialog(self):
        self.select("a")
        self.view.radio_common.setChecked(True)
        self.view.edit_tag.setText("blush")
        self.view.add_from_input()                       # 共通タグを出している間の変更
        with mock.patch.object(ReplaceTagDialog, "exec", _cancel):
            self.view.open_replace_dialog()              # ダイアログが件数を合わせても
        self.view.radio_all.setChecked(True)
        self.assertIn("blush", self.counts_keys())       # 全タグの一覧は作り直される

    def clipboard(self):
        return QApplication.clipboard()

    def test_copy_one_image_to_the_clipboard(self):
        self.select("a")
        self.assertTrue(self.view.btn_copy.isEnabled())
        self.assertTrue(self.view.copy_tags())
        self.assertEqual(self.clipboard().text(), "1girl, solo, smile")
        self.select("a", "b")
        self.assertFalse(self.view.btn_copy.isEnabled())     # 2 枚以上ではコピーしない（T3）
        self.clipboard().setText("unchanged")
        self.assertFalse(self.view.copy_tags())
        self.assertEqual(self.clipboard().text(), "unchanged")

    def test_paste_replaces_the_tags_of_the_selected_images(self):
        self.select("a")
        self.view.copy_tags()
        self.select("b", "c")
        self.assertTrue(self.view.paste_tags())
        self.assertEqual(self.tags("b"), ["1girl", "solo", "smile"])
        self.assertEqual(self.tags("c"), ["1girl", "solo", "smile"])
        self.assertEqual(self.undo.depth, 1)
        self.undo_and_refresh()
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        self.assertEqual(self.tags("c"), ["1boy", "smile"])

    def test_paste_text_from_other_apps_and_add_only_missing_tags(self):
        self.clipboard().setText(" blush ,, Smile, blush, red_eyes\n")
        self.select("c")
        self.assertTrue(self.view.paste_tags_adding())
        self.assertEqual(self.tags("c"), ["1boy", "smile", "blush", "red_eyes"])   # smile はある
        self.assertTrue(self.view.paste_tags())
        self.assertEqual(self.tags("c"), ["blush", "Smile", "red_eyes"])           # 重複は 1 つに
        self.assertEqual(self.undo.depth, 2)

    def test_empty_clipboard_changes_nothing(self):
        self.clipboard().setText(" , ")
        self.select("a")
        self.assertFalse(self.view.paste_tags())
        self.assertFalse(self.view.paste_tags_adding())
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.assertEqual(self.undo.depth, 0)

    def test_set_tags_to_empty_images_only(self):
        self.item("b").current_tags = []
        self.view.filter_by_tags(["smile"])                  # 絞り込んでいても全画像が対象（T6）
        self.select("a")
        answer = _Answer(SET_EMPTY_ONLY)
        with mock.patch("ui.views.tag_editor_view.ask_set_to_all_mode", answer):
            self.assertTrue(self.view.set_tags_to_all_images())
        self.assertEqual(answer.asked, ("a.png", 3, 1, 2))
        self.assertEqual(self.tags("b"), ["1girl", "solo", "smile"])
        self.assertEqual(self.tags("c"), ["1boy", "smile"])
        self.assertEqual(self.undo.depth, 1)

    def test_set_tags_to_all_images_replaces_and_one_undo_restores(self):
        self.select("c")
        with mock.patch("ui.views.tag_editor_view.ask_set_to_all_mode", _Answer(SET_REPLACE_ALL)):
            self.assertTrue(self.view.set_tags_to_all_images())
        self.assertEqual(self.tags("a"), ["1boy", "smile"])
        self.assertEqual(self.tags("b"), ["1boy", "smile"])
        self.undo_and_refresh()
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        with mock.patch("ui.views.tag_editor_view.ask_set_to_all_mode", _Answer(None)):
            self.assertFalse(self.view.set_tags_to_all_images())             # やめた
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.select("a", "b")
        self.assertFalse(self.view.btn_set_to_all.isEnabled())

    def test_sort_the_selected_images_like_tab_3(self):
        unsorted = ["smile", "long_hair", "1girl", "solo", "blue_eyes"]
        self.item("a").current_tags = list(unsorted)
        self.item("b").current_tags = list(unsorted)
        expected = TagSorter.sort_caption_tags(unsorted, **sort_options(self.view.config_mgr))
        self.assertNotEqual(expected, unsorted)          # 並びが変わる例であること
        self.select("a")
        self.assertTrue(self.view.btn_sort.isEnabled())
        self.assertTrue(self.view.sort_selected_images())
        self.assertEqual(self.tags("a"), expected)
        self.assertEqual(self.tags("b"), unsorted)       # 選んでいない画像は変えない（T5）
        self.assertFalse(self.view.sort_selected_images())   # 並んでいれば変わらない
        self.assertEqual(self.undo.depth, 1)
        self.undo_and_refresh()
        self.assertEqual(self.tags("a"), unsorted)

    def test_sort_uses_the_saved_fixed_count(self):
        self.view.config_mgr.fixed_tag_count = 5
        tags = ["smile", "long_hair", "1girl", "solo", "blue_eyes"]
        self.item("a").current_tags = list(tags)
        self.select("a")
        self.assertFalse(self.view.sort_selected_images())   # 5 個とも固定
        self.assertEqual(self.tags("a"), tags)

    def open_preview_of(self, name):
        model = self.view.image_model
        index = model.index(model.row_of(self.item(name)))
        self.view.list_images.setCurrentIndex(index)
        self.assertTrue(self.view.open_preview(index))
        self.addCleanup(self.view._preview_window.hide)
        return self.view._preview_window

    def test_preview_is_a_separate_window_that_leaves_the_editor_usable(self):
        window = self.open_preview_of("a")
        self.assertTrue(window.isVisible())
        self.assertTrue(window.isWindow())
        self.assertFalse(window.isModal())                          # 開いたまま、エディタを操作できる
        self.assertEqual(window.current_item(), self.item("a"))
        self.assertIn("a.png", window.lbl_title.text())
        self.assertIn("1 / 3", window.lbl_title.text())
        self.select("a")
        self.edit_and_check_preview(window)

    def edit_and_check_preview(self, window):
        self.view.edit_tag.setText("blush")
        self.assertTrue(self.view.add_from_input())                 # 開いたまま編集できる
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile", "blush"])
        self.assertIn("blush", window.lbl_tags.text())              # プレビューのタグも更新される
        self.assertEqual(self.undo.depth, 1)                        # 1 回の編集ごとに Undo できる
        self.undo_and_refresh()
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.assertNotIn("blush", window.lbl_tags.text())

    def test_preview_follows_the_current_row_within_the_filtered_images(self):
        window = self.open_preview_of("a")
        self.view.filter_by_tags(["smile"])                         # a, c だけを出す
        model = self.view.image_model
        self.view.list_images.setCurrentIndex(model.index(model.row_of(self.item("c"))))
        self.assertEqual(window.current_item(), self.item("c"))
        self.assertIn("2 / 2", window.lbl_title.text())

    def row_look(self, name):
        """左の一覧の name の行の（文字, 背景色の名前）。"""
        model = self.view.image_model
        index = model.index(model.row_of(self.item(name)))
        brush = index.data(Qt.BackgroundRole)
        return index.data(Qt.DisplayRole), brush.color().name() if brush is not None else None

    def test_image_rows_in_the_tag_tree_are_colored_apart_from_tag_rows(self):
        """中央の一覧: 画像の行だけ、背景を navy・文字を明るい色にする（タグの行は今のまま。#5）。"""
        self.select("a", "b", "c")
        model = self.view.tags_model
        tag_index = model.index(model.row_of_key("smile"), 0)
        image_index = model.index(0, 0, tag_index)
        self.assertEqual(image_index.data(Qt.BackgroundRole).color().name(), "#000080")
        self.assertEqual(image_index.data(Qt.ForegroundRole).color().name(), "#e4e4e7")
        self.assertEqual((IMAGE_ROW_BACKGROUND.name(), IMAGE_ROW_TEXT.name()), ("#000080", "#e4e4e7"))
        for column in range(model.columnCount()):
            self.assertIsNone(tag_index.siblingAtColumn(column).data(Qt.BackgroundRole))
        self.assertIsNone(tag_index.data(Qt.ForegroundRole))
        # 画像の行は、どの列でも同じ色にする（行全体の帯になる）
        self.assertEqual(model.index(0, model.COLUMN_COUNT, tag_index).data(Qt.BackgroundRole).color().name(), "#000080")

    def pressed(self):
        return [mode for mode, button in self.view.filter_mode_buttons.items() if button.isChecked()]

    def test_pressing_the_pressed_condition_again_releases_the_filter(self):
        self.select_listed("smile")
        self.view.filter_mode_buttons["all"].click()
        self.assertEqual((self.pressed(), self.shown()), (["all"], ["a", "c"]))
        self.view.filter_mode_buttons["not"].click()                  # 別の条件に切り替える
        self.assertEqual((self.pressed(), self.shown()), (["not"], ["b"]))
        self.view.filter_mode_buttons["not"].click()                  # もう一度押すと解除
        self.assertEqual((self.pressed(), self.shown()), ([], ["a", "b", "c"]))
        self.assertEqual(self.view.edit_image_filter.text(), "")
        self.assertFalse(self.view.is_filtered())
        self.assertEqual(self.view.lbl_filter_mode.text(), "")

    def test_clear_button_releases_all_condition_buttons(self):
        self.view.filter_by_tags(["smile"])                           # 入力欄からの絞り込みは AND
        self.assertEqual(self.pressed(), ["all"])
        self.view.filter_mode_buttons["any"].click()
        self.view.btn_clear_filter.click()
        self.assertEqual((self.pressed(), self.shown()), ([], ["a", "b", "c"]))
        self.view.filter_by_tags(["smile"])
        self.view.edit_image_filter.setText("")                       # 入力を消しても離れる
        self.view.apply_image_filter()
        self.assertEqual(self.pressed(), [])

    def test_counts_list_sorts_by_name_both_ways_and_by_category(self):
        combo, model = self.view.combo_count_order, self.view.counts_model
        combo.setCurrentIndex(COUNT_ORDERS.index("name"))
        ascending = self.counts_keys()
        self.assertEqual(ascending, sorted(ascending))
        combo.setCurrentIndex(COUNT_ORDERS.index("name_desc"))
        self.assertEqual(self.counts_keys(), list(reversed(ascending)))
        combo.setCurrentIndex(COUNT_ORDERS.index("category"))
        order = self.view._category_order()
        ranks = [order.index(self.view._category_of[key]) if self.view._category_of[key] in order else len(order) - 1
                 for key in self.counts_keys()]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(sorted(self.counts_keys()), ascending)
        self.assertIn("[", model.data(model.index(0)))                # カテゴリ名を添える
        combo.setCurrentIndex(0)
        self.assertNotIn("[", model.data(model.index(0)))

    def test_work_done_button_colors_the_selected_images_and_toggles(self):
        button = self.view.btn_work_done
        self.assertFalse(button.isEnabled())
        self.assertFalse(self.view.toggle_work_done())
        self.assertEqual(self.row_look("a"), ("a.png", None))
        self.select("a")
        button.click()
        self.assertEqual(self.row_look("a"), ("✔ a.png", WORK_DONE_COLOR.name()))
        self.assertEqual(self.row_look("b"), ("b.png", None))
        self.assertIn("解除", button.text())
        self.select("a", "b", "c")                         # 混ざっていれば、まずすべてにつける
        self.assertNotIn("解除", button.text())
        button.click()
        self.assertTrue(all(self.item(name).is_work_done for name in "abc"))
        self.assertIn("解除", button.text())
        button.click()                                     # すべてについていれば、解除する
        self.assertFalse(any(self.item(name).is_work_done for name in "abc"))
        self.assertEqual(self.row_look("a"), ("a.png", None))

    def test_work_done_is_not_a_tag_change(self):
        self.select("a")
        self.view.toggle_work_done()
        self.assertEqual(self.undo.depth, 0)
        self.assertEqual(self.log.count, 0)
        self.assertEqual(self.dataset.total_modified, 0)
        self.assertFalse(self.item("a").is_checked)        # 「確認済み」（削除の対象）には影響しない
        self.view.edit_tag.setText("blush")
        self.view.add_from_input()
        self.undo_and_refresh()
        self.assertTrue(self.item("a").is_work_done)       # Undo しても印は残る

    def tree_image_index(self, key, name):
        """中央の表の、タグ key の下の画像 name の行。"""
        model = self.view.tags_model
        parent = model.index(model.row_of_key(key), 0)
        for row in range(model.rowCount(parent)):
            index = model.index(row, 0, parent)
            if model.item_at(index) is self.item(name):
                return index
        self.fail(f"{key} の下に {name} がない")

    def test_choosing_an_image_row_in_the_tag_tree_switches_the_preview(self):
        self.select("a", "c")
        window = self.open_preview_of("a")
        self.select("a", "c")
        tree = self.view.tree_tags
        tree.setCurrentIndex(self.tree_image_index("smile", "c"))
        self.assertEqual(window.current_item(), self.item("c"))
        self.assertIn("3 / 3", window.lbl_title.text())
        tree.setCurrentIndex(self.view.tags_model.index(0, 0))          # タグの行を選んでも、画像は変えない
        self.assertEqual(window.current_item(), self.item("c"))

    def test_preview_keeps_its_image_after_an_edit(self):
        window = self.open_preview_of("a")
        self.select("a", "c")
        self.view.tree_tags.setCurrentIndex(self.tree_image_index("smile", "c"))
        self.view.edit_tag.setText("blush")
        self.assertTrue(self.view.add_from_input())
        self.assertEqual(window.current_item(), self.item("c"))          # 一覧の今の行（a）に戻らない
        self.assertIn("blush", window.lbl_tags.text())

    def test_preview_buttons_move_through_the_listed_images_without_changing_the_selection(self):
        window = self.open_preview_of("a")
        self.select("a")
        self.assertFalse(window.btn_prev.isEnabled())
        window.btn_next.click()
        self.assertEqual(window.current_item(), self.item("b"))
        window.btn_next.click()
        self.assertEqual(window.current_item(), self.item("c"))
        self.assertFalse(window.btn_next.isEnabled())
        window.btn_prev.click()
        self.assertEqual(window.current_item(), self.item("b"))
        self.assertEqual(self.view.selected_items(), [self.item("a")])
        model = self.view.image_model
        self.view.list_images.clicked.emit(model.index(model.row_of(self.item("a"))))   # 今の行を押し直すと戻る
        self.assertEqual(window.current_item(), self.item("a"))

    def test_preview_buttons_follow_the_filtered_list(self):
        window = self.open_preview_of("a")
        self.view.filter_by_tags(["smile"])                             # a, c
        window.btn_next.click()
        self.assertEqual(window.current_item(), self.item("c"))
        self.assertIn("2 / 2", window.lbl_title.text())

    def test_preview_scales_the_image_to_the_window_keeping_the_aspect_ratio(self):
        window = self.open_preview_of("a")
        window.resize(500, 500)
        canvas = window.canvas
        canvas.resize(400, 200)
        self.assertEqual(canvas._target_rect().size().width(), 200)      # 16 x 16 の画像は、縦に合わせて 200 四方
        self.assertEqual(canvas._target_rect().size().height(), 200)
        canvas.resize(100, 300)
        self.assertEqual(canvas._target_rect().size().width(), 100)
        canvas.grab()                                                    # 描いても落ちない

    def test_preview_reloads_the_image_only_when_the_image_changes(self):
        window = self.open_preview_of("a")
        first = window._loaded_path
        self.select("a")
        self.view.edit_tag.setText("blush")
        self.view.add_from_input()
        self.assertEqual(window._loaded_path, first)
        self.view.list_images.setCurrentIndex(self.view.image_model.index(
            self.view.image_model.row_of(self.item("b"))))
        self.assertNotEqual(window._loaded_path, first)

    def test_preview_is_empty_after_a_reload_and_reused_when_opened_again(self):
        window = self.open_preview_of("a")
        self.dataset.load(str(self.tmp / "dataset"))                     # 本当に読み直す（画像は新しいオブジェクト）
        self.view.apply_dataset_change(DatasetChange(Change.LOADED))
        self.assertIsNone(window.current_item())
        self.assertTrue(window.btn_next.isEnabled())                     # 空のときは「次の画像」で先頭へ
        self.assertFalse(window.btn_prev.isEnabled())
        self.assertIs(self.open_preview_of("b"), window)                 # 作り直さず、同じウィンドウを使う
        self.assertEqual(window.current_item(), self.item("b"))

    def test_preview_without_rows_does_not_open(self):
        self.view.filter_by_tags(["red_eyes"])
        self.assertFalse(self.view.open_preview())
        self.assertIsNone(self.view._preview_window)

    def test_escape_closes_the_preview(self):
        window = self.open_preview_of("a")
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(window.isVisible())

    def test_images_without_txt_are_not_edited(self):
        self.item("c").has_txt = False
        self.view.refresh_items()
        self.select("a", "c")
        self.assertEqual(self.view.selected_items(), [self.item("a")])
        self.view.edit_tag.setText("blush")
        self.view.add_from_input()
        self.assertEqual(self.tags("c"), ["1boy", "smile"])

    def test_nothing_selected_changes_nothing(self):
        self.view.edit_tag.setText("blush")
        self.assertFalse(self.view.btn_add.isEnabled())
        self.assertFalse(self.view.add_from_input())
        self.assertFalse(self.view.remove_selected_tags())
        self.assertEqual(self.undo.depth, 0)
        self.assertEqual(self.log.count, 0)

    def test_dataset_changes_from_elsewhere_are_shown(self):
        self.select("a")
        self.item("a").current_tags.append("blush")      # ほかのタブで変わった
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertIn("blush", [usage.key for usage in self.view.tags_model.usages()])
        self.view.apply_dataset_change(DatasetChange(Change.LOADED))   # 読み込み直しで選択を外す
        self.assertEqual(self.view.selected_items(), [])
        self.assertEqual(self.view.tags_model.rowCount(), 0)
        self.view.apply_dataset_change(DatasetChange(Change.TAGS, source=self.view))   # 自分の変更は何もしない



@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorUnsavedTagColorTest(_EditorTestBase):
    """中央の一覧: 足して、まだ保存していないタグの文字をライムにする（Dev #12）。"""

    LIME = "#a3e635"

    def tag_color(self, key, column=0):
        model = self.view.tags_model
        brush = model.index(model.row_of_key(key), column).data(Qt.ForegroundRole)
        return brush.color().name() if brush is not None else None

    def image_colors(self, key):
        """タグの行の下の画像の行: ファイル名の頭文字 → 文字の色。"""
        model = self.view.tags_model
        parent = model.index(model.row_of_key(key), 0)
        rows = (model.index(row, 0, parent) for row in range(model.rowCount(parent)))
        return {index.data()[0]: index.data(Qt.ForegroundRole).color().name() for index in rows}

    def lime_keys(self):
        return {usage.key for usage in self.view.tags_model.usages() if self.tag_color(usage.key) == self.LIME}

    def save(self):
        BackupManager().save_changes(self.dataset)
        self.view.apply_dataset_change(DatasetChange(Change.SAVED))

    def test_added_and_renamed_tags_are_lime_until_saved(self):
        self.select("a", "b")
        self.assertEqual(self.lime_keys(), set())
        self.view.edit_tag.setText("smile, blush")
        self.assertTrue(self.view.add_from_input())              # a には smile があるので、足されるのは b だけ
        # 1 枚でも足していればタグの行がライム。画像の行は、足した画像だけ
        self.assertEqual(self.lime_keys(), {"smile", "blush"})
        self.assertEqual(self.image_colors("smile"), {"a": "#e4e4e7", "b": self.LIME})
        model = self.view.tags_model
        self.assertIn("保存前に追加したタグ", model.index(model.row_of_key("blush"), 0).data(Qt.ToolTipRole))
        self.assertNotIn("保存前に追加したタグ", model.index(model.row_of_key("1girl"), 0).data(Qt.ToolTipRole))
        self.assertIsNone(self.tag_color("blush", model.COLUMN_CATEGORY))
        self.save()
        self.assertEqual(self.lime_keys(), set())
        self.assertEqual(self.image_colors("smile"), {"a": "#e4e4e7", "b": "#e4e4e7"})

    def test_spelling_and_order_changes_are_not_new_and_undo_clears_the_color(self):
        self.select("b")
        self.item("b").current_tags[:] = ["Long Hair", "1girl"]      # 表記と順番だけが違う
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertEqual(self.lime_keys(), set())
        with self.undo.record(self.dataset, [self.item("b")]):
            self.item("b").current_tags[0] = "short hair"             # 書き換えは、新しいタグ
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertEqual(self.lime_keys(), {"short hair"})
        self.undo.undo(self.dataset)
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertEqual(self.lime_keys(), set())

    def test_the_color_stays_on_an_image_that_could_not_be_saved(self):
        self.select("a", "b")
        for name in ("a", "b"):
            self.item(name).current_tags.append("blush")
        replace = os.replace

        def failing_replace(source, target):
            if str(target).endswith("b.txt"):
                raise OSError("locked")
            replace(source, target)

        with mock.patch("core.backup_manager.os.replace", failing_replace):
            self.save()
        self.assertEqual(self.image_colors("blush"), {"a": "#e4e4e7", "b": self.LIME})


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorHotkeyTest(_EditorTestBase):
    """タグ編集のホットキー（段階 5-7）。画面を出して（offscreen）、本当にキーを押す。"""

    counts_keys = TagEditorViewTest.counts_keys
    select_listed = TagEditorViewTest.select_listed
    shown = TagEditorViewTest.shown

    def setUp(self):
        super().setUp()
        # エディタの外の部品（フォーカスが外にあるときは、キーが効かないことを確かめる）
        self.window = QWidget()
        layout = QHBoxLayout(self.window)
        self.outside = QListView()
        layout.addWidget(self.view)
        layout.addWidget(self.outside)
        self.addCleanup(setattr, self, "window", None)
        self.addCleanup(setattr, self, "outside", None)
        self.window.show()
        self.window.activateWindow()
        APP.processEvents()

    def tearDown(self):
        self.window.hide()
        super().tearDown()

    def press(self, widget, key, modifiers=Qt.NoModifier):
        widget.setFocus()
        APP.processEvents()
        QTest.keyClick(widget, key, modifiers)
        APP.processEvents()

    def test_keys_do_not_take_the_application_keys(self):
        keys = set(self.view.shortcuts)
        self.assertFalse(keys & {"Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+Z", "Ctrl+S", "Ctrl+O"})   # T1・T2
        self.assertIn("Ctrl+Shift+F", keys)
        for key, shortcut in self.view.shortcuts.items():
            expected = Qt.WidgetShortcut if key == "Space" else Qt.WidgetWithChildrenShortcut
            self.assertEqual(shortcut.context(), expected, key)

    def test_add_and_remove_with_keys(self):
        self.select("b")
        self.select_listed("solo")
        self.press(self.view.list_counts, Qt.Key_W, Qt.ShiftModifier)                 # 選んだ画像に追加
        self.assertEqual(self.tags("b"), ["1girl", "long_hair", "solo"])
        self.press(self.view.list_counts, Qt.Key_R, Qt.ControlModifier)               # 全画像から削除
        self.assertEqual(self.tags("a"), ["1girl", "smile"])
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        self.view.filter_by_tags(["1girl"])
        self.select_listed("1boy")
        self.press(self.view.list_counts, Qt.Key_W, Qt.ControlModifier | Qt.ShiftModifier)   # 絞り込んだ画像に
        self.assertEqual(self.tags("a")[-1], "1boy")
        self.assertEqual(self.tags("c"), ["1boy", "smile"])
        self.assertEqual(self.undo.depth, 3)

    def test_tags_from_the_input_field_or_the_focused_middle_list(self):
        self.select("a", "c")
        self.view.edit_tag.setText("blush")
        self.press(self.view.edit_tag, Qt.Key_W, Qt.ControlModifier)                  # 入力欄のタグを全画像に
        self.assertEqual(self.tags("b")[-1], "blush")
        self.select_tag("smile", image_name="c")
        self.press(self.view.tree_tags, Qt.Key_R, Qt.ShiftModifier)                   # 中央: その画像だけから
        self.assertEqual(self.tags("c"), ["1boy", "blush"])
        self.assertIn("smile", self.tags("a"))

    def test_typing_in_input_fields_wins(self):
        self.select("b")
        self.select_listed("solo")
        self.press(self.view.edit_tag, Qt.Key_W, Qt.ShiftModifier)
        self.assertEqual(self.view.edit_tag.text().lower(), "w")                      # 文字が入る
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        QApplication.clipboard().setText("red_eyes")
        self.press(self.view.edit_tag, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
        self.press(self.view.edit_image_filter, Qt.Key_V, Qt.ControlModifier)        # 入力欄への貼り付け
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        self.assertEqual(self.view.edit_image_filter.text(), "red_eyes")
        self.press(self.view.list_images, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(self.tags("b"), ["1girl", "long_hair", "red_eyes"])

    def test_keys_do_nothing_when_the_focus_is_outside(self):
        self.select("b")
        self.select_listed("solo")
        self.press(self.outside, Qt.Key_W, Qt.ShiftModifier)
        self.press(self.outside, Qt.Key_R, Qt.ControlModifier)
        self.assertEqual(self.tags("b"), ["1girl", "long_hair"])
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.assertEqual(self.undo.depth, 0)

    def test_copy_paste_keys(self):
        self.select("a")
        self.press(self.view.list_images, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), "1girl, solo, smile")
        self.select("c")
        self.press(self.view.list_images, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(self.tags("c"), ["1girl", "solo", "smile"])

    def test_filter_find_and_focus_keys(self):
        self.select("a", "c")
        self.select_tag("smile")
        self.press(self.view.tree_tags, Qt.Key_F, Qt.ControlModifier | Qt.ShiftModifier)   # 画像を絞り込む
        self.assertEqual(self.shown(), ["a", "c"])
        self.press(self.view.list_images, Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)  # 解除
        self.assertEqual(self.shown(), ["a", "b", "c"])
        self.select("a")
        self.view.edit_count_filter.setText("girl")                                   # smile が隠れている
        self.select_tag("smile")
        self.press(self.view.tree_tags, Qt.Key_F, Qt.ControlModifier)                 # 全タグの一覧で探す
        self.assertEqual(self.view.edit_count_filter.text(), "")
        current = self.view.list_counts.currentIndex()
        self.assertEqual(self.view.counts_model.entry_at(current.row())[0], "smile")
        self.assertEqual(self.view._listed_spellings(), ["smile"])                    # 選ばれている
        self.assertTrue(self.view.list_counts.hasFocus())
        self.press(self.view.list_counts, Qt.Key_F, Qt.ShiftModifier)                 # 一覧の絞り込みへ
        self.assertTrue(self.view.edit_count_filter.hasFocus())
        self.view.edit_count_filter.setText("solo")
        self.press(self.view.list_counts, Qt.Key_G, Qt.ShiftModifier)                 # 一覧の絞り込みを解除
        self.assertEqual(self.view.edit_count_filter.text(), "")
        self.press(self.view.list_counts, Qt.Key_1, Qt.ControlModifier)
        self.assertTrue(self.view.list_images.hasFocus())
        self.press(self.view.list_images, Qt.Key_2, Qt.ControlModifier)
        self.assertTrue(self.view.tree_tags.hasFocus())
        self.press(self.view.tree_tags, Qt.Key_E, Qt.ControlModifier)
        self.assertTrue(self.view.edit_tag.hasFocus())

    def test_move_and_remove_keys(self):
        self.select("a")
        self.select_tag("smile")
        self.press(self.view.tree_tags, Qt.Key_PageUp, Qt.ControlModifier)
        self.assertEqual(self.tags("a"), ["1girl", "smile", "solo"])
        self.press(self.view.tree_tags, Qt.Key_PageDown, Qt.ControlModifier)
        self.assertEqual(self.tags("a"), ["1girl", "solo", "smile"])
        self.press(self.view.tree_tags, Qt.Key_D, Qt.ControlModifier)
        self.assertEqual(self.tags("a"), ["1girl", "solo"])

    def test_space_opens_the_preview_only_in_the_image_list(self):
        model = self.view.image_model
        self.view.list_images.setCurrentIndex(model.index(model.row_of(self.item("b"))))
        self.press(self.view.list_counts, Qt.Key_Space)
        self.assertIsNone(self.view._preview_window)                # 右の一覧の Space では開かない
        self.press(self.view.list_images, Qt.Key_Space)
        self.addCleanup(self.view._preview_window.hide)
        self.assertEqual(self.view._preview_window.current_item(), self.item("b"))

    def test_replace_key_opens_the_dialog(self):
        self.select("a")
        self.select_tag("smile")
        with mock.patch.object(ReplaceTagDialog, "exec", _accept_with_new_tag):
            self.press(self.view.tree_tags, Qt.Key_G, Qt.ControlModifier)
        self.assertEqual(self.tags("c"), ["1boy", "grin"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorRowOrderTest(_EditorTestBase):
    """複数の画像を選んでいる間は、編集しても中央の一覧の行の場所を変えない。"""

    def shown(self):
        return [usage.key for usage in self.view.tags_model.usages()]

    def add(self, tags, position="end"):
        self.view.combo_position.setCurrentIndex(POSITION_CHOICES.index(position))
        self.view.edit_tag.setText(tags)
        self.assertTrue(self.view.add_from_input())

    def test_new_tags_go_to_the_chosen_place_without_moving_other_rows(self):
        self.select("a", "b")
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair"])
        self.add("blush")
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair", "blush"])
        self.add("masterpiece", "start")
        self.assertEqual(self.shown(), ["masterpiece", "1girl", "solo", "smile", "long hair", "blush"])

    def test_adding_a_tag_that_another_image_has_keeps_its_row(self):
        self.select("b", "c")
        self.assertEqual(self.shown(), ["1girl", "long hair", "1boy", "smile"])
        self.add("smile")
        self.assertEqual(self.shown(), ["1girl", "long hair", "1boy", "smile"])
        self.select("a")                       # 選び直すと、キャプションの順
        self.select("b", "c")
        self.assertEqual(self.shown(), ["1girl", "long hair", "smile", "1boy"])

    def test_rename_keeps_the_row_and_undo_redo_restore_the_order(self):
        self.select("a", "b")
        self.add("blush")
        self.select_tag("blush")
        self.view.edit_tag.setText("grin")
        self.assertTrue(self.view.rename_selected_tag())
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair", "grin"])
        self.undo_and_refresh()
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair", "blush"])
        self.undo_and_refresh()
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair"])
        self.assertTrue(self.undo.redo(self.dataset))
        self.view.apply_dataset_change(DatasetChange(Change.TAGS))
        self.assertEqual(self.shown(), ["1girl", "solo", "smile", "long hair", "blush"])

    def test_sort_reorders_the_rows_and_undo_brings_the_previous_rows_back(self):
        self.select("a", "b")
        self.add("masterpiece")
        before = self.shown()
        self.view.sort_selected_images()
        natural = [usage.key for usage in summarize_selection(self.view.selected_items())]
        self.assertEqual(self.shown(), natural)
        self.assertNotEqual(natural, before)
        self.undo_and_refresh()
        self.assertEqual(self.shown(), before)

    def test_closed_rows_stay_closed_while_the_same_images_are_selected(self):
        self.select("a", "b")
        model, tree = self.view.tags_model, self.view.tree_tags
        tree.collapse(model.index(model.row_of_key("smile"), 0))
        self.add("blush")
        self.assertFalse(tree.isExpanded(model.index(model.row_of_key("smile"), 0)))
        self.assertTrue(tree.isExpanded(model.index(model.row_of_key("blush"), 0)))
        self.select("a")
        self.assertTrue(tree.isExpanded(model.index(model.row_of_key("smile"), 0)))

    def test_the_top_visible_row_stays_after_adding_a_tag(self):
        self.view.tree_tags.setFixedHeight(100)                    # 全部の行が入らない高さにする
        self.view.show()
        self.addCleanup(self.view.hide)
        self.select("a", "b", "c")
        model, tree = self.view.tags_model, self.view.tree_tags
        tree.scrollTo(model.index(model.row_of_key("smile"), 0), QAbstractItemView.PositionAtTop)
        APP.processEvents()
        top = model.usage_at(tree.indexAt(QPoint(1, 1))).key
        self.assertNotEqual(tree.verticalScrollBar().value(), 0)
        self.add("blush")
        APP.processEvents()
        self.assertEqual(model.usage_at(tree.indexAt(QPoint(1, 1))).key, top)

    def test_every_column_can_be_resized_and_widths_and_sideways_position_stay(self):
        self.view.tree_tags.setFixedWidth(300)                     # 列の合計より狭くする
        self.view.show()
        self.addCleanup(self.view.hide)
        self.select("a", "b")
        tree, model = self.view.tree_tags, self.view.tags_model
        header = tree.header()
        for column in range(model.columnCount()):
            self.assertEqual(header.sectionResizeMode(column), QHeaderView.Interactive)
        header.resizeSection(model.COLUMN_TAG, 400)
        header.resizeSection(model.COLUMN_CATEGORY, 50)
        header.resizeSection(model.COLUMN_TRANSLATION, 350)
        self.assertEqual([header.sectionSize(column) for column in range(4)], [400, 350, 80, 50])   # 互いに変わらない
        APP.processEvents()
        tree.horizontalScrollBar().setValue(120)
        self.assertEqual(tree.horizontalScrollBar().value(), 120)
        self.add("blush")
        APP.processEvents()
        self.assertEqual([header.sectionSize(column) for column in range(4)], [400, 350, 80, 50])
        self.assertEqual(tree.horizontalScrollBar().value(), 120)

    def test_category_filter_shows_only_that_category(self):
        self.select("a")
        category = next(usage.category for usage in self.view.tags_model.usages() if usage.key == "smile")
        expected = [usage.key for usage in self.view.tags_model.usages() if usage.category == category]
        self.assertLess(len(expected), 3)
        self.view.combo_category.setCurrentIndex(self.view.combo_category.findData(category))
        self.assertEqual(self.shown(), expected)
        self.assertEqual(self.view.lbl_category_count.text(), f"{len(expected)} / 3 件")
        self.select_tag("smile")
        self.assertFalse(self.view.btn_up.isEnabled())              # 絞り込み中は移動しない
        self.assertFalse(self.view.move_selected_tag_up())
        self.select("b")                                            # 選び直しても、絞り込みは続く
        self.assertEqual(self.view.combo_category.currentData(), category)
        self.assertNotIn("long hair", self.shown())
        self.view.apply_dataset_change(DatasetChange(Change.DICTIONARY))
        self.assertEqual(self.view.combo_category.currentData(), category)
        self.view.combo_category.setCurrentIndex(0)
        self.assertEqual(self.shown(), ["1girl", "long hair"])
        self.assertEqual(self.view.lbl_category_count.text(), "")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorSelectionAfterRemoveTest(_EditorTestBase):
    """中央の一覧で削除したあとは、次の行を選ぶ。"""

    def selected(self):
        """中央の一覧で選んでいる行の (タグのキー, 画像の名前または None)。"""
        model = self.view.tags_model
        rows = self.view.tree_tags.selectionModel().selectedRows()
        result = []
        for index in rows:
            item = model.item_at(index)
            result.append((model.usage_at(index).key, item.image_path.stem if item else None))
        return result

    def keys(self):
        return [usage.key for usage in self.view.tags_model.usages()]

    def test_removing_a_tag_selects_the_next_tag_and_the_previous_one_at_the_end(self):
        self.select("a", "b", "c")
        before = self.keys()
        self.select_tag(before[0])
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [(before[1], None)])
        self.assertTrue(self.view.btn_remove.isEnabled())
        self.assertEqual(self.view.tree_tags.currentIndex().row(), 0)
        last = self.keys()[-1]
        self.select_tag(last)
        previous = self.keys()[-2]
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [(previous, None)])

    def test_removing_repeatedly_goes_down_the_list_until_it_is_empty(self):
        self.select("a")
        before = self.keys()
        self.select_tag(before[0])
        for expected in before[1:]:
            self.assertTrue(self.view.remove_selected_tags())
            self.assertEqual(self.selected(), [(expected, None)])
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [])

    def test_removing_a_tag_from_one_image_selects_the_next_image_then_the_next_tag(self):
        self.select("a", "b", "c")
        self.assertEqual(self.keys(), ["1girl", "solo", "smile", "long hair", "1boy"])
        self.select_tag("1girl", "a")
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [("1girl", "b")])      # 同じタグの次の画像
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [("solo", None)])      # タグがなくなったら、次のタグ
        self.select_tag("smile", "c")
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [("long hair", None)])  # 最後の画像の行なら、次のタグ

    def test_removing_the_last_image_row_of_the_last_tag_selects_the_previous_image(self):
        self.select("a", "b", "c")
        self.assertTrue(self.view.add_tags_to("selected", ["tail"]))
        self.select_tag("tail", "c")
        self.assertTrue(self.view.remove_selected_tags())
        self.assertEqual(self.selected(), [("tail", "b")])

    def test_removing_from_the_right_list_moves_only_when_the_selected_tag_disappears(self):
        self.select("a", "b", "c")
        before = self.keys()
        self.select_tag(before[0])
        spelling = self.view.tags_model.usages()[1].variants[0]
        self.assertTrue(self.view.remove_tags_from("selected", [spelling]))
        self.assertEqual(self.selected(), [(before[0], None)])
        self.assertTrue(self.view.remove_tags_from("selected", [before[0]]))
        self.assertEqual(self.selected(), [(before[2], None)])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagEditorTranslationTest(_EditorTestBase):
    """中央の一覧の「訳」の列。"""

    def setUp(self):
        super().setUp()
        config = self.view.config_mgr
        self.translator = TagTranslator(config, TranslationStore(self.tmp / "translations.json"))
        self.translator.set_csv_entries([TagSuggestion("smile", "笑顔"), TagSuggestion("long_hair", "長い髪")])
        translation_ui.set_translator(self.translator)
        self.addCleanup(translation_ui.set_translator, None)

    def translation_of(self, key):
        model = self.view.tags_model
        return model.data(model.index(model.row_of_key(key), model.COLUMN_TRANSLATION))

    def test_translations_are_shown_next_to_the_tags(self):
        self.select("a", "b")
        self.assertEqual(self.translation_of("smile"), "笑顔")
        self.assertEqual(self.translation_of("long hair"), "長い髪")     # 表記が違っても引ける
        self.assertEqual(self.translation_of("solo"), "")

    def test_translations_added_later_appear_on_dictionary_change_and_when_shown(self):
        self.select("a")
        self.select_tag("solo")
        self.translator.store.cache["solo"] = "ひとり"
        self.view.apply_dataset_change(DatasetChange(Change.DICTIONARY))
        self.assertEqual(self.translation_of("solo"), "ひとり")
        self.translator.store.cache["1girl"] = "女の子1人"
        self.view.show()
        self.addCleanup(self.view.hide)
        self.assertEqual(self.translation_of("1girl"), "女の子1人")
        selected = self.view.tree_tags.selectionModel().selectedRows()
        self.assertEqual([self.view.tags_model.usage_at(index).key for index in selected], ["solo"])

    # ---------------------------------------------------------------- 「未翻訳を自動翻訳」のボタン（#6）
    def enable_auto_translation(self, enabled=True):
        settings = self.translator.settings
        settings.enabled = enabled
        settings.to_config(self.view.config_mgr.config)
        self.view.update_translation_controls()

    def test_translate_button_follows_the_auto_translation_setting(self):
        button = self.view.btn_auto_translate
        self.assertFalse(button.isEnabled())
        self.assertIn("タブ7", button.toolTip())                       # 使えるようにする方法を案内する
        self.enable_auto_translation(True)
        self.assertTrue(button.isEnabled())
        self.enable_auto_translation(False)
        self.assertFalse(button.isEnabled())

    def test_translate_button_sends_the_tags_listed_in_the_center_and_redraws_the_translations(self):
        def translate(_parent, tags):
            self.translator.store.cache["solo"] = "ひとり"
            return True
        recorder = CallRecorder(side_effect=translate)
        self.enable_auto_translation(True)
        self.select("a", "b")
        self.assertEqual(self.translation_of("solo"), "")
        with mock.patch("ui.views.tag_editor_view.translate_missing", recorder):
            self.view.btn_auto_translate.click()
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(recorder.calls[0][0][1], [usage.key for usage in self.view.tags_model.usages()])
        self.assertEqual(self.translation_of("solo"), "ひとり")       # 訳が増えたら、訳の列を描き直す

    def test_translate_button_sends_only_the_chosen_category(self):
        self.select("a", "b", "c")
        category = next(usage.category for usage in self.view.tags_model.usages() if usage.key == "smile")
        self.view.combo_category.setCurrentIndex(self.view.combo_category.findData(category))
        shown = [usage.key for usage in self.view.tags_model.usages()]
        self.assertLess(len(shown), 4)
        recorder = CallRecorder(return_value=False)
        self.enable_auto_translation(True)
        with mock.patch("ui.views.tag_editor_view.translate_missing", recorder):
            self.view.btn_auto_translate.click()
        self.assertEqual(recorder.calls[0][0][1], shown)

    def test_translate_button_keeps_the_selection_and_the_open_rows(self):
        self.enable_auto_translation(True)
        self.select("a", "b")
        self.select_tag("smile")
        recorder = CallRecorder(return_value=True)
        with mock.patch("ui.views.tag_editor_view.translate_missing", recorder):
            self.view.btn_auto_translate.click()
        selected = self.view.tree_tags.selectionModel().selectedRows()
        self.assertEqual([self.view.tags_model.usage_at(index).key for index in selected], ["smile"])
        self.assertTrue(self.view.tree_tags.isExpanded(self.view.tags_model.index(0, 0)))


class TagEditorPanelWidthTest(_EditorTestBase):
    """3 つの枠の境界は、中身の幅に縛られずに動かせる。"""

    def test_boundaries_move_below_the_width_of_the_contents(self):
        from PySide6.QtWidgets import QSplitter
        self.view.resize(1500, 800)
        self.view.show()
        APP.processEvents()
        splitter = self.view.findChild(QSplitter)
        total = sum(splitter.sizes())
        for wanted in ((200, total - 400, 200), (total - 400, 200, 200), (200, 200, total - 400)):
            splitter.setSizes(list(wanted))
            APP.processEvents()
            self.assertEqual(splitter.sizes(), list(wanted))
        # 中身は詰めずに、左上を基点にしたまま隠れた分をスクロールする
        middle = splitter.widget(1)
        self.assertGreater(middle.widget().width(), middle.viewport().width())
        self.assertEqual((middle.widget().x(), middle.widget().y()), (0, 0))

    def test_widening_the_window_grows_only_the_middle_panel(self):
        from PySide6.QtWidgets import QSplitter
        self.view.resize(1400, 800)
        self.view.show()
        APP.processEvents()
        splitter = self.view.findChild(QSplitter)
        left, middle, right = splitter.sizes()
        self.view.resize(1700, 800)
        APP.processEvents()
        self.assertEqual(splitter.sizes(), [left, middle + 300, right])


class TagCopyPanelWidthTest(_EditorTestBase):
    """タグコピペの 2 つの枠の境界も、自由に動かせる。"""

    def test_boundary_moves_and_only_the_targets_grow_with_the_window(self):
        from ui.views.tag_set_equalizer_view import TagSetEqualizerView
        self.copy = TagSetEqualizerView(self.dataset, self.undo, ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "copy", None)
        self.copy.resize(1300, 800)
        self.copy.show()
        APP.processEvents()
        splitter = self.copy.splitter
        total = sum(splitter.sizes())
        for wanted in ((200, total - 200), (total - 200, 200)):
            splitter.setSizes(list(wanted))
            APP.processEvents()
            self.assertEqual(splitter.sizes(), list(wanted))
        splitter.setSizes([400, total - 400])
        self.copy.resize(1600, 800)
        APP.processEvents()
        self.assertEqual(splitter.sizes(), [400, total - 400 + 300])


class ImagePreviewTagsAreaTest(_EditorTestBase):
    """画像プレビューのタグの欄は、タグの数で高さが変わらない（画像の位置が動かない）。"""

    def test_many_tags_scroll_instead_of_moving_the_image(self):
        from ui.views.image_preview_window import ImagePreviewWindow
        self.preview = ImagePreviewWindow()
        self.addCleanup(setattr, self, "preview", None)
        self.preview.resize(500, 700)
        self.preview.show()
        item = self.item("a")
        self.preview.set_item(item, 1, 1)
        APP.processEvents()
        canvas, sizes = self.preview.canvas.geometry(), self.preview.splitter.sizes()

        item.current_tags = [f"very long tag number {index}" for index in range(300)]
        self.preview.set_item(item, 1, 1)
        APP.processEvents()
        self.assertEqual(self.preview.canvas.geometry(), canvas)
        self.assertEqual(self.preview.splitter.sizes(), sizes)
        self.assertEqual(self.preview.size().width(), 500)
        self.assertGreater(self.preview.tags_area.verticalScrollBar().maximum(), 0)

        # 欄の高さは境界で変えられ、ウィンドウを大きくしても画像だけが伸びる
        self.preview.splitter.setSizes([sum(sizes) - 250, 250])
        APP.processEvents()
        self.assertEqual(self.preview.splitter.sizes()[1], 250)
        self.preview.resize(500, 900)
        APP.processEvents()
        self.assertEqual(self.preview.splitter.sizes()[1], 250)


if __name__ == "__main__":
    unittest.main()
