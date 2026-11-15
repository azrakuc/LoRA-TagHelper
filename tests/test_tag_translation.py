"""Tests for core.tag_translation (tag translations: dictionary → CSV → Google cache)."""

import json
import unittest
from datetime import date
from unittest import mock

from core.config_manager import ConfigManager
from core.dictionary_merger import merge_tag_dictionaries
from core.tag_dictionary import build_empty_dictionary_template
from core.tag_suggester import TagSuggestion
from core.tag_translation import (
    SOURCE_CSV, SOURCE_DICTIONARY, SOURCE_GOOGLE, GoogleTranslateSettings, GoogleTranslateStore,
    TagTranslator, TranslationError, apply_translations, google_translate,
)
from tests.helpers import TempDirTestCase


class TranslatorTestBase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.dictionary_path = self.tmp / "dict.json"
        dictionary = build_empty_dictionary_template()
        dictionary["translations"] = {"long hair": "ロングヘア（辞書）"}
        self.dictionary_path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        self.config = ConfigManager(self.tmp / "config.json")
        self.config.tag_dictionary_path = str(self.dictionary_path)
        self.config.tag_dictionary_mode = "json"
        self.sent = []

        def fake_translate(texts, api_key):
            self.sent.append((list(texts), api_key))
            return [f"訳:{t}" for t in texts]
        self.store = GoogleTranslateStore(self.tmp / "google_translate.json")
        self.translator = TagTranslator(self.config, self.store, translate_func=fake_translate)
        self.translator.set_csv_entries([TagSuggestion("long_hair", "長い髪"), TagSuggestion("smile", "笑顔"),
                                         TagSuggestion("blush", "")])


class LookupTest(TranslatorTestBase):
    def test_priority_dictionary_then_csv_then_google(self):
        self.store.cache["zxzx"] = "グーグル訳"
        self.store.cache["smile"] = "使われない"
        self.assertEqual(self.translator.lookup("Long_Hair"), ("ロングヘア（辞書）", SOURCE_DICTIONARY))
        self.assertEqual(self.translator.lookup("smile"), ("笑顔", SOURCE_CSV))
        self.assertEqual(self.translator.lookup("zxzx"), ("グーグル訳", SOURCE_GOOGLE))
        self.assertEqual(self.translator.lookup("blush"), ("", ""))  # CSV の訳が空
        self.assertEqual(self.translator.untranslated(["blush", "Blush", "smile", "new_tag"]), ["blush", "new tag"])

    def test_without_json_dictionary_uses_csv_only(self):
        self.config.tag_dictionary_path = ""
        self.assertEqual(self.translator.lookup("long hair"), ("長い髪", SOURCE_CSV))
        with self.assertRaises(ValueError):
            self.translator.set_dictionary_translation("x", "y")


class DictionaryWriteTest(TranslatorTestBase):
    def test_set_and_clear_translation_keeps_other_data_and_backs_up_once(self):
        self.translator.set_dictionary_translation("Hinagishi_Nozomi", "雛岸のぞみ")
        self.translator.set_dictionary_translation("smile", "にっこり")
        data = json.loads(self.dictionary_path.read_text(encoding="utf-8"))
        self.assertEqual(data["translations"], {"hinagishi nozomi": "雛岸のぞみ", "long hair": "ロングヘア（辞書）",
                                                "smile": "にっこり"})
        self.assertIn("categories", data)
        self.assertEqual(self.translator.lookup("smile"), ("にっこり", SOURCE_DICTIONARY))  # CSV より優先
        self.translator.set_dictionary_translation("smile", "  ")  # 空で削除 → CSV に戻る
        self.assertEqual(self.translator.lookup("smile"), ("笑顔", SOURCE_CSV))
        from core.dictionary_io import BACKUP_DIR_NAME
        self.assertEqual(len(list((self.dictionary_path.parent / BACKUP_DIR_NAME).iterdir())), 1)  # 起動中に1回だけ

    def test_apply_translations_reports_changes(self):
        dictionary = {}
        self.assertTrue(apply_translations(dictionary, {"A_B": "x"}))
        self.assertFalse(apply_translations(dictionary, {"a b": "x"}))
        self.assertTrue(apply_translations(dictionary, {"a b": ""}))
        self.assertEqual(dictionary["translations"], {})

    def test_merge_keeps_both_translations_existing_first(self):
        existing = build_empty_dictionary_template()
        existing["translations"] = {"a": "既存", "b": "B"}
        incoming = build_empty_dictionary_template()
        incoming["translations"] = {"a": "取り込み", "c": "C"}
        merged = merge_tag_dictionaries(existing, incoming)
        self.assertEqual(merged["translations"], {"a": "既存", "b": "B", "c": "C"})


class GoogleTest(TranslatorTestBase):
    def test_translate_caches_and_counts_usage(self):
        keys = self.translator.untranslated(["zxzx", "blush", "smile"])
        self.assertEqual(self.translator.count_chars(keys), 9)
        self.assertEqual(self.translator.translate_with_google(keys, "KEY"), 2)
        self.assertEqual(self.sent, [(["zxzx", "blush"], "KEY")])
        self.assertEqual(self.translator.lookup("blush"), ("訳:blush", SOURCE_GOOGLE))
        reloaded = GoogleTranslateStore(self.tmp / "google_translate.json")
        self.assertEqual(reloaded.cache["zxzx"], "訳:zxzx")
        self.assertEqual(reloaded.month_usage(), 9)

    def test_large_requests_are_split(self):
        keys = [f"tag{i}" for i in range(250)]
        self.translator.translate_with_google(keys, "KEY")
        self.assertEqual([len(texts) for texts, _ in self.sent], [100, 100, 50])

    def test_failure_counts_only_successful_chunks(self):
        calls = []

        def flaky(texts, api_key):
            calls.append(texts)
            if len(calls) == 2:
                raise TranslationError("HTTP 403: API key not valid")
            return ["x"] * len(texts)
        self.translator.translate_func = flaky
        with self.assertRaises(TranslationError):
            self.translator.translate_with_google([f"t{i}" for i in range(150)], "KEY")
        self.assertEqual(GoogleTranslateStore(self.tmp / "google_translate.json").month_usage(),
                         self.translator.count_chars([f"t{i}" for i in range(100)]))

    def test_usage_is_per_month_and_alert_at_threshold(self):
        self.store.add_usage(100, today=date(2026, 10, 31))
        self.store.add_usage(399_999)
        status = self.translator.usage_status()
        self.assertEqual((status.used, status.limit), (399_999, 500_000))
        self.assertFalse(status.alert)
        self.assertTrue(status.after(1).alert)  # 80% ちょうどでアラート
        GoogleTranslateSettings(enabled=True, free_chars=1000, alert_percent=50).to_config(self.config.config)
        self.assertEqual(GoogleTranslateSettings.from_config(self.config.config).alert_percent, 50)

    def test_google_translate_request_and_errors(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return Response({"data": {"translations": [{"translatedText": "長い髪 &amp; 目"}]}})

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            self.assertEqual(google_translate(["long hair"], "K&Y"), ["長い髪 & 目"])
        self.assertIn("key=K%26Y", captured["url"])
        self.assertEqual(captured["body"], {"q": ["long hair"], "source": "en", "target": "ja", "format": "text"})
        with mock.patch("urllib.request.urlopen", lambda r, timeout: Response({"data": {"translations": []}})):
            with self.assertRaises(TranslationError):
                google_translate(["a"], "K")


if __name__ == "__main__":
    unittest.main()
