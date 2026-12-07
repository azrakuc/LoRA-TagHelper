"""AIタグ補完（core.ai_assist）のテスト。LLM は偽物を使い、APIは呼ばない."""

import json
import os
import unittest
from unittest import mock

try:  # requirements.txt で入る依存。未導入の環境ではこのファイルのテストを飛ばす
    import pydantic  # noqa: F401
    import rapidfuzz  # noqa: F401
except ImportError:
    raise unittest.SkipTest("AIタグ補完の依存（pydantic / rapidfuzz）が入っていません")

from tests.helpers import PNG_GRAY_ALPHA, PNG_RGB, TempDirTestCase, caller_is_released_without_gc, write_png16
from core.ai_assist.assistant import Assistant, AssistRequest, prepare_image
from core.ai_assist.booru_dictionary import DictConfig, TagDictionary, normalize_tag
from core.ai_assist.categories import UNCATEGORIZED, CategoryMap
from core.ai_assist.coverage import missing_categories
from core.ai_assist.llm.base import LLMProvider, LLMResult
from core.ai_assist.llm.usage import QuotaError, ResponseCache, UsageTracker
from core.ai_assist.models import Answer, ImageSession, Usage
from core.ai_assist.service import AIAssistService
from core.ai_assist.session_store import STATE_DIR_NAME, SessionStore
from core.ai_assist.settings import (
    CONFIG_KEY, AISettings, get_api_key, migrate_legacy_settings, prepare_keyring, set_api_key,
)
from core.ai_assist.tag_format import CaptionStyle, booru_tags, detect_style, to_booru, to_caption
from core.ai_assist.validator import CompactParseError, ValidationContext, parse_compact, validate
from core.config_manager import ConfigManager

DICT_ROWS = [
    ["1girl", "一人の女の子"], ["solo", "一人の女の子"], ["highres", "高画質"],
    ["smile", "笑顔"], ["blush", "赤面"], ["looking_at_viewer", "主観視点"],
    ["sitting", "座り"], ["standing", "立ち絵"], ["book", "本"], ["chair", "椅子"],
    ["desk", "机"], ["classroom", "教室"], ["studying", "勉強する"], ["kitchen", "台所"],
    ["cooking", "料理"], ["apron", "エプロン"], ["crossed_arms", "交差した腕"],
    ["hand_on_own_cheek", "自分の頬に手をかけます"], ["holding_book", "本を持っている"],
    ["talking", "話している"], ["sailing", "セーリング"], ["masterpiece", "傑作"],
]

# テスト用のカテゴリ（ID）。実アプリでは TagSorter / JSON辞書から作られる
CATEGORY_OF = {
    "smile": "expression", "blush": "expression", "looking_at_viewer": "gaze",
    "classroom": "background", "kitchen": "background", "desk": "objects", "chair": "objects",
    "book": "objects", "studying": "action", "cooking": "action", "sitting": "pose",
    "standing": "pose", "hand_on_own_cheek": "hands", "crossed_arms": "arms",
}
ORDER = ["expression", "gaze", "background", "objects", "action", "pose", "hands", "arms", "other"]
LABELS = {"expression": "表情", "background": "背景", "objects": "小物"}


def make_dictionary():
    return TagDictionary.from_rows(DICT_ROWS)


def make_categories(excluded=("masterpiece",)):
    return CategoryMap(lambda t: CATEGORY_OF.get(to_booru(t), "other"), ORDER, LABELS, excluded)


class FakeProvider(LLMProvider):
    name = "fake"
    model = "fake-1"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def generate(self, system, user, image=None):
        self.calls.append((system, user, image))
        return LLMResult(self.replies.pop(0), Usage(input_tokens=100, output_tokens=20, total_tokens=120))


STEP1 = json.dumps({
    "s": [["classroom", "h"], ["studying", "h"]],
    "p": [["desk", "m"], ["book", "m"]],
    "q": [{"i": "pose", "t": "座っていますか？", "y": ["sitting"], "n": ["standing"]}],
})
STEP2 = json.dumps({"s": [["sitting", "h"]], "p": [["chair", "m"]],
                    "q": [{"i": "book", "t": "本を持っていますか？", "y": ["holding_book"]}]})


# ---------------------------------------------------------------- 辞書
class BooruDictionaryTest(TempDirTestCase):
    def test_normalize(self):
        self.assertEqual(normalize_tag("  Looking At Viewer "), "looking_at_viewer")
        self.assertEqual(normalize_tag(r"hatsune miku \(cosplay\)"), "hatsune_miku_(cosplay)")

    def test_resolve_translation_similar(self):
        d = make_dictionary()
        self.assertEqual(d.resolve("Hand on own cheek"), "hand_on_own_cheek")
        self.assertIsNone(d.resolve("nonexistent_tag"))
        self.assertEqual(d.translation("desk"), "机")
        self.assertEqual(d.similar("hand_on_cheek"), "hand_on_own_cheek")
        self.assertIsNone(d.similar("smiling"))  # sailing に化けない

    def test_search(self):
        d = make_dictionary()
        result = d.search("教室で勉強している")
        self.assertIn("classroom", result)
        self.assertIn("studying", result)
        self.assertNotIn("talking", result)  # 送り仮名だけの一致は無視
        self.assertIn("holding_book", d.search("本を持っている"))
        self.assertEqual(d.search("sitting in classroom")[:2], ["sitting", "classroom"])

    def test_load_csv_like_autocomplete_dictionary(self):
        path = self.tmp / "danbooru.csv"
        path.write_text("long_hair,長い髪\nsmile,笑顔\n", encoding="utf-8")
        d = TagDictionary.load(DictConfig(path=str(path)))
        self.assertEqual(len(d), 2)
        self.assertEqual(d.translation("long hair"), "長い髪")

    def test_load_tagcomplete_format(self):
        path = self.tmp / "d.csv"
        path.write_text('name,category,count,aliases\nsmile,0,100,"smiling,smiles"\nsome_artist,1,50,\n',
                        encoding="utf-8")
        d = TagDictionary.load(DictConfig(path=str(path), translation_col=None, category_col=1, alias_col=3))
        self.assertEqual(d.resolve("smiling"), "smile")
        self.assertTrue(d.is_excluded_category("some_artist"))


