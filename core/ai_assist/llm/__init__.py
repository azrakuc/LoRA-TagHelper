from __future__ import annotations

from typing import List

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


def list_models(provider: str, api_key: str, base_url: str = "", timeout: int = 90) -> List[str]:
    """接続先から、使えるモデル名の一覧を取る（名前順）。取れなければ LLMError。

    Gemini は文章の生成（generateContent）に対応したモデルだけ。OpenAI 互換は一覧のすべて。
    """
    if provider == "gemini" and not api_key:
        raise LLMError(tr("Gemini APIキーが未設定です（設定画面 または 環境変数 GEMINI_API_KEY）"))
    if provider != "gemini" and not base_url:
        raise LLMError(tr("Base URL が未入力です"))
    try:
        if provider == "gemini":
            from .gemini import list_gemini_models

            names = list_gemini_models(api_key, timeout)
        else:
            from .openai_compat import list_openai_models

            names = list_openai_models(base_url, api_key, timeout)
    except Exception as error:  # noqa: BLE001 - 通信・認証など、ライブラリの例外はまとめて画面に出す
        raise LLMError(tr("モデルの一覧を取得できませんでした: {error}", error=error)) from error
    return sorted(set(names))


__all__ = ["LLMError", "LLMProvider", "create_provider", "list_models"]
