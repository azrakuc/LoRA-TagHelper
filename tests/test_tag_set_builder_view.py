"""タブ6「🧩 タグセット作成」（TagSetBuilderView）のテスト。画面は出さない。"""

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
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.config_manager import ConfigManager
    from core.dataset import DatasetModel
    from core.emotion_dictionary import EmotionRule
    from core.i18n import current_language, set_language
    from core.tag_set import TagSetEntry, load_tag_sets, save_tag_sets, tag_sets_path
    from core.tag_set_extract import load_excluded_tags, save_excluded_tags
    from PySide6.QtWidgets import QDialog, QMessageBox
    from ui.dataset_events import Change
    from core.ai_assist.llm.base import LLMError, LLMResult
    from core.ai_assist.models import Usage
    from ui.dialogs import SORT_CHOICE_AI, SORT_CHOICE_CANCEL as SORT_CHOICE_CANCEL_SORT
    from ui.dialogs import SAVE_CHOICE_CANCEL, SAVE_CHOICE_DISCARD, SAVE_CHOICE_SAVE
    from ui.thumbnails import get_thumbnail_loader
    from ui.views import tag_set_builder_view, tag_set_emotion_sort
    from ui.views.tag_set_extract_dialog import TagSetExtractDialog
    from ui.views.tag_set_builder_view import PublishDialog, TagSetBuilderView


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagSetBuilderViewTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.make_dataset_folder({"a.png": "1girl, red", "b.png": "1boy"})
        self.dataset = DatasetModel()
        self.dataset.load(str(self.folder))
        self.config = ConfigManager(self.tmp / "config.json")
        self.view = TagSetBuilderView(self.dataset, config_mgr=self.config)
        self.addCleanup(setattr, self, "view", None)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def add(self, name, tags):
        self.view.editor.add_parent_row()
        row = self.view.rows[-1]
        row.edit_name.setText(name)
        row.edit_tags.setPlainText(tags)
        return row

    def select(self, row):
        self.view.list_images.setCurrentIndex(self.view.image_model.index(row))

    def ask(self, choice):
        recorder = CallRecorder(choice)
        patcher = mock.patch.object(tag_set_builder_view, "ask_save_tag_sets", recorder)
        patcher.start()
        self.addCleanup(patcher.stop)
        return recorder

    def test_selecting_an_image_shows_its_caption_read_only(self):
        self.assertTrue(self.view.view_caption.isReadOnly())
        self.select(1)
        self.assertEqual(self.view.view_caption.toPlainText(), "1boy")
        self.dataset.items[1].current_tags = ["1boy", "blue"]
        self.view.refresh()
        self.assertEqual(self.view.view_caption.toPlainText(), "1boy, blue")

    def test_filter_by_file_name(self):
        self.view.edit_filter.setText("B")
        self.view._apply_filter()
        self.assertEqual([item.filename for item in self.view.image_model.items()], ["b.png"])

    def test_save_normalizes_and_writes(self):
        self.assertFalse(self.view.btn_save.isEnabled())
        self.add("トリガー", "x, x ,y,")
        self.assertTrue(self.view.is_modified())
        self.assertTrue(self.view.btn_save.isEnabled())
        self.assertTrue(self.view.save())
        self.assertEqual(load_tag_sets(self.folder), [TagSetEntry("トリガー", "x, y")])
        self.assertEqual(self.view.rows[0].edit_tags.toPlainText(), "x, y")
        self.assertFalse(self.view.is_modified())
        self.assertEqual(self.dataset.items[0].current_tags, ["1girl", "red"])   # キャプションは変えない

    def test_move_remove_and_publish_text(self):
        self.add("A", "a")
        second = self.add("B", "b")
        self.view.editor.move_row(second, -1)
        self.assertEqual([entry.name for entry in self.view.entries()], ["B", "A"])
        self.view.rows[1].combo_kind.setCurrentIndex(1)
        self.assertEqual(self.view.publish_text(), "B\nb,\n- A\na,")
        self.view.editor.remove_row(second)
        self.assertEqual([entry.name for entry in self.view.entries()], ["A"])

    def _show_rows(self, entries):
        self.view._set_rows(entries)
        self.view.resize(1200, 900)
        self.view.show()
        QTest.qWait(50)

    def test_each_row_has_its_own_background(self):
        self._show_rows([
            TagSetEntry("A"), TagSetEntry("a1", "x", True), TagSetEntry("a2", "y", True), TagSetEntry("B", "z")])
        container = self.view.editor.widget()
        a, a1, a2, b = container.background_rects()
        for rect, row in zip((a, a1, a2, b), self.view.rows):
            self.assertTrue(rect.contains(row.edit_tags.geometry().translated(row.pos())))
        inside = a1.top() - a.bottom()
        self.assertGreater(inside, 1)                       # 親子の間も、背景はつながらない
        self.assertGreater(a2.top() - a1.bottom(), 1)
        self.assertGreater(b.top() - a2.bottom(), inside)   # まとまりの間は、より広く空く
        self.assertGreater(a1.left(), a.left())             # 子の背景は右へ寄る
        self.view.rows[3].combo_kind.setCurrentIndex(1)     # 子にすると、間が詰まって右へ寄る
        QTest.qWait(50)
        a2, b = container.background_rects()[2:]
        self.assertEqual(b.top() - a2.bottom(), inside)
        self.assertEqual(b.left(), a2.left())
        self.view.close()

    def test_removing_a_row_does_not_scroll(self):
        self._show_rows([TagSetEntry(f"set {i}", "x") for i in range(16)])
        self.view.activateWindow()
        editor = self.view.editor
        bar = editor.verticalScrollBar()
        row = editor.rows[6]
        bar.setValue(row.y() + row.height() - editor.viewport().height())   # 消す行を、表示の下端にする
        row.btn_remove.setFocus()
        self.assertIs(QApplication.focusWidget(), row.btn_remove)
        before = bar.value()
        self.assertGreater(before, 0)
        row.btn_remove.click()
        QTest.qWait(50)
        self.assertEqual(len(editor.rows), 15)
        self.assertEqual(bar.value(), before)
        self.view.close()

    def test_publish_dialog_copies_all(self):
        dialog = PublishDialog("A\na,")
        dialog.copy_all()
        self.assertEqual(QApplication.clipboard().text(), "A\na,")
        dialog = None

    def test_reload_of_the_same_folder_keeps_unsaved_rows(self):
        self.add("A", "a")
        asked = self.ask(SAVE_CHOICE_CANCEL)
        self.assertTrue(self.view.confirm_leave(str(self.folder)))
        self.dataset.load(str(self.folder))
        self.view.reload()
        self.view.refresh()
        self.assertEqual([entry.name for entry in self.view.entries()], ["A"])
        self.assertFalse(asked.called)

    def test_switching_folder_asks_and_saves(self):
        self.add("A", "a")
        self.ask(SAVE_CHOICE_SAVE)
        other = self.make_dataset_folder({"c.png": "z"}, name="other")
        save_tag_sets(other, [TagSetEntry("O", "o")])
        self.assertTrue(self.view.confirm_leave(str(other)))
        self.dataset.load(str(other))
        self.view.reload()
        self.view.refresh()
        self.assertEqual(load_tag_sets(self.folder), [TagSetEntry("A", "a")])
        self.assertEqual([entry.name for entry in self.view.entries()], ["O"])

    def test_cancel_keeps_rows_and_discard_reverts(self):
        self.add("A", "a")
        self.ask(SAVE_CHOICE_CANCEL)
        self.assertFalse(self.view.confirm_leave())
        self.assertEqual(len(self.view.rows), 1)
        self.ask(SAVE_CHOICE_DISCARD)
        self.assertTrue(self.view.confirm_leave())
        self.assertEqual(self.view.rows, [])
        self.assertFalse(tag_sets_path(self.folder).exists())

    def run_extract(self, result, exclude=()):
        """抽出の画面を出さずに、exclude を × で外して result で閉じたことにする。"""
        def exec_dialog(dialog):
            for tag in exclude:
                dialog.exclude(tag)
            return result

        with mock.patch.object(TagSetExtractDialog, "exec", exec_dialog):
            self.view.extract_prompts()

    def test_extract_needs_a_selection(self):
        self.assertFalse(self.view.btn_extract.isEnabled())
        self.view.list_images.selectAll()
        self.assertTrue(self.view.btn_extract.isEnabled())

    def test_extract_adds_rows_under_one_heading_and_remembers_excluded(self):
        save_excluded_tags(self.folder, {"not here"})
        self.view.list_images.selectAll()
        self.run_extract(QDialog.Accepted, exclude=["1girl"])
        self.assertEqual(self.view.entries(), [
            TagSetEntry("表情 (expression)"), TagSetEntry("a", "red", True), TagSetEntry("b", "1boy", True)])
        self.assertEqual(load_excluded_tags(self.folder), {"1girl", "not here"})
        self.assertTrue(self.view.is_modified())
        self.add("私服", "casual")
        self.run_extract(QDialog.Accepted)     # 同じ画像: 覚えた除外が効くので、行は増えない
        self.assertEqual([entry.name for entry in self.view.entries()], ["表情 (expression)", "a", "b", "私服"])

    def test_new_rows_go_to_the_end_of_the_heading(self):
        self.select(0)
        self.run_extract(QDialog.Accepted)
        self.add("私服", "casual")
        self.select(1)
        self.run_extract(QDialog.Accepted)
        self.assertEqual([entry.name for entry in self.view.entries()], ["表情 (expression)", "a", "b", "私服"])

    def test_extract_finds_the_heading_made_in_another_language(self):
        self.addCleanup(set_language, current_language())
        for language, heading in (("en", "表情 (expression)"), ("ja", "Expression"), ("ja", "感情")):
            with self.subTest(language=language, heading=heading):
                set_language(language)
                self.view._set_rows([TagSetEntry(heading), TagSetEntry("私服", "casual")])
                self.select(0)
                self.run_extract(QDialog.Accepted)
                self.assertEqual([entry.name for entry in self.view.entries()], [heading, "a", "私服"])

    def test_extract_prefers_the_heading_of_the_current_language(self):
        self.view._set_rows([TagSetEntry("表情 (泣き)"), TagSetEntry("表情 (expression)")])
        self.select(0)
        self.run_extract(QDialog.Accepted)
        self.assertEqual([entry.name for entry in self.view.entries()], ["表情 (泣き)", "表情 (expression)", "a"])

    def test_closed_publish_dialog_is_deleted(self):
        self.add("A", "a")
        with mock.patch.object(PublishDialog, "exec", return_value=0):
            self.view.show_publish_dialog()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.view.findChildren(PublishDialog), [])

    def test_cancelled_extract_changes_nothing(self):
        self.view.list_images.selectAll()
        self.run_extract(QDialog.Rejected, exclude=["1girl"])
        self.assertEqual(self.view.entries(), [])
        self.assertEqual(load_excluded_tags(self.folder), set())

    def test_dialog_chips_exclude_and_restore(self):
        dialog = TagSetExtractDialog([("a", ["x", "y"]), ("b", ["x"])], set())
        self.assertEqual([button.tag for button in dialog.chips_active.buttons], ["x", "y"])
        dialog.chips_active.buttons[0].click()
        self.assertEqual([button.tag for button in dialog.chips_excluded.buttons], ["x"])
        self.assertEqual(dialog.table.rowCount(), 1)
        dialog.chips_excluded.buttons[0].click()
        self.assertEqual(dialog.excluded_tags(), set())
        self.assertEqual(dialog.table.rowCount(), 2)
        dialog = None

    def test_clicking_a_chip_keeps_the_scroll_position(self):
        tags = [f"tag {i:03}" for i in range(150)]
        dialog = TagSetExtractDialog([("a", tags), ("b", tags[1:])], set())
        dialog.show()
        dialog.activateWindow()
        QTest.qWait(50)
        bar = dialog.chips_active.verticalScrollBar()
        self.assertGreater(bar.maximum(), 100)
        for _ in range(3):
            bar.setValue(60)
            chip = next(b for b in dialog.chips_active.buttons if not b.visibleRegion().isEmpty())
            QTest.mouseClick(chip, Qt.LeftButton)
            QTest.qWait(50)
            self.assertEqual(bar.value(), 60)
        dialog.close()
        dialog = None

    def test_register_a_set_name_and_recall_it(self):
        row = self.add("制服 (uniform)", "x")
        row.action_register.trigger()
        row.action_register.trigger()
        saved = ConfigManager(self.tmp / "config.json").tag_set_names
        self.assertEqual(saved, ["トリガー (Trigger)", "私服 (casual)", "制服 (uniform)"])
        self.view.editor.add_parent_row()
        combo = self.view.rows[-1].combo_name
        self.assertEqual(combo.currentText(), "")
        combo.setCurrentIndex(combo.findText("制服 (uniform)"))
        self.assertEqual(self.view.entries()[-1].name, "制服 (uniform)")

    def test_rename_and_delete_a_registered_name(self):
        row = self.add("私服 (casual)", "x")
        row.update_name_menu()
        self.assertFalse(row.action_register.isEnabled())
        self.assertTrue(row.action_rename.isEnabled() and row.action_unregister.isEnabled())
        with mock.patch.object(tag_set_builder_view, "ask_set_name", CallRecorder("普段着")):
            row.action_rename.trigger()
        self.assertEqual(row.entry().name, "普段着")
        saved = ConfigManager(self.tmp / "config.json").tag_set_names
        self.assertEqual(saved, ["トリガー (Trigger)", "普段着"])
        row.action_unregister.trigger()
        self.assertEqual(ConfigManager(self.tmp / "config.json").tag_set_names, ["トリガー (Trigger)"])
        self.assertEqual(row.entry().name, "普段着")        # 行の名前は残る
        row.update_name_menu()
        self.assertTrue(row.action_register.isEnabled())
        self.assertFalse(row.action_rename.isEnabled() or row.action_unregister.isEnabled())

    def test_cancelled_rename_changes_nothing(self):
        row = self.add("私服 (casual)", "x")
        with mock.patch.object(tag_set_builder_view, "ask_set_name", CallRecorder(None)):
            row.action_rename.trigger()
        self.assertEqual(row.entry().name, "私服 (casual)")
        self.assertEqual(self.config.tag_set_names, ["トリガー (Trigger)", "私服 (casual)"])

    def test_the_name_of_a_row_can_be_retyped(self):
        row = self.add("私服 (casual)", "x")
        row.edit_name.selectAll()
        QTest.keyClicks(row.edit_name, "new name")
        self.assertEqual(row.entry().name, "new name")

    def test_extract_names_rows_with_the_emotion_dictionary(self):
        self.config.emotion_rules = [EmotionRule("赤面", ("red",))]
        self.view.list_images.selectAll()
        self.run_extract(QDialog.Accepted)
        self.assertEqual([entry.name for entry in self.view.entries()], ["表情 (expression)", "赤面", "b"])

    def add_child(self, name, tags):
        self.view.editor.add_child_row()
        row = self.view.rows[-1]
        row.edit_name.setText(name)
        row.edit_tags.setPlainText(tags)

    def add_expressions(self):
        self.add("表情 (expression)", "")
        self.add_child("泣き顔", "crying")
        self.add_child("笑顔", "smile")
        self.add_child("無表情", "expressionless")
        self.add("私服", "casual")
        self.add_child("上着なし", "smile")
        self.add_child("靴なし", "expressionless")

    def names(self):
        return [entry.name for entry in self.view.entries()]

    def test_sort_without_ai_reorders_only_expression_rows(self):
        self.add_expressions()
        with mock.patch.object(tag_set_emotion_sort, "get_ai_service", lambda: None):
            self.view.sort_by_emotion()
        self.assertEqual(self.names(), ["表情 (expression)", "無表情", "笑顔", "泣き顔", "私服", "上着なし", "靴なし"])
        self.assertEqual(self.view.publish_text().split("\n")[1], "- 無表情")

    def fake_ai(self, generate):
        provider = mock.Mock()
        provider.generate = generate
        service = mock.Mock()
        service.settings.model_name, service.settings.rpd_limit = "fake", 0
        service.tracker.today = lambda: {}
        patcher = mock.patch.object(tag_set_emotion_sort, "_ai_provider", lambda: (provider, service))
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask_sort(self, choice):
        patcher = mock.patch.object(tag_set_emotion_sort, "ask_emotion_sort", CallRecorder(choice))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sort_with_ai_follows_the_answer(self):
        def generate(system, user, schema=None):
            return LLMResult('{"r": [[0, 1, 1], [1, 5, 1], [2, 2, 1]]}', Usage())

        self.fake_ai(generate)
        self.ask_sort(SORT_CHOICE_AI)
        self.add_expressions()
        self.view.sort_by_emotion()
        self.assertEqual(self.names()[:4], ["表情 (expression)", "泣き顔", "無表情", "笑顔"])

    def test_failed_ai_sorts_by_words(self):
        def generate(system, user, schema=None):
            raise LLMError("offline")

        self.fake_ai(generate)
        self.ask_sort(SORT_CHOICE_AI)
        self.add_expressions()
        self.view.sort_by_emotion()
        self.assertEqual(self.names()[1:4], ["無表情", "笑顔", "泣き顔"])
        self.assertIn("offline", self.view.lbl_status.text())

    def test_cancelled_sort_keeps_the_order(self):
        self.fake_ai(None)
        self.ask_sort(SORT_CHOICE_CANCEL_SORT)
        self.add_expressions()
        self.view.sort_by_emotion()
        self.assertEqual(self.names()[1:4], ["泣き顔", "笑顔", "無表情"])

    def test_assign_names_to_expression_rows_by_their_tags(self):
        self.config.emotion_rules = [
            EmotionRule("笑顔 (smile)", ("smile",)), EmotionRule("猫口笑顔 (smile, :3)", ("smile", ":3"))]
        self.add("表情 (expression)", "")
        self.add_child("face_01", "smile, blush")
        self.add_child("face_02", ":3, smile")
        self.add_child("face_03", "frown")
        self.add("私服", "smile")
        self.view.assign_emotion_names()
        self.assertEqual(self.names(), ["表情 (expression)", "笑顔 (smile)", "猫口笑顔 (smile, :3)", "face_03", "私服"])

    def test_empty_dictionary_is_offered_for_editing(self):
        self.add("表情 (expression)", "")
        self.add_child("face_01", "smile")
        asked = CallRecorder(QMessageBox.No)
        with mock.patch.object(tag_set_builder_view.QMessageBox, "question", asked):
            self.view.assign_emotion_names()
        self.assertTrue(asked.called)
        self.assertEqual(self.names()[1], "face_01")

    def test_rows_with_the_same_name_are_colored(self):
        self.add("笑顔", "smile")
        self.add("笑顔 ", ":d")
        self.add("困り顔", "x")
        self.assertEqual([bool(row.combo_name.styleSheet()) for row in self.view.rows], [True, True, False])
        self.view.rows[1].edit_name.setText("満面の笑顔")
        self.assertEqual([bool(row.combo_name.styleSheet()) for row in self.view.rows], [False, False, False])

    def test_no_dataset_disables_buttons(self):
        view = TagSetBuilderView(DatasetModel())
        self.assertFalse(view.btn_add.isEnabled())
        self.assertFalse(view.btn_save.isEnabled())
        self.assertTrue(view.confirm_leave())
        view = None


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MainWindowTagSetTest(TempDirTestCase):
    """MainWindow とのつなぎ: 保存していないタグセットがあれば、別のフォルダの読み込みと終了の前に聞く。"""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.history_manager.DEFAULT_HISTORY_FILE", self.tmp / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from ui.main_window import MainWindow
        self.window = MainWindow(ConfigManager(self.tmp / "config.json"))
        self.addCleanup(setattr, self, "window", None)
        self.folder = self.make_dataset_folder({"a.png": "1girl"})
        self.window.dataset.load(str(self.folder))
        self.window.events.notify(Change.LOADED)
        self.window.tabs.setCurrentWidget(self.window.tag_cleansing_view)

    def tearDown(self):
        get_thumbnail_loader().stop_all()
        super().tearDown()

    def test_cancel_stops_loading_another_folder_and_closing(self):
        builder = self.window.tag_cleansing_view.builder_tab
        builder.editor.add_parent_row()
        builder.rows[0].edit_name.setText("A")
        asked = CallRecorder(SAVE_CHOICE_CANCEL)
        other = self.make_dataset_folder({"b.png": "x"}, name="other")
        with mock.patch.object(tag_set_builder_view, "ask_save_tag_sets", asked):
            self.window.dataset_view.load_folder(str(other))
            self.assertIsNone(self.window.dataset_view._load_thread)
            self.assertEqual(self.window.dataset.folder_path, self.folder)
            self.assertFalse(self.window.close())
        self.assertEqual(len(asked.calls), 2)
        self.assertEqual([entry.name for entry in builder.entries()], ["A"])
        builder = None


if __name__ == "__main__":
    unittest.main()