# ---------------------------------------------------------------- 表記の変換
class SharedNormalizationTest(unittest.TestCase):
    """Issue #7: AI と Danbooru 辞書は、アプリ本体と同じ正規化（の Danbooru 形式）を使う."""

    def test_booru_normalize_is_core_implementation(self):
        from core.tag_dictionary import to_booru_tag

        self.assertIs(normalize_tag, to_booru_tag)
        self.assertEqual(normalize_tag("Saber \\(Fate\\)"), "saber_(fate)")
        self.assertEqual(normalize_tag("long\u3000hair"), "long_hair")


class TagFormatTest(unittest.TestCase):
    def test_detect_style(self):
        self.assertTrue(detect_style(["long hair", "1girl", "^_^"]).use_spaces)
        self.assertFalse(detect_style(["long_hair", "blue_eyes", "smile"]).use_spaces)
        self.assertTrue(detect_style([]).use_spaces)
        self.assertTrue(detect_style([r"miku \(cosplay\)"]).escape_parens)

    def test_to_caption_and_back(self):
        spaces = CaptionStyle(use_spaces=True)
        self.assertEqual(to_caption("looking_at_viewer", spaces), "looking at viewer")
        self.assertEqual(to_caption("^_^", spaces), "^_^")
        self.assertEqual(to_caption("long_hair", CaptionStyle(use_spaces=False)), "long_hair")
        self.assertEqual(to_caption("miku_(cosplay)", CaptionStyle(True, True)), r"miku \(cosplay\)")
        self.assertEqual(to_booru(r"Miku \(Cosplay\)"), "miku_(cosplay)")
        self.assertEqual(booru_tags(["Long Hair", "long_hair", "smile"]), ["long_hair", "smile"])

    def test_added_and_common_tags(self):
        # Issue #4: moved out of the AI view (added tags = not in the original caption)
        from types import SimpleNamespace

        from core.ai_assist.tag_format import added_booru_tags, common_keys

        first = SimpleNamespace(original_tags=["Long Hair", "smile"], current_tags=["long hair", "smile", "desk", "chair"])
        second = SimpleNamespace(original_tags=["smile"], current_tags=["smile", "chair", "Desk"])
        self.assertEqual(added_booru_tags(first), ["desk", "chair"])
        self.assertEqual(added_booru_tags(second), ["chair", "desk"])
        self.assertEqual(common_keys([added_booru_tags(first), added_booru_tags(second)]), ["desk", "chair"])
        self.assertEqual(common_keys([booru_tags(first.original_tags), booru_tags(second.original_tags)]), ["smile"])
        self.assertEqual(common_keys([["a", "b"]]), ["a", "b"])
        self.assertEqual(common_keys([]), [])


# ---------------------------------------------------------------- カテゴリ
class CategoryMapTest(TempDirTestCase):
    def test_categories_labels_and_exclusion(self):
        c = make_categories()
        self.assertEqual(c.categories("Looking at viewer"), ["gaze"])
        self.assertEqual(c.categories("unknown_tag"), [])
        self.assertEqual(c.display_categories("smile"), ["表情"])
        self.assertEqual(c.display_categories("looking_at_viewer"), ["gaze"])  # ラベルなしはID
        self.assertEqual(c.display_categories("unknown_tag"), [UNCATEGORIZED])
        self.assertTrue(c.is_excluded("Masterpiece"))
        self.assertNotIn("other", c.all_categories())

    def test_from_config_uses_builtin_sorter_and_always_delete_tags(self):
        manager = ConfigManager(self.tmp / "config.json")
        manager.always_delete_tags = ["best quality"]
        c = CategoryMap.from_config(manager)
        self.assertEqual(c.categories("blonde_hair"), ["face_hair"])
        self.assertEqual(c.categories("holding sword"), ["pose_action"])
        self.assertEqual(c.display_categories("smile"), ["表情・視線"])
        self.assertTrue(c.is_excluded("best_quality"))
        self.assertEqual(c.all_categories(), ["face_hair", "clothing", "pose_action", "expression", "background_scene"])

    def test_from_config_uses_json_dictionary(self):
        dictionary = self.tmp / "dict.json"
        dictionary.write_text(json.dumps({
            "category_order": ["hair", "other"],
            "categories": {"hair": {"label": "髪", "tags": ["twintails"]}, "other": {"tags": []}},
        }), encoding="utf-8")
        manager = ConfigManager(self.tmp / "config.json")
        manager.tag_dictionary_path = str(dictionary)
        c = CategoryMap.from_config(manager)
        self.assertEqual(c.categories("twintails"), ["hair"])
        self.assertEqual(c.display_categories("twintails"), ["髪"])
        self.assertEqual(c.all_categories(), ["hair"])

    def test_from_config_uses_builtin_categories_when_dictionary_is_unreadable(self):
        dictionary = self.tmp / "dict.json"
        dictionary.write_text("{ broken", encoding="utf-8")
        manager = ConfigManager(self.tmp / "config.json")
        manager.tag_dictionary_path = str(dictionary)
        manager.custom_tag_groups = {"clothing": ["my original tag"]}
        with self.assertLogs("core.config_manager", "WARNING"):
            c = CategoryMap.from_config(manager)
        self.assertEqual(c.categories("blonde_hair"), ["face_hair"])
        self.assertEqual(c.categories("my original tag"), [])  # same as the other screens: no user custom dictionary
        self.assertEqual(c.all_categories(), ["face_hair", "clothing", "pose_action", "expression", "background_scene"])

    def test_missing_categories(self):
        c = make_categories()
        self.assertEqual(missing_categories(["classroom", "studying"], c,
                                            focus=["background", "action", "pose", "gaze"]), ["pose", "gaze"])
        self.assertEqual(missing_categories(["x"], CategoryMap(lambda t: "other", [])), [])


