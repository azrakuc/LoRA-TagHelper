"""AI のモデル名の一覧を取得する（list_models と、設定画面の「一覧を取得」）のテスト。通信はしない。"""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import TempDirTestCase

try:
    import PySide6  # noqa: F401
    from google import genai  # noqa: F401
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

if HAS_DEPS:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    APP = QApplication.instance() or QApplication([])

    from core.ai_assist import AISettings
    from core.ai_assist.llm import LLMError, gemini, list_models, openai_compat
    from ui.views import ai_assist_settings


def _client(models):
    """models.list() が models を返す接続先の代わり。"""
    return lambda **_kwargs: SimpleNamespace(models=SimpleNamespace(list=lambda: list(models)))


@unittest.skipUnless(HAS_DEPS, "PySide6 or google-genai is not installed")
class ListModelsTest(unittest.TestCase):
    def test_gemini_lists_only_text_generation_models(self):
        models = [
            SimpleNamespace(name="models/gemini-b", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/embedding", supported_actions=["embedContent"]),
            SimpleNamespace(name="models/gemini-a", supported_actions=["countTokens", "generateContent"]),
            SimpleNamespace(name="models/unknown", supported_actions=None),
        ]
        with mock.patch.object(gemini.genai, "Client", _client(models)):
            self.assertEqual(list_models("gemini", "key"), ["gemini-a", "gemini-b"])

    def test_openai_compatible_lists_all_ids(self):
        models = [SimpleNamespace(id="m2"), SimpleNamespace(id="m1"), SimpleNamespace(id="m2")]
        with mock.patch.object(openai_compat, "OpenAI", _client(models)):
            self.assertEqual(list_models("openai", "", "http://localhost/v1"), ["m1", "m2"])

    def test_missing_key_or_url_is_reported_without_a_request(self):
        with self.assertRaises(LLMError):
            list_models("gemini", "")
        with self.assertRaises(LLMError):
            list_models("openai", "key", "")

    def test_library_errors_become_llm_errors(self):
        def fail(**_kwargs):
            raise RuntimeError("offline")

        with mock.patch.object(openai_compat, "OpenAI", fail):
            with self.assertRaisesRegex(LLMError, "offline"):
                list_models("openai", "", "http://localhost/v1")


@unittest.skipUnless(HAS_DEPS, "PySide6 or google-genai is not installed")
class ModelFieldTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        with mock.patch.object(ai_assist_settings, "get_api_key", return_value=""):
            self.widget = ai_assist_settings.AIAssistSettingsWidget()
            self.widget.load(AISettings(gemini_model="my-model", openai_model=""))
        self.addCleanup(setattr, self, "widget", None)

    def fetch(self, button, result):
        calls = []

        def fake(*args):
            calls.append(args)
            if isinstance(result, str):
                raise LLMError(result)
            return list(result)

        with mock.patch("core.ai_assist.llm.list_models", fake):
            button.click()
        return calls

    def test_fetched_names_can_be_chosen_and_the_typed_name_stays(self):
        self.widget.gemini_key.setText(" k ")
        calls = self.fetch(self.widget.btn_gemini_models, ["a", "b"])
        self.assertEqual(calls[0][:3], ("gemini", "k", ""))
        combo = self.widget.gemini_model
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["a", "b"])
        self.assertEqual(self.widget.settings().gemini_model, "my-model")
        combo.setCurrentIndex(1)
        self.assertEqual(self.widget.settings().gemini_model, "b")

    def test_openai_uses_the_entered_url_and_keeps_an_empty_name(self):
        self.widget.openai_url.setText("http://host/v1/")
        calls = self.fetch(self.widget.btn_openai_models, ["m"])
        self.assertEqual(calls[0][:3], ("openai", "", "http://host/v1"))
        self.assertEqual(self.widget.settings().openai_model, "")

    def test_failure_is_shown_and_the_field_is_unchanged(self):
        self.fetch(self.widget.btn_gemini_models, "no key")
        self.assertEqual(self.widget.lbl_models.text(), "no key")
        self.assertEqual(self.widget.gemini_model.text(), "my-model")


if __name__ == "__main__":
    unittest.main()
