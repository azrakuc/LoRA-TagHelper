"""表情の行の分類と並べ替え（core/emotion_sort.py）のテスト。"""

import unittest
from types import SimpleNamespace

from core.emotion_sort import (
    AI_BATCH_SIZE, ANGRY, JOY, NEUTRAL, OTHER, SAD, SHY, SURPRISE, classify_by_words, classify_with_ai,
    emotion_order, parse_ai_classifications,
)
from core.tag_set import TagSetEntry


def entry(name, tags=""):
    return TagSetEntry(name, tags, True)


class WordsTest(unittest.TestCase):
    def test_groups_from_tags(self):
        for tags, group in (("expressionless", NEUTRAL), ("smile, :d, blush", JOY), ("shy, smile, blush", SHY),
                            ("tears, blush", SAD), ("angry, open mouth", ANGRY), ("surprised", SURPRISE),
                            ("kiss, tongue", OTHER)):
            self.assertEqual(classify_by_words(entry("face_01", tags))[0], group, tags)

    def test_name_words_come_first(self):
        self.assertEqual(classify_by_words(entry("照れ笑顔 (smile, red cheek)", "smile, red cheek"))[0], SHY)
        self.assertEqual(classify_by_words(entry("困り顔 (a puzzled look)", "a puzzled look"))[0], SURPRISE)

    def test_words_of_the_json_emotion_list(self):
        """tag_replacement.json にある名前と条件のタグも、「その他」にせず分類する。"""
        for name, tag, group in (
                ("飽き顔", "bored", ANGRY), ("不快顔", "displeased", ANGRY), ("冷徹顔", "stern", ANGRY),
                ("溜息顔", "sigh", SAD), ("嘆き顔", "lamentation", SAD), ("怯え顔", "frightened", SURPRISE),
                ("恐れ顔", "afraid", SURPRISE), ("当惑顔", "disconcerted", SURPRISE), ("ストレス顔", "stressed", SURPRISE),
                ("寝顔", "zzz", NEUTRAL), ("疲労顔", "tired", NEUTRAL)):
            self.assertEqual(classify_by_words(entry(f"{name} ({tag})", tag))[0], group, name)
            self.assertEqual(classify_by_words(entry("face_01", tag))[0], group, tag)     # 名前がなくてもタグで

    def test_order_is_group_then_intensity(self):
        entries = [entry("c", "crying"), entry("b", "happy"), entry("a", "smile"), entry("d", "tearful")]
        order = emotion_order(entries, [classify_by_words(e) for e in entries])
        self.assertEqual([entries[i].name for i in order], ["a", "b", "d", "c"])


class AITest(unittest.TestCase):
    def test_parse_ignores_bad_items_and_rejects_non_json(self):
        self.assertEqual(parse_ai_classifications('```json\n{"r": [[0, 2, 9], [1, 99, 1], ["x"]]}\n```'), {0: (2, 5)})
        self.assertEqual(parse_ai_classifications("[[3, 1, 0]]"), {3: (1, 1)})
        for broken in ("sorry", '{"r": 1}'):
            with self.assertRaises(ValueError):
                parse_ai_classifications(broken)

    def test_batches_count_usage_and_missing_rows_use_words(self):
        sent, recorded = [], []
        provider = SimpleNamespace(generate=lambda system, user, schema=None: sent.append(user) or SimpleNamespace(
            text='{"r": [[0, 5, 2]]}', usage=None, requests=1))
        tracker = SimpleNamespace(check=lambda: None, record=lambda usage, requests: recorded.append(requests))
        entries = [entry(f"f{i}", "smile") for i in range(AI_BATCH_SIZE + 1)]
        classes = classify_with_ai(entries, provider, tracker)
        self.assertEqual((len(sent), recorded), (2, [1, 1]))
        self.assertEqual(classes[0], (5, 2))
        self.assertEqual(classes[1][0], JOY)
        self.assertIsNone(classify_with_ai(entries, provider, tracker, cancelled=lambda: True))


if __name__ == "__main__":
    unittest.main()