# ---------------------------------------------------------------- 検証
class ValidatorTest(unittest.TestCase):
    def ctx(self, **kw):
        return ValidationContext(dictionary=make_dictionary(), catdict=make_categories(), **kw)

    def test_parse_compact(self):
        self.assertEqual(parse_compact('```json\n{"s":[["classroom","h"]],"p":[],"q":[]}\n```')["s"],
                         [["classroom", "h"]])
        self.assertEqual(parse_compact('{"suggested_tags":[{"tag":"desk"}]}')["s"][0]["tag"], "desk")
        with self.assertRaises(CompactParseError):
            parse_compact("情報不足です")

    def test_existing_pending_rejected_meta_and_always_delete_excluded(self):
        data = {"s": [["classroom", "h"], ["highres", "h"], ["masterpiece", "h"], ["desk", "h"]],
                "p": [["chair", "m"], ["book", "m"]], "q": []}
        r = validate(data, self.ctx(existing={"classroom"}, pending={"desk"}, rejected={"chair"}))
        self.assertEqual([c.tag for c in r.candidates], ["book"])

    def test_correction_duplicate_and_dropped(self):
        data = {"s": [["Classroom", "h"], ["classroom", "h"], ["fake_tag_xyz", "h"]],
                "p": [["hand on cheek", "m"]], "q": []}
        r = validate(data, self.ctx())
        self.assertEqual([c.tag for c in r.suggested_tags], ["classroom"])
        self.assertEqual(r.possible_tags[0].tag, "hand_on_own_cheek")
        self.assertIn("補正", r.possible_tags[0].note)
        self.assertTrue(any("fake_tag_xyz" in d for d in r.dropped))

    def test_focus_filters_known_categories_only(self):
        data = {"s": [["smile", "h"], ["desk", "h"], ["talking", "h"]], "p": [], "q": []}
        r = validate(data, self.ctx(focus=["expression"]))
        self.assertEqual([c.tag for c in r.candidates], ["smile", "talking"])  # 未分類は残す
        self.assertEqual(r.candidates[0].categories, ["表情"])

    def test_questions_and_fallback(self):
        data = {"s": [["fake_one", "h"]], "p": [], "q": [
            {"i": "pose", "t": "座っていますか？", "y": ["sitting", "fake"], "n": ["standing"]},
            {"i": "dup", "t": "座っていますか？"},
            {"i": "done", "t": "本を持っていますか？"},
        ]}
        r = validate(data, self.ctx(answered={"本を持っていますか？"}, hints=["desk", "chair"]))
        self.assertEqual(len(r.questions), 1)
        self.assertEqual((r.questions[0].yes_tags, r.questions[0].no_tags), (["sitting"], ["standing"]))
        self.assertTrue(r.fallback_used)
        self.assertEqual([c.tag for c in r.possible_tags], ["desk", "chair"])


# ---------------------------------------------------------------- アシスタント
class PrepareImageTest(TempDirTestCase):
    """AI に送る画像（Issue #9: 16ビットのグレースケールが真っ白にならないこと）."""

    BRIGHT, DARK = 200 * 257, 60 * 257  # 16ビットで 200 / 60 の濃さ

    def pixels(self, path):
        import io

        from PIL import Image

        with Image.open(io.BytesIO(prepare_image(path))) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.mode, "RGB")
            return image.getpixel((10, 10)), image.getpixel((image.width - 10, 10))

    def assert_levels(self, pixels):
        (left, right) = pixels
        for value in left:
            self.assertAlmostEqual(value, 200, delta=3)
        for value in right:
            self.assertAlmostEqual(value, 60, delta=3)

    def half(self, x, bright, dark):
        return bright if x < 50 else dark

    def test_grayscale16_keeps_levels(self):
        path = write_png16(self.tmp / "g16.png", 100, 20, lambda x, y: (self.half(x, self.BRIGHT, self.DARK),))
        self.assert_levels(self.pixels(path))

    def test_other_16bit_png_modes_are_unchanged(self):
        rgb = write_png16(self.tmp / "rgb48.png", 100, 20,
                          lambda x, y: (self.half(x, self.BRIGHT, self.DARK),) * 3, PNG_RGB)
        self.assert_levels(self.pixels(rgb))
        gray_alpha = write_png16(self.tmp / "la16.png", 100, 20,
                                 lambda x, y: (self.half(x, self.BRIGHT, self.DARK), 65535), PNG_GRAY_ALPHA)
        self.assert_levels(self.pixels(gray_alpha))

    def test_resized_to_max_side(self):
        import io

        from PIL import Image

        path = self.tmp / "big.png"
        Image.new("RGB", (1200, 600), (10, 20, 30)).save(path)
        with Image.open(io.BytesIO(prepare_image(path, max_side=512))) as image:
            self.assertEqual(image.size, (512, 256))


