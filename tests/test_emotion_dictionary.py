"""感情の辞書（core/emotion_dictionary.py）と、その編集画面のテスト。画面は出さない。"""

import json
import os
import unittest
from unittest import mock

from core.config_manager import ConfigManager
from core.emotion_dictionary import EmotionRule, find_emotion_name, merge_rules, parse_expression_text, parse_replacement_json
from tests.helpers import CallRecorder, TempDirTestCase

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False

if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog

    APP = QApplication.instance() or QApplication([])

    from ui.widgets import tag_set_dictionary_dialog
    from ui.widgets.tag_set_dictionary_dialog import TagSetDictionaryDialog

RULES = [EmotionRule("笑顔", ("smile",)), EmotionRule("猫口笑顔", ("smile", ":3")), EmotionRule("困り顔", ("a_puzzled_look",))]


class EmotionDictionaryTest(unittest.TestCase):
    def test_the_rule_with_more_tags_wins(self):
        self.assertEqual(find_emotion_name(["1girl", "smile"], RULES), "笑顔")
        self.assertEqual(find_emotion_name([":3", "smile"], RULES), "猫口笑顔")
        self.assertEqual(find_emotion_name(["A puzzled look"], RULES), "困り顔")
        self.assertIsNone(find_emotion_name(["frown"], RULES))

    def test_parse_the_reference_tool_format(self):
        text = json.dumps([{"replacement": "照れ顔", "trigger_tags": ["shy"]}, {"replacement": "", "trigger_tags": ["x"]}])
        self.assertEqual(parse_replacement_json(text), [EmotionRule("照れ顔", ("shy",))])
        for broken in ("{}", "[1]", "not json", '[{"replacement": "a", "trigger_tags": "shy"}]'):
            with self.assertRaises(ValueError):
                parse_replacement_json(broken)

    def test_parse_the_expression_text(self):
        rules, skipped = parse_expression_text("無表情 (expressionless)\n\n猫口笑顔 (smile, :3)\n泣き (:()\n> < (> <)\n見出し\n")
        self.assertEqual([rule.tags for rule in rules], [("expressionless",), ("smile", ":3"), (":(",), ("> <",)])
        self.assertEqual(rules[1].name, "猫口笑顔 (smile, :3)")
        self.assertEqual(skipped, 1)

    def test_merge_replaces_the_same_condition(self):
        merged = merge_rules(RULES, [EmotionRule("にこ", (":3", "smile")), EmotionRule("照れ", ("shy",))])
        self.assertEqual([rule.name for rule in merged], ["笑顔", "にこ", "困り顔", "照れ"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class TagSetDictionaryDialogTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.config = ConfigManager(self.tmp / "config.json")
        self.dialog = TagSetDictionaryDialog(self.config)
        self.addCleanup(setattr, self, "dialog", None)

    def test_save_rules_and_names(self):
        self.dialog.add_rule()
        self.dialog.table.item(0, 0).setText("笑顔")
        self.dialog.table.item(0, 1).setText("smile, :d")
        self.dialog.edit_names.setPlainText("制服\n\n制服\n水着")
        self.dialog.save()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        saved = ConfigManager(self.tmp / "config.json")
        self.assertEqual(saved.emotion_rules, [EmotionRule("笑顔", ("smile", ":d"))])
        self.assertEqual(saved.tag_set_names, ["制服", "水着"])

    def test_empty_condition_is_taken_from_the_name(self):
        self.dialog.add_rule()
        self.dialog.table.item(0, 0).setText("ドヤ顔 (doyagao)")
        self.dialog.save()
        self.assertEqual(self.config.emotion_rules, [EmotionRule("ドヤ顔 (doyagao)", ("doyagao",))])

    def test_incomplete_row_is_not_saved(self):
        self.dialog.add_rule()
        self.dialog.table.item(0, 0).setText("笑顔")
        warned = CallRecorder()
        with mock.patch.object(tag_set_dictionary_dialog.QMessageBox, "warning", warned):
            self.dialog.save()
        self.assertTrue(warned.called)
        self.assertEqual(self.config.emotion_rules, [])

    def test_import_json_adds_rules(self):
        path = self.tmp / "tag_replacement.json"
        path.write_text(json.dumps([{"replacement": "照れ顔", "trigger_tags": ["shy"]}]), encoding="utf-8")
        chosen = CallRecorder((str(path), ""))
        with mock.patch.object(tag_set_dictionary_dialog.QFileDialog, "getOpenFileName", chosen):
            self.dialog.import_file()
        self.assertEqual(self.dialog.rules(), [EmotionRule("照れ顔", ("shy",))])

    def test_import_text_adds_rules(self):
        path = self.tmp / "expression.txt"
        path.write_text("照れ顔 (shy)\n", encoding="utf-8-sig")
        chosen = CallRecorder((str(path), ""))
        with mock.patch.object(tag_set_dictionary_dialog.QFileDialog, "getOpenFileName", chosen):
            self.dialog.import_file()
        self.assertEqual(self.dialog.rules(), [EmotionRule("照れ顔 (shy)", ("shy",))])


if __name__ == "__main__":
    unittest.main()
