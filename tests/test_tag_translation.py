"""Tests for core.tag_translation (tag translations: dictionary → CSV → machine translation cache)."""

import json
import unittest
from datetime import date
from unittest import mock

from core.config_manager import ConfigManager
from core.dictionary_merger import merge_tag_dictionaries
from core.tag_dictionary import build_empty_dictionary_template
from core.tag_suggester import TagSuggestion
from core.tag_translation import (
    SOURCE_CSV, SOURCE_DICTIONARY, SOURCE_MACHINE, TranslationBatch, TranslationSettings, TranslationStore,
    TagTranslator, TranslationError, add_machine_translations, apply_translations, google_translate,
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
        self.store = TranslationStore(self.tmp / "google_translate.json")
        self.translator = TagTranslator(self.config, self.store, translate_func=fake_translate)
        self.translator.set_csv_entries([TagSuggestion("long_hair", "長い髪"), TagSuggestion("smile", "笑顔"),
                                         TagSuggestion("blush", "")])


class LookupTest(TranslatorTestBase):
    def test_priority_dictionary_then_csv_then_google(self):
        self.store.cache["zxzx"] = "グーグル訳"
        self.store.cache["smile"] = "使われない"
        self.assertEqual(self.translator.lookup("Long_Hair"), ("ロングヘア（辞書）", SOURCE_DICTIONARY))
        self.assertEqual(self.translator.lookup("smile"), ("笑顔", SOURCE_CSV))
        self.assertEqual(self.translator.lookup("zxzx"), ("グーグル訳", SOURCE_MACHINE))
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


class MachineTranslationsInDictionaryTest(TranslatorTestBase):
    """自動翻訳の訳は JSON辞書の machine_translations に自動で保存し、キャッシュを消しても残る。"""

    def read_dictionary(self):
        return json.loads(self.dictionary_path.read_text(encoding="utf-8"))

    def test_translations_are_saved_to_dictionary_and_survive_losing_the_cache(self):
        self.translator.translate_with_google(["zxzx", "blush"], "KEY")
        self.assertEqual(self.read_dictionary()["machine_translations"], {"blush": "訳:blush", "zxzx": "訳:zxzx"})
        self.assertEqual(self.read_dictionary()["translations"], {"long hair": "ロングヘア（辞書）"})  # 手の訳とは別
        (self.tmp / "google_translate.json").unlink()  # キャッシュファイルが消えても
        fresh = TagTranslator(self.config, TranslationStore(self.tmp / "google_translate.json"))
        self.assertEqual(fresh.lookup("zxzx"), ("訳:zxzx", SOURCE_MACHINE))
        self.assertEqual(fresh.untranslated(["zxzx", "blush", "new"]), ["new"])  # 再送しない

    def test_ai_translations_are_saved_too(self):
        provider = FakeProvider()
        self.translator.translate_with_ai(["tag1"], provider)
        self.assertEqual(self.read_dictionary()["machine_translations"], {"tag1": "AI:tag1"})

    def test_lookup_order_manual_csv_machine_cache(self):
        dictionary = self.read_dictionary()
        dictionary["machine_translations"] = {"long hair": "機械", "smile": "機械", "a": "辞書の機械訳"}
        self.dictionary_path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        self.store.cache.update({"a": "キャッシュ", "b": "キャッシュ"})
        self.assertEqual(self.translator.lookup("long hair"), ("ロングヘア（辞書）", SOURCE_DICTIONARY))
        self.assertEqual(self.translator.lookup("smile"), ("笑顔", SOURCE_CSV))
        self.assertEqual(self.translator.lookup("a"), ("辞書の機械訳", SOURCE_MACHINE))
        self.assertEqual(self.translator.lookup("b"), ("キャッシュ", SOURCE_MACHINE))

    def test_existing_cache_is_copied_but_not_over_manual_translations(self):
        self.store.cache.update({"long hair": "機械（使わない）", "old": "前の訳"})
        self.assertEqual(self.translator.save_machine_translations(), 1)
        self.assertEqual(self.read_dictionary()["machine_translations"], {"old": "前の訳"})
        self.assertEqual(self.translator.save_machine_translations(), 0)  # 2回目は書かない
        self.config.tag_dictionary_path = ""
        self.assertEqual(self.translator.save_machine_translations(), 0)  # 辞書がなければ何もしない

    def test_hand_edit_moves_out_of_machine_and_clearing_forgets_it(self):
        self.translator.translate_with_google(["zxzx", "blush"], "KEY")
        self.translator.set_dictionary_translation("zxzx", "確かめた訳")
        data = self.read_dictionary()
        self.assertEqual(data["translations"]["zxzx"], "確かめた訳")
        self.assertEqual(data["machine_translations"], {"blush": "訳:blush"})
        self.assertEqual(self.translator.lookup("zxzx"), ("確かめた訳", SOURCE_DICTIONARY))
        self.translator.set_dictionary_translation("blush", "")  # 空にすると自動翻訳の訳も消える
        self.assertEqual(self.read_dictionary()["machine_translations"], {})
        self.assertEqual(self.translator.lookup("blush"), ("", ""))  # キャッシュからも戻らない
        self.assertNotIn("blush", TranslationStore(self.tmp / "google_translate.json").cache)

    def test_add_machine_translations(self):
        dictionary = {"translations": {"a": "手"}}
        self.assertEqual(add_machine_translations(dictionary, {"A": "機械", "B_C": "訳", "d": " "}), ["b c"])
        self.assertEqual(dictionary["machine_translations"], {"b c": "訳"})
        self.assertEqual(add_machine_translations(dictionary, {"b c": "訳"}), [])

    def test_merge_combines_machine_translations_and_drops_hand_edited(self):
        existing = build_empty_dictionary_template()
        existing["translations"] = {"a": "手"}
        existing["machine_translations"] = {"b": "既存の機械訳"}
        incoming = build_empty_dictionary_template()
        incoming["machine_translations"] = {"a": "機械", "b": "取り込み", "c": "C"}
        merged = merge_tag_dictionaries(existing, incoming)
        self.assertEqual(merged["machine_translations"], {"b": "既存の機械訳", "c": "C"})


class GoogleTest(TranslatorTestBase):
    def test_translate_caches_and_counts_usage(self):
        keys = self.translator.untranslated(["zxzx", "blush", "smile"])
        self.assertEqual(self.translator.count_chars(keys), 9)
        self.assertEqual(self.translator.translate_with_google(keys, "KEY"), 2)
        self.assertEqual(self.sent, [(["zxzx", "blush"], "KEY")])
        self.assertEqual(self.translator.lookup("blush"), ("訳:blush", SOURCE_MACHINE))
        reloaded = TranslationStore(self.tmp / "google_translate.json")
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
        self.assertEqual(TranslationStore(self.tmp / "google_translate.json").month_usage(),
                         self.translator.count_chars([f"t{i}" for i in range(100)]))

    def test_usage_is_per_month_and_alert_at_threshold(self):
        self.store.add_usage(100, today=date(2026, 10, 31))
        self.store.add_usage(399_999)
        status = self.translator.google_usage_status()
        self.assertEqual((status.used, status.limit), (399_999, 500_000))
        self.assertFalse(status.alert)
        self.assertTrue(status.after(1).alert)  # 80% ちょうどでアラート
        TranslationSettings(enabled=True, free_chars=1000, alert_percent=50).to_config(self.config.config)
        self.assertEqual(TranslationSettings.from_config(self.config.config).alert_percent, 50)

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
            captured["headers"] = {key.lower(): value for key, value in request.header_items()}
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return Response({"data": {"translations": [{"translatedText": "長い髪 &amp; 目"}]}})

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            self.assertEqual(google_translate(["long hair"], "K&Y"), ["長い髪 & 目"])
        # レビュー #20 L2: API キーは URL ではなくヘッダーで送る（URL は記録に残りやすい）
        self.assertNotIn("K", captured["url"].split("translate/v2", 1)[1])
        self.assertNotIn("key=", captured["url"])
        self.assertEqual(captured["headers"]["x-goog-api-key"], "K&Y")
        self.assertEqual(captured["body"], {"q": ["long hair"], "source": "en", "target": "ja", "format": "text"})
        with mock.patch("urllib.request.urlopen", lambda r, timeout: Response({"data": {"translations": []}})):
            with self.assertRaises(TranslationError):
                google_translate(["a"], "K")


class TranslationStoreCorruptFileTest(TempDirTestCase):
    """レビュー #20 L1: 壊れたキャッシュは、黙って捨てず `.bak` に退避してログに出す（設定・履歴と同じ方式）。"""

    def setUp(self):
        super().setUp()
        self.path = self.tmp / "tag_translation_cache.json"

    def test_valid_file_is_loaded(self):
        self.path.write_text(json.dumps({"cache": {"smile": "笑顔"}, "usage": {"2026-11": 1200}}), encoding="utf-8")
        store = TranslationStore(self.path)
        self.assertEqual(store.cache, {"smile": "笑顔"})
        self.assertEqual(store.usage, {"2026-11": 1200})
        self.assertEqual(list(self.tmp.glob("*.bak")), [])

    def test_missing_file_starts_empty_without_noise(self):
        with self.assertNoLogs("core.file_safety", level="WARNING"):
            store = TranslationStore(self.path)
        self.assertEqual((store.cache, store.usage), ({}, {}))
        self.assertEqual(list(self.tmp.glob("*.bak")), [])

    def _assert_moved_aside(self, content):
        self.path.write_text(content, encoding="utf-8")
        with self.assertLogs("core.tag_translation", level="WARNING"):
            store = TranslationStore(self.path)
        self.assertEqual((store.cache, store.usage), ({}, {}))
        backups = list(self.tmp.glob("tag_translation_cache.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), content)   # 中身はそのまま残る
        self.assertFalse(self.path.exists())
        return store

    def test_invalid_json_is_moved_aside(self):
        self._assert_moved_aside('{"cache": {"smile": ')

    def test_wrong_structure_is_moved_aside(self):
        self._assert_moved_aside('["not", "an", "object"]')

    def test_bad_usage_value_is_moved_aside(self):
        self._assert_moved_aside('{"cache": {}, "usage": {"2026-11": "many"}}')

    def test_saving_after_recovery_keeps_the_backup(self):
        store = self._assert_moved_aside("{broken")
        store.cache["smile"] = "笑顔"
        store.save()
        self.assertEqual(TranslationStore(self.path).cache, {"smile": "笑顔"})
        self.assertEqual(len(list(self.tmp.glob("tag_translation_cache.json.*.bak"))), 1)


class FetchAndCommitTest(TranslatorTestBase):
    """レビュー #20 M3: 通信（fetch_*）は別スレッドで動かせるよう何も保存せず、保存（commit）は終わってから 1 回だけ行う。"""

    def setUp(self):
        super().setUp()
        from core.ai_assist.llm.usage import UsageTracker
        self.tracker = UsageTracker(self.tmp / "ai_usage.json", rpm=0, rpd=100)
        self.cache_path = self.tmp / "google_translate.json"

    def test_google_fetch_only_collects_and_commit_saves(self):
        batch = TranslationBatch()
        self.translator.fetch_with_google(["zxzx", "blush"], "KEY", batch)
        self.assertEqual(batch.results, {"zxzx": "訳:zxzx", "blush": "訳:blush"})
        self.assertEqual(batch.chars_sent, self.translator.count_chars(["zxzx", "blush"]))
        # fetch は、キャッシュ・使用量・ファイル・辞書のどれにも触れない
        self.assertEqual((self.translator.store.cache, self.translator.store.usage), ({}, {}))
        self.assertFalse(self.cache_path.exists())
        self.assertNotIn("machine_translations", json.loads(self.dictionary_path.read_text(encoding="utf-8")))
        self.assertEqual(self.translator.commit(batch), 2)
        self.assertEqual(self.translator.lookup("zxzx"), ("訳:zxzx", SOURCE_MACHINE))
        self.assertEqual(TranslationStore(self.cache_path).month_usage(), batch.chars_sent)
        self.assertEqual(json.loads(self.dictionary_path.read_text(encoding="utf-8"))["machine_translations"]["blush"], "訳:blush")

    def test_ai_fetch_only_collects_and_commit_saves(self):
        batch = TranslationBatch()
        self.translator.fetch_with_ai(["zxzx"], FakeProvider(), batch, self.tracker)
        self.assertEqual(batch.results, {"zxzx": "AI:zxzx"})
        self.assertEqual(self.translator.store.cache, {})
        self.assertFalse(self.cache_path.exists())
        self.assertEqual(self.tracker.today()["requests"], 1)      # 使用回数は通信のたびに数える
        self.assertEqual(self.translator.commit(batch), 1)
        self.assertEqual(TranslationStore(self.cache_path).cache, {"zxzx": "AI:zxzx"})

    def test_google_cancel_between_requests(self):
        # Google 翻訳でも、リクエストとリクエストの間（100 件ごと）で中止できる
        keys = [f"tag{i}" for i in range(250)]
        batch = TranslationBatch()
        progress = []
        self.translator.fetch_with_google(keys, "KEY", batch, cancelled=lambda: len(self.sent) >= 1,
                                          progress=lambda done, total: progress.append((done, total)))
        self.assertEqual([len(texts) for texts, _ in self.sent], [100])    # 最初の 1 回だけ送った
        self.assertEqual(len(batch.results), 100)
        self.assertEqual(progress, [(100, 250)])
        self.assertEqual(batch.chars_sent, self.translator.count_chars(keys[:100]))

    def test_google_progress_is_reported_per_request(self):
        progress = []
        self.translator.fetch_with_google([f"tag{i}" for i in range(250)], "KEY", TranslationBatch(),
                                          progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(progress, [(100, 250), (200, 250), (250, 250)])

    def test_error_carries_what_was_collected_so_far(self):
        calls = []

        def flaky(texts, api_key):
            calls.append(texts)
            if len(calls) == 2:
                raise TranslationError("HTTP 403")
            return ["x"] * len(texts)
        self.translator.translate_func = flaky
        batch = TranslationBatch()
        with self.assertRaises(TranslationError) as raised:
            self.translator.fetch_with_google([f"t{i}" for i in range(150)], "KEY", batch)
        self.assertEqual(raised.exception.done, 100)
        self.assertIs(raised.exception.batch, batch)
        self.assertEqual(len(batch.results), 100)
        self.assertEqual(batch.chars_sent, self.translator.count_chars([f"t{i}" for i in range(100)]))

    def test_unexpected_error_becomes_a_translation_error_and_keeps_partial_results(self):
        from core.ai_assist.llm.usage import UsageTracker

        class Boom(FakeProvider):
            def generate(self, system, user, image=None, schema=None):
                if self.calls:
                    raise RuntimeError("provider bug")
                return super().generate(system, user, image, schema)
        from core.tag_translation import AI_BATCH_SIZE
        batch = TranslationBatch()
        keys = [f"t{i}" for i in range(AI_BATCH_SIZE * 2)]
        with self.assertLogs("core.tag_translation", level="ERROR"):
            with self.assertRaises(TranslationError) as raised:
                self.translator.fetch_with_ai(keys, Boom(), batch, UsageTracker(self.tmp / "u.json", rpm=0, rpd=100))
        self.assertIn("provider bug", str(raised.exception))
        self.assertEqual((raised.exception.done, len(batch.results)), (AI_BATCH_SIZE, AI_BATCH_SIZE))

    def test_translate_with_wrappers_still_collect_and_save_in_one_call(self):
        self.assertEqual(self.translator.translate_with_google(["zxzx"], "KEY"), 1)
        self.assertEqual(TranslationStore(self.cache_path).cache["zxzx"], "訳:zxzx")
        self.assertEqual(self.translator.translate_with_google(["a", "b"], "KEY", cancelled=lambda: True), 0)


class FakeProvider:
    """AIタグ補完の LLMProvider の代わり。schema と送ったタグを記録し、決まった応答を返す。"""

    def __init__(self, reply=None, error=None):
        self.calls = []
        self.reply = reply
        self.error = error

    def generate(self, system, user, image=None, schema=None):
        from core.ai_assist.llm.base import LLMResult
        from core.ai_assist.models import Usage
        tags = json.loads(user)
        self.calls.append((tags, schema))
        if self.error is not None:
            raise self.error
        text = self.reply if self.reply is not None else json.dumps({"t": [[t, f"AI:{t}"] for t in tags]}, ensure_ascii=False)
        return LLMResult(text, Usage(input_tokens=10, output_tokens=20, total_tokens=30))


class AITranslationTest(TranslatorTestBase):
    def setUp(self):
        super().setUp()
        from core.ai_assist.llm.usage import UsageTracker
        self.tracker = UsageTracker(self.tmp / "ai_usage.json", rpm=0, rpd=3)

    def test_translates_in_batches_and_counts_requests_with_ai_completion(self):
        from core.tag_translation import AI_BATCH_SIZE, AI_TRANSLATION_SCHEMA, ai_usage_status
        provider = FakeProvider()
        keys = [f"tag{i}" for i in range(AI_BATCH_SIZE + 5)]
        self.assertEqual(self.translator.ai_request_count(keys), 2)
        progress = []
        done = self.translator.translate_with_ai(keys, provider, self.tracker, progress=lambda d, t: progress.append((d, t)))
        self.assertEqual(done, len(keys))
        self.assertEqual([len(tags) for tags, _ in provider.calls], [AI_BATCH_SIZE, 5])
        self.assertIs(provider.calls[0][1], AI_TRANSLATION_SCHEMA)
        self.assertEqual(progress[-1], (len(keys), len(keys)))
        self.assertEqual(self.translator.lookup("tag3"), ("AI:tag3", SOURCE_MACHINE))
        self.assertEqual(self.tracker.today()["requests"], 2)  # AIタグ補完と同じ記録
        status = ai_usage_status(self.tracker, 3, 80)
        self.assertEqual((status.used, status.limit), (2, 3))
        self.assertFalse(status.alert)
        self.assertTrue(status.after(1).alert)
        self.assertEqual(ai_usage_status(self.tracker, 0, 80).alert, False)  # 上限が未設定なら出さない

    def test_daily_limit_stops_and_reports_done(self):
        from core.tag_translation import AI_BATCH_SIZE
        provider = FakeProvider()
        keys = [f"t{i}" for i in range(AI_BATCH_SIZE * 5)]
        with self.assertRaises(TranslationError) as raised:
            self.translator.translate_with_ai(keys, provider, self.tracker)
        self.assertEqual(raised.exception.done, AI_BATCH_SIZE * 3)  # 1日 3 回で止まる
        self.assertEqual(len(provider.calls), 3)
        self.assertEqual(len(TranslationStore(self.tmp / "google_translate.json").cache), AI_BATCH_SIZE * 3)

    def test_llm_errors_and_cancel(self):
        from core.ai_assist.llm.base import EmptyResponseError
        from core.ai_assist.models import Usage
        provider = FakeProvider(error=EmptyResponseError("空でした", usage=Usage(input_tokens=5), requests=2))
        with self.assertRaises(TranslationError):
            self.translator.translate_with_ai(["a"], provider, self.tracker)
        self.assertEqual(self.tracker.today()["requests"], 2)  # 失敗した分も数える
        self.assertEqual(self.translator.translate_with_ai(["a", "b"], FakeProvider(), self.tracker, cancelled=lambda: True), 0)

    def test_parse_ignores_unknown_tags_and_fences(self):
        from core.tag_translation import parse_ai_translations
        text = '```json\n{"t": [["Long_Hair", "長い髪"], ["other", "x"], ["smile", ""], ["bad"]]}\n```'
        self.assertEqual(parse_ai_translations(text, ["long hair", "smile"]), {"long hair": "長い髪"})
        self.assertEqual(parse_ai_translations("not json", ["a"]), {})

    def test_settings_default_ai_and_legacy_google_config(self):
        self.assertEqual(TranslationSettings.from_config({}).service, "ai")
        legacy = {"google_translate": {"enabled": True, "free_chars": 1000, "alert_percent": 70}}
        settings = TranslationSettings.from_config(legacy)
        self.assertEqual((settings.enabled, settings.service, settings.free_chars), (True, "google", 1000))
        settings.to_config(legacy)
        self.assertNotIn("google_translate", legacy)
        self.assertEqual(legacy["tag_translation"]["service"], "google")

    # ---------------------------------------------------------------- 「自動で翻訳する」の設定（#7）
    def test_auto_translate_is_off_by_default_and_for_old_config_files(self):
        self.assertFalse(TranslationSettings().auto_translate)
        self.assertFalse(TranslationSettings.from_config({}).auto_translate)
        old = {"tag_translation": {"enabled": True, "service": "ai", "free_chars": 1000, "alert_percent": 70}}
        settings = TranslationSettings.from_config(old)          # 値のない古い設定ファイル
        self.assertEqual((settings.enabled, settings.auto_translate), (True, False))
        self.assertFalse(settings.runs_automatically)

    def test_auto_translate_is_saved_and_read_back(self):
        config = {}
        TranslationSettings(enabled=True, auto_translate=True).to_config(config)
        self.assertIs(config["tag_translation"]["auto_translate"], True)
        read = TranslationSettings.from_config(config)
        self.assertEqual((read.enabled, read.auto_translate), (True, True))
        # 既存の項目を、これまでの並びのまま（位置引数で）作っても、新しい項目はオフのまま
        self.assertFalse(TranslationSettings(True, "ai", 1000, 70).auto_translate)

    def test_auto_translate_works_only_together_with_the_use_setting(self):
        self.assertTrue(TranslationSettings(enabled=True, auto_translate=True).runs_automatically)
        self.assertFalse(TranslationSettings(enabled=False, auto_translate=True).runs_automatically)
        self.assertFalse(TranslationSettings(enabled=True, auto_translate=False).runs_automatically)

    def test_untranslated_keeps_the_first_order_and_drops_duplicates_among_many_tags(self):
        tags = ["zz", "Long_Hair", "aa", "ZZ", "smile", "new_tag", "new tag", "aa", "blush"]
        self.assertEqual(self.translator.untranslated(tags), ["zz", "aa", "new tag", "blush"])
        many = [f"tag_{i % 3000}" for i in range(30000)]         # 同じタグがたくさんあっても、1 回ずつだけ
        self.assertEqual(self.translator.untranslated(many), [f"tag {i}" for i in range(3000)])


if __name__ == "__main__":
    unittest.main()