class AssistantTest(TempDirTestCase):
    def make(self, replies, **settings):
        config = AISettings(**settings)
        provider = FakeProvider(replies)
        tracker = UsageTracker(self.tmp / "usage.json", config.rpm_limit, config.rpd_limit)
        assistant = Assistant(config, make_dictionary(), make_categories(), provider, tracker, ResponseCache(None))
        return assistant, provider, tracker

    def test_spec_conversation_flow(self):
        a, provider, tracker = self.make([STEP1, STEP2])
        r1 = a.request(AssistRequest(text="教室で勉強している", existing=["1girl"]))
        self.assertEqual([c.tag for c in r1.suggested_tags], ["classroom", "studying"])
        r2 = a.request(AssistRequest(
            text="座っている", existing=["1girl", "classroom", "studying", "desk"], rejected=["book"],
            prior_inputs=["教室で勉強している"], answered=[Answer(question="座っていますか？", answer="はい")],
        ))
        self.assertEqual([c.tag for c in r2.candidates], ["sitting", "chair"])
        user = provider.calls[1][1]
        self.assertIn("REJECTED: book", user)
        self.assertIn("ANSWERED: 座っていますか？=はい", user)
        self.assertIn("CONTEXT: 教室で勉強している", user)
        self.assertEqual(tracker.today()["requests"], 2)

    def test_prompt_is_compact_and_focus_uses_category_ids(self):
        a, _, _ = self.make([])
        user, _ = a.build(AssistRequest(text="笑っている", existing=["1girl", "highres", "classroom"],
                                        focus=["expression", "gaze", "background"]))
        self.assertNotIn("highres", user)
        self.assertNotIn("PENDING", user)
        self.assertIn("FOCUS: expression,gaze,background", user)
        self.assertIn("MISSING: expression,gaze", user)
        self.assertLess(len(a.system), 1500)

    def test_cache_retry_quota_and_image(self):
        a, provider, tracker = self.make([STEP1])
        a.request(AssistRequest(text="教室で勉強している"))
        self.assertTrue(a.request(AssistRequest(text="教室で勉強している")).from_cache)
        self.assertEqual(len(provider.calls), 1)

        a, provider, _ = self.make(["壊れた出力", "まだ壊れている"])
        r = a.request(AssistRequest(text="教室で勉強している"))
        self.assertEqual(len(provider.calls), 2)
        self.assertTrue(r.fallback_used)

        a, provider, _ = self.make([STEP1, STEP1], rpm_limit=1, cache_enabled=False)
        a.request(AssistRequest(text="a"))
        with self.assertRaises(QuotaError):
            a.request(AssistRequest(text="b"))

        a, provider, _ = self.make([STEP1, STEP1], cache_enabled=False)
        a.request(AssistRequest(text="笑っている"))
        a.request(AssistRequest(text="笑っている", image=b"jpeg"))
        self.assertIsNone(provider.calls[0][2])
        self.assertNotIn("IMAGE", provider.calls[0][1])
        self.assertEqual(provider.calls[1][2], b"jpeg")
        self.assertIn("IMAGE: attached", provider.calls[1][1])


