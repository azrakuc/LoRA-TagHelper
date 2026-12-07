"""設定の「辞書設定」から開く、辞書の全タグの分類先を付け替える画面。"""

import json
import os
import unittest
from unittest import mock

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

from core.tag_dictionary import build_custom_tag_dict, move_tags_to_categories
from tests.helpers import CallRecorder, TempDirTestCase

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

    APP = QApplication.instance() or QApplication([])


def sample():
    return {
        "category_order": ["hair", "attire", "other"],
        "categories": {
            "hair": {"label": "髪", "tags": ["long hair", "ponytail"]},
            "attire": {"label": "衣装", "tags": ["skirt"]},
            "other": {"label": "その他", "tags": []},
        },
        "aliases": {"pony tail": "ponytail"},
        "translations": {"skirt": "スカート"},
    }


class MoveTagsTest(unittest.TestCase):
    def test_moves_tags_and_keeps_the_rest(self):
        dictionary = sample()
        move_tags_to_categories(dictionary, [("ponytail", "attire")])
        self.assertEqual(dictionary["categories"]["hair"]["tags"], ["long hair"])
        self.assertEqual(dictionary["categories"]["attire"]["tags"], ["skirt", "ponytail"])
        self.assertEqual(build_custom_tag_dict(dictionary)["pony tail"], "attire")
        self.assertEqual(dictionary["translations"], {"skirt": "スカート"})


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DictionaryCategoryDialogTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "dict.json"
        self.path.write_text(json.dumps(sample(), ensure_ascii=False), encoding="utf-8")

    def dialog(self, dataset_tags=()):
        from ui.widgets.dictionary_category_dialog import DictionaryCategoryDialog
        self.view = DictionaryCategoryDialog(str(self.path), dataset_tags=dataset_tags)
        self.addCleanup(setattr, self, "view", None)
        return self.view

    def shown(self, dialog):
        return [dialog.model.index(row, 0).data() for row in range(dialog.model.rowCount())]

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_lists_every_tag_without_aliases_and_filters(self):
        dialog = self.dialog()
        self.assertEqual(self.shown(dialog), ["long hair", "ponytail", "skirt"])
        dialog.combo_filter.setCurrentIndex(dialog.combo_filter.findData("hair"))
        self.assertEqual(self.shown(dialog), ["long hair", "ponytail"])
        dialog.edit_search.setText("Pony")
        self.assertEqual(self.shown(dialog), ["ponytail"])
        self.assertFalse(dialog.btn_move.isEnabled())

    def test_selected_tags_are_moved_and_saved_with_a_backup(self):
        dialog = self.dialog()
        dialog.table.selectAll()
        dialog.combo_target.setCurrentIndex(dialog.combo_target.findData("other"))
        dialog.btn_move.click()
        self.assertEqual(self.saved(), sample())       # 保存するまで、ファイルは変えない
        self.assertEqual(dialog.model.index(0, 2).data(), "髪 → その他")
        saved = CallRecorder()
        dialog.dictionary_saved.connect(saved)
        dialog._save()
        self.assertEqual(self.saved()["categories"]["other"]["tags"], ["long hair", "ponytail", "skirt"])
        self.assertTrue(saved.called)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertTrue(list(self.tmp.glob("**/dict*.bak*")))

    def test_saving_keeps_what_was_written_while_open(self):
        dialog = self.dialog()
        changed = sample()
        changed["machine_translations"] = {"ponytail": "ポニーテール"}
        self.path.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        dialog.model.move([2], "hair")
        dialog._save()
        self.assertEqual(self.saved()["machine_translations"], {"ponytail": "ポニーテール"})
        self.assertIn("skirt", self.saved()["categories"]["hair"]["tags"])

    def test_closing_with_changes_asks_first(self):
        dialog = self.dialog()
        dialog.model.move([0], "attire")
        question = CallRecorder(QMessageBox.No)
        with mock.patch.object(QMessageBox, "question", question):
            dialog.show()
            dialog.reject()
            self.assertTrue(dialog.isVisible())
            question.return_value = QMessageBox.Yes
            dialog.reject()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.saved(), sample())

    def test_unregistered_tags_are_listed_and_registered(self):
        dictionary = sample()
        dictionary["machine_translations"] = {"torn shoes": "破れた靴"}     # 訳だけがあるタグ
        self.path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        # 登録済み（表記違いを含む）とエイリアスは、未登録にしない。同じタグの表記違いは 1 行にまとめる
        dialog = self.dialog(["Long_Hair", "pony tail", "torn_skirt", "torn skirt", ""])
        dialog.combo_filter.setCurrentIndex(dialog.combo_filter.findData(""))
        self.assertEqual(self.shown(dialog), ["torn shoes", "torn_skirt"])
        self.assertEqual(dialog.model.index(0, 2).data(), "未登録")
        self.assertEqual(dialog.combo_target.findData(""), -1)         # 未登録には移せない
        self.assertEqual(dialog.model.moves(), [])
        dialog.table.selectAll()
        dialog.combo_target.setCurrentIndex(dialog.combo_target.findData("other"))     # 「その他」にも登録できる
        dialog.btn_move.click()
        self.assertEqual(dialog.model.index(0, 2).data(), "未登録 → その他")
        dialog._save()
        self.assertEqual(self.saved()["categories"]["other"]["tags"], ["torn shoes", "torn_skirt"])
        self.assertEqual(build_custom_tag_dict(self.saved())["torn skirt"], "other")

    def test_settings_tab_passes_the_tags_of_the_loaded_images(self):
        from types import SimpleNamespace
        from core.config_manager import ConfigManager
        from ui.views import dictionary_settings_view
        dataset = SimpleNamespace(items=[SimpleNamespace(current_tags=["torn skirt", "skirt"])])
        tab = dictionary_settings_view.DictionarySettingsWidget(ConfigManager(self.tmp / "config.json"), dataset=dataset)
        tab.dictionary_path_edit.setText(str(self.path))
        listed = []

        def fake_exec(dialog):
            listed.extend(self.shown(dialog))
            return QDialog.Rejected

        with mock.patch.object(dictionary_settings_view.DictionaryCategoryDialog, "exec", fake_exec):
            tab._edit_categories()
        self.assertIn("torn skirt", listed)

    def test_settings_tab_button_needs_a_readable_dictionary(self):
        from core.config_manager import ConfigManager
        from ui.views.dictionary_settings_view import DictionarySettingsWidget
        tab = DictionarySettingsWidget(ConfigManager(self.tmp / "config.json"))
        information, critical = CallRecorder(), CallRecorder()
        with mock.patch.object(QMessageBox, "information", information):
            tab._edit_categories()                       # 辞書を選んでいない
        self.assertTrue(information.called)
        self.path.write_text("{ broken", encoding="utf-8")
        tab.dictionary_path_edit.setText(str(self.path))
        with mock.patch.object(QMessageBox, "critical", critical):
            tab._edit_categories()
        self.assertTrue(critical.called)


if __name__ == "__main__":
    unittest.main()
