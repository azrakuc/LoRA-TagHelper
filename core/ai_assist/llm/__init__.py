from __future__ import annotations

from ..settings import AISettings, get_api_key
from .base import LLMError, LLMProvider
from core.i18n import tr


def create_provider(settings: AISettings) -> LLMProvider:
    if settings.provider == "gemini":
        from .gemini import GeminiProvider

        key = get_api_key("gemini")
        if not key:
            raise LLMError(tr("Gemini APIキーが未設定です（設定画面 または 環境変数 GEMINI_API_KEY）"))
        return GeminiProvider(settings, key)
    from .openai_compat import OpenAICompatProvider

    return OpenAICompatProvider(settings, get_api_key("openai"))


__all__ = ["LLMError", "LLMProvider", "create_provider"]