# ---------------------------------------------------------------- 設定・移行
class EmptyResponseTest(TempDirTestCase):
    """Issue #11: 空応答の理由を示し、出力上限が原因のときだけ上限を広げて1回再試行する（API は呼ばない）."""

    def setUp(self):
        super().setUp()
        try:
            from google.genai import types
        except ImportError as error:  # pragma: no cover - AI deps are optional
            self.skipTest(f"google-genai is not installed: {error}")
        self.types = types
        from core.ai_assist.llm.gemini import GeminiProvider

        self.provider = GeminiProvider(AISettings(), "test-key")  # no request is sent
        self.calls = []

    def response(self, text=None, finish=None, thoughts=0, out=0, block=None, ratings=None):
        t = self.types
        parts = [t.Part(text=text)] if text else []
        candidates = []
        if finish is not None or text:
            candidates = [t.Candidate(content=t.Content(role="model", parts=parts),
                                      finish_reason=finish, safety_ratings=ratings)]
        return t.GenerateContentResponse(
            candidates=candidates,
            prompt_feedback=t.GenerateContentResponsePromptFeedback(block_reason=block) if block else None,
            usage_metadata=t.GenerateContentResponseUsageMetadata(
                prompt_token_count=120, candidates_token_count=out, thoughts_token_count=thoughts,
                total_token_count=120 + out + thoughts),
        )

    def replies(self, *responses):
        queue = list(responses)

        def generate_content(model, contents, config):
            self.calls.append(config)
            return queue.pop(0)

        self.provider.client.models.generate_content = generate_content

    def test_max_tokens_retries_once_with_larger_limit(self):
        ok = '{"s":[["smile","h"]],"p":[],"q":[]}'
        self.replies(self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=400),
                     self.response(text=ok, finish=self.types.FinishReason.STOP, thoughts=300, out=20))
        with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING") as logs:
            result = self.provider.generate("system", "寝室で両手をついている")
        self.assertEqual(result.text, ok)
        self.assertEqual(result.requests, 2)
        # max_output_tokens (default 1024) first, then retry_max_output_tokens (default 2048)
        self.assertEqual([c.max_output_tokens for c in self.calls], [1024, 2048])
        self.assertEqual(result.usage.input_tokens, 240)
        self.assertEqual(result.usage.output_tokens, 400 + 300 + 20)  # thinking counts as output
        self.assertIn("思考 400", logs.output[0])

    def test_max_tokens_twice_reports_reason_and_usage(self):
        from core.ai_assist.llm.base import EmptyResponseError

        self.replies(self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=400),
                     self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=2048))
        with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
            with self.assertRaises(EmptyResponseError) as caught:
                self.provider.generate("system", "input")
        message = str(caught.exception)
        self.assertIn("出力上限", message)
        self.assertIn("2048", message)
        self.assertIn("思考 2048", message)
        self.assertEqual(caught.exception.requests, 2)
        self.assertEqual(caught.exception.usage.output_tokens, 400 + 2048)

    def test_retry_limit_is_configurable_and_can_be_disabled(self):
        from core.ai_assist.llm.base import EmptyResponseError

        ok = '{"s":[],"p":[],"q":[]}'
        self.provider.config = AISettings(max_output_tokens=500, retry_max_output_tokens=3000)
        self.replies(self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=500),
                     self.response(text=ok, finish=self.types.FinishReason.STOP))
        with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
            self.assertEqual(self.provider.generate("system", "input").requests, 2)
        self.assertEqual([c.max_output_tokens for c in self.calls], [500, 3000])

        for retry_limit in (0, 500, 400):  # 0 or not larger than the first limit -> no retry
            self.calls.clear()
            self.provider.config = AISettings(max_output_tokens=500, retry_max_output_tokens=retry_limit)
            self.replies(self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=500))
            with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
                with self.assertRaises(EmptyResponseError) as caught:
                    self.provider.generate("system", "input")
            self.assertEqual(len(self.calls), 1, retry_limit)
            self.assertEqual(caught.exception.requests, 1)
            self.assertIn("再試行時の最大出力トークン", str(caught.exception))

    def test_safety_stop_is_explained_without_retry(self):
        from core.ai_assist.llm.base import EmptyResponseError

        rating = self.types.SafetyRating(category=self.types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                                         probability=self.types.HarmProbability.HIGH, blocked=True)
        self.replies(self.response(finish=self.types.FinishReason.SAFETY, ratings=[rating]))
        with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
            with self.assertRaises(EmptyResponseError) as caught:
                self.provider.generate("system", "input")
        self.assertIn("安全フィルタ", str(caught.exception))
        self.assertIn("HARM_CATEGORY_HARASSMENT=HIGH", str(caught.exception))
        self.assertEqual(len(self.calls), 1)

    def test_blocked_prompt_is_explained_without_retry(self):
        from core.ai_assist.llm.base import EmptyResponseError

        self.replies(self.response(block=self.types.BlockedReason.SAFETY))
        with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
            with self.assertRaises(EmptyResponseError) as caught:
                self.provider.generate("system", "input")
        self.assertIn("入力がブロックされました（理由: SAFETY", str(caught.exception))
        self.assertEqual(len(self.calls), 1)

    def test_prohibited_content_says_settings_cannot_lift_it(self):
        from core.ai_assist.llm.base import EmptyResponseError

        for response in (self.response(block=self.types.BlockedReason.PROHIBITED_CONTENT),
                         self.response(finish=self.types.FinishReason.PROHIBITED_CONTENT)):
            self.calls.clear()
            self.replies(response)
            with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
                with self.assertRaises(EmptyResponseError) as caught:
                    self.provider.generate("system", "input")
            message = str(caught.exception)
            self.assertIn("利用ポリシー", message)
            self.assertIn("PROHIBITED_CONTENT", message)
            self.assertIn("設定では解除できません", message)
            self.assertIn("OpenAI互換", message)
            self.assertEqual(len(self.calls), 1)  # never retried

    def server_errors(self, *outcomes):
        """outcomes: an HTTP status code (raises errors.ServerError / ClientError) or a response."""
        from google.genai import errors

        queue = list(outcomes)

        def generate_content(model, contents, config):
            self.calls.append(config)
            item = queue.pop(0)
            if isinstance(item, int):
                cls = errors.ServerError if item >= 500 else errors.ClientError
                raise cls(item, {"error": {"code": item, "message": "busy", "status": "UNAVAILABLE"}})
            return item

        self.provider.client.models.generate_content = generate_content

    def test_server_busy_is_retried_with_waits(self):
        ok = '{"s":[],"p":[],"q":[]}'
        self.server_errors(503, 503, self.response(text=ok, finish=self.types.FinishReason.STOP))
        with mock.patch("core.ai_assist.llm.gemini._sleep") as sleep:
            with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
                result = self.provider.generate("system", "input")
        self.assertEqual(result.text, ok)
        self.assertEqual(result.requests, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2.0, 4.0])

    def test_server_busy_gives_up_after_three_sends(self):
        from core.ai_assist.llm.base import ServerBusyError

        for code in (500, 503, 504):
            self.calls.clear()
            self.server_errors(code, code, code)
            with mock.patch("core.ai_assist.llm.gemini._sleep"):
                with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
                    with self.assertRaises(ServerBusyError) as caught:
                        self.provider.generate("system", "input")
            self.assertEqual(len(self.calls), 3, code)
            self.assertEqual(caught.exception.requests, 3)
            self.assertIn("混み合って", str(caught.exception))
            self.assertIn(str(code), str(caught.exception))

    def test_other_errors_are_not_retried(self):
        from core.ai_assist.llm.base import LLMError, RateLimitError, ServerBusyError

        for code, expected in ((501, LLMError), (429, RateLimitError)):
            self.calls.clear()
            self.server_errors(code)
            with mock.patch("core.ai_assist.llm.gemini._sleep") as sleep:
                with self.assertRaises(expected) as caught:
                    self.provider.generate("system", "input")
            self.assertNotIsInstance(caught.exception, ServerBusyError)
            self.assertEqual(len(self.calls), 1, code)
            sleep.assert_not_called()

    def test_server_busy_on_output_limit_retry_keeps_first_usage(self):
        from core.ai_assist.llm.base import ServerBusyError

        self.server_errors(self.response(finish=self.types.FinishReason.MAX_TOKENS, thoughts=400), 503, 503, 503)
        with mock.patch("core.ai_assist.llm.gemini._sleep"):
            with self.assertLogs("core.ai_assist.llm.gemini", level="WARNING"):
                with self.assertRaises(ServerBusyError) as caught:
                    self.provider.generate("system", "input")
        self.assertEqual(caught.exception.requests, 4)
        self.assertEqual(caught.exception.usage.output_tokens, 400)

    def test_usage_tracker_counts_retries_and_failed_calls(self):
        from core.ai_assist.llm.base import EmptyResponseError

        tracker = UsageTracker(self.tmp / "usage.json", rpm=2)
        tracker.check()
        tracker.record(Usage(input_tokens=10, output_tokens=5), requests=2)
        self.assertEqual(tracker.today()["requests"], 2)
        with self.assertRaises(QuotaError):  # the retry used the second slot of the minute
            tracker.check()

        class EmptyProvider(LLMProvider):
            name, model = "fake", "fake-1"

            def generate(self, system, user, image=None):
                raise EmptyResponseError("空", usage=Usage(input_tokens=7, output_tokens=3), requests=2)

        other = UsageTracker(self.tmp / "usage2.json")
        assistant = Assistant(AISettings(cache_enabled=False), make_dictionary(), make_categories(),
                              EmptyProvider(), other)
        with self.assertRaises(EmptyResponseError):
            assistant.request(AssistRequest(text="x"))
        self.assertEqual(other.today(), {"requests": 2, "input_tokens": 7, "output_tokens": 3})

    def test_usage_and_cache_files_are_replaced_atomically(self):
        # レビュー #13 L5: 使用量とキャッシュも、一時ファイルに書いてから置き換える
        from unittest import mock

        usage_path, cache_path = self.tmp / "usage.json", self.tmp / "cache.json"
        tracker = UsageTracker(usage_path)
        tracker.record(Usage(input_tokens=1, output_tokens=1))
        cache = ResponseCache(cache_path)
        cache.put("k", "first")
        saved_usage, saved_cache = usage_path.read_text(encoding="utf-8"), cache_path.read_text(encoding="utf-8")

        # 置き換えに失敗しても、元のファイルはそのまま残り、一時ファイルも残らない
        with mock.patch("core.ai_assist.llm.usage.os.replace", side_effect=OSError("locked")):
            tracker.record(Usage(input_tokens=5, output_tokens=5))
            cache.put("k2", "second")
        self.assertEqual(usage_path.read_text(encoding="utf-8"), saved_usage)
        self.assertEqual(cache_path.read_text(encoding="utf-8"), saved_cache)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["cache.json", "usage.json"])

        # 次の保存では、新しい内容に置き換わる
        tracker.record(None)
        self.assertEqual(UsageTracker(usage_path).today()["requests"], 3)
        cache.put("k3", "third")
        self.assertEqual(ResponseCache(cache_path).get("k2"), "second")

    def test_openai_compatible_reports_finish_reason(self):
        from types import SimpleNamespace

        from core.ai_assist.llm.base import EmptyResponseError
        from core.ai_assist.llm.openai_compat import OpenAICompatProvider

        provider = OpenAICompatProvider(AISettings(provider="openai"), "")
        for reason, expected in (("length", "出力上限 1024"), ("content_filter", "コンテンツフィルタ")):
            reply = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=""), finish_reason=reason)],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=400, total_tokens=410),
            )
            provider.client.chat.completions.create = lambda **kw: reply
            with self.assertRaises(EmptyResponseError) as caught:
                provider.generate("system", "input")
            self.assertIn(expected, str(caught.exception))
            self.assertIn("出力 400", str(caught.exception))


class OutputTokenSettingsTest(unittest.TestCase):
    """Issue #11: 最大出力トークンの既定値 1024、再試行時の上限 2048。古い既定値 400 は1回だけ置き換える."""

    def test_defaults(self):
        settings = AISettings()
        self.assertEqual(settings.max_output_tokens, 1024)
        self.assertEqual(settings.retry_max_output_tokens, 2048)
        self.assertEqual(settings.settings_version, 2)

    def test_old_default_400_is_upgraded_once(self):
        old = {CONFIG_KEY: {"provider": "gemini", "max_output_tokens": 400}}  # saved before version 2
        settings = AISettings.from_config(old)
        self.assertEqual(settings.max_output_tokens, 1024)
        self.assertEqual(settings.retry_max_output_tokens, 2048)
        self.assertEqual(old[CONFIG_KEY]["max_output_tokens"], 400)  # the loaded dict is not modified
        settings.to_config(old)
        self.assertEqual(old[CONFIG_KEY]["settings_version"], 2)

    def test_user_values_are_kept(self):
        custom = {CONFIG_KEY: {"max_output_tokens": 800}}  # old version, but not the old default
        self.assertEqual(AISettings.from_config(custom).max_output_tokens, 800)
        # A user who chose 400 after the upgrade keeps it (saved with settings_version 2).
        chosen = {CONFIG_KEY: {"max_output_tokens": 400, "settings_version": 2}}
        self.assertEqual(AISettings.from_config(chosen).max_output_tokens, 400)
        AISettings(max_output_tokens=400).to_config(chosen)
        self.assertEqual(AISettings.from_config(chosen).max_output_tokens, 400)


class SettingsTest(TempDirTestCase):
    def test_round_trip_in_config_json(self):
        manager = ConfigManager(self.tmp / "config.json")
        settings = AISettings.from_config(manager.config)
        self.assertEqual((settings.provider, settings.gemini_model), ("gemini", "gemini-3.5-flash-lite"))
        settings.provider = "openai"
        settings.focus_single = ["expression"]
        settings.to_config(manager.config)
        manager.save()
        reloaded = AISettings.from_config(ConfigManager(self.tmp / "config.json").config)
        self.assertEqual((reloaded.provider, reloaded.focus_single), ("openai", ["expression"]))
        raw = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        self.assertNotIn("api_key", json.dumps(raw[CONFIG_KEY]))

    def test_broken_settings_fall_back_to_defaults(self):
        with self.assertLogs("core.ai_assist.settings", level="WARNING"):
            self.assertEqual(AISettings.from_config({CONFIG_KEY: {"max_s": "many"}}), AISettings())

    def test_api_key_lookup_order(self):
        with mock.patch("keyring.get_password", return_value="from-keyring"):
            self.assertEqual(get_api_key("gemini"), "from-keyring")
        with mock.patch("keyring.get_password", side_effect=RuntimeError("no backend")), \
                mock.patch.dict(os.environ, {"GEMINI_API_KEY": "from-env"}, clear=False):
            self.assertEqual(get_api_key("gemini"), "from-env")

    def test_prepare_keyring_initializes_the_backend_once_from_a_shallow_stack(self):
        # Issue #25: keyring は最初の呼び出しで使える保存先を探し、失敗した読み込みのエラーとトレースバック
        # （呼び出し元の実行状態を含む）を持ち続ける。画面部品を作る途中で初めて呼ばれると、その部品が
        # 消えなくなるので、起動の最初の浅い場所で、先に 1 回だけ初期化する
        with mock.patch("keyring.get_keyring") as initialize:
            prepare_keyring()
        initialize.assert_called_once_with()

    def test_prepare_keyring_never_raises(self):
        # keyring がない・保存先がない・初期化で例外が出る環境でも、起動は止めない（環境変数で動かす）
        with mock.patch("keyring.get_keyring", side_effect=RuntimeError("no backend")):
            prepare_keyring()
        with mock.patch.dict("sys.modules", {"keyring": None}):
            prepare_keyring()

    def test_keyring_failures_inside_the_library_do_not_keep_the_callers(self):
        # #40: Windows で資格情報がないとき、pywin32-ctypes は例外を自分の変数に入れたまま投げ、keyring が
        # それを捨てる。「例外 → トレースバック → 実行状態 → 例外」の循環が、呼び出し元（画面部品）を持ち続けた
        def raise_error():
            exception = OSError("Element not found")   # pywin32-ctypes の ErrorWhen._raise_error と同じ形
            raise exception

        def library_call(*_args):
            try:
                raise_error()
            except OSError:
                return None   # keyring は「見つからない」を None にする

        with mock.patch("keyring.get_password", side_effect=library_call):
            self.assertTrue(caller_is_released_without_gc(lambda: get_api_key("gemini")))
        with mock.patch("keyring.set_password", side_effect=library_call):
            self.assertTrue(caller_is_released_without_gc(lambda: set_api_key("gemini", "secret")))
        with mock.patch("keyring.delete_password", side_effect=library_call):
            self.assertTrue(caller_is_released_without_gc(lambda: set_api_key("gemini", "")))

    def test_keyring_errors_still_reach_the_caller(self):
        # 別スレッドで呼んでも、保存できないときの例外は、今までどおり呼び出し元に届く
        def locked(*_args):
            raise RuntimeError("locked")   # 実際の keyring と同じく、毎回新しい例外を作る

        with mock.patch("keyring.set_password", side_effect=locked):
            with self.assertRaisesRegex(RuntimeError, "locked"):
                set_api_key("openai", "secret")

            def save_and_ignore():
                try:
                    set_api_key("openai", "secret")
                except RuntimeError:
                    pass
            self.assertTrue(caller_is_released_without_gc(save_and_ignore))

    def test_set_api_key_empty_deletes(self):
        with mock.patch("keyring.delete_password") as delete, mock.patch("keyring.set_password") as store:
            set_api_key("openai", "")
            set_api_key("openai", "secret")
        delete.assert_called_once()
        store.assert_called_once_with("LoRA-TagHelper", "openai", "secret")

    def test_migrate_legacy_ai_check_settings(self):
        config = {"ai_base_url": "http://localhost:1234/v1/", "ai_model": "qwen", "ai_api_key": "sk-old"}
        with mock.patch("core.ai_assist.settings.get_api_key", return_value=""), \
                mock.patch("core.ai_assist.settings.set_api_key") as store:
            messages = migrate_legacy_settings(config)
        store.assert_called_once_with("openai", "sk-old")
        self.assertEqual(len(messages), 2)
        self.assertFalse(any(k in config for k in ("ai_api_key", "ai_base_url", "ai_model")))
        migrated = AISettings.from_config(config)
        self.assertEqual((migrated.provider, migrated.openai_base_url, migrated.openai_model),
                         ("openai", "http://localhost:1234/v1", "qwen"))
        self.assertEqual(migrate_legacy_settings(config), [])  # 2回目は何もしない

    def test_migration_keeps_plaintext_key_if_keyring_fails(self):
        config = {"ai_api_key": "sk-old", CONFIG_KEY: {"provider": "gemini"}}
        with mock.patch("core.ai_assist.settings.get_api_key", return_value=""), \
                mock.patch("core.ai_assist.settings.set_api_key", side_effect=RuntimeError("locked")), \
                self.assertLogs("core.ai_assist.settings", level="WARNING"):
            messages = migrate_legacy_settings(config)
        self.assertEqual(config["ai_api_key"], "sk-old")
        self.assertEqual(AISettings.from_config(config).provider, "gemini")  # 既存設定は上書きしない
        self.assertIn("移せませんでした", messages[0])


# ---------------------------------------------------------------- 会話状態・サービス
class SessionStoreTest(TempDirTestCase):
    def test_save_load_and_no_folder_when_unused(self):
        store = SessionStore(self.tmp)
        store.session("1.png")
        store.save()
        self.assertFalse((self.tmp / STATE_DIR_NAME).exists())
        session = store.session("1.png")
        session.add_rejected("chair")
        session.answered.append(Answer(question="Q", answer="はい"))
        session.inputs.append("教室")
        store.save()
        reloaded = SessionStore(self.tmp)
        reloaded.load()
        self.assertEqual(reloaded.session("1.png").rejected, ["chair"])
        self.assertEqual(reloaded.session("1.png").inputs, ["教室"])
        self.assertTrue(ImageSession().is_empty)

    def test_broken_state_file_is_ignored(self):
        (self.tmp / STATE_DIR_NAME).mkdir()
        (self.tmp / STATE_DIR_NAME / "state.json").write_text("{broken", encoding="utf-8")
        store = SessionStore(self.tmp)
        with self.assertLogs("core.ai_assist.session_store", level="WARNING"):
            store.load()
        self.assertEqual(store.sessions, {})


class ServiceTest(TempDirTestCase):
    def test_dictionary_settings_and_assistant(self):
        csv_path = self.tmp / "tags.csv"
        csv_path.write_text("\n".join(f"{t},{tr}" for t, tr in DICT_ROWS), encoding="utf-8")
        manager = ConfigManager(self.tmp / "config.json")
        manager.autocomplete_csv_path = str(csv_path)
        service = AIAssistService(manager, data_dir=self.tmp)
        with self.assertRaises(RuntimeError):
            service.assistant()
        progress = []
        self.assertEqual(service.load_dictionary(lambda *args: progress.append(args)), len(DICT_ROWS))
        self.assertTrue(service.dictionary_is_current())
        self.assertEqual([p[0] for p in progress], ["タグ辞書を読み込み中", "逆引き索引を作成中"])

        settings = AISettings(provider="openai", rpm_limit=3)
        service.save_settings(settings)
        self.assertEqual(service.tracker.rpm, 3)
        self.assertEqual(AISettings.from_config(ConfigManager(self.tmp / "config.json").config).provider, "openai")
        with mock.patch("core.ai_assist.llm.get_api_key", return_value=""):  # 実際の資格情報は読まない
            self.assertEqual(service.assistant().provider.name, "openai")

        manager.autocomplete_csv_path = str(self.tmp / "other.csv")
        self.assertFalse(service.dictionary_is_current())
        with self.assertRaises(FileNotFoundError):
            service.load_dictionary()

    def test_gemini_without_key_raises(self):
        manager = ConfigManager(self.tmp / "config.json")
        service = AIAssistService(manager, data_dir=self.tmp)
        service.dictionary = make_dictionary()
        with mock.patch("core.ai_assist.llm.get_api_key", return_value=""):
            with self.assertRaises(Exception) as context:
                service.assistant()
        self.assertIn("APIキー", str(context.exception))


if __name__ == "__main__":
    unittest.main()
