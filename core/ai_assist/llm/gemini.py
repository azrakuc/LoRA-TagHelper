from __future__ import annotations

from google import genai
from google.genai import errors, types

from ..settings import AISettings
from ..models import Usage
from .base import COMPACT_SCHEMA, LLMError, LLMProvider, LLMResult, RateLimitError


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, config: AISettings, api_key: str) -> None:
        self.config = config
        self.model = config.gemini_model
        self.supports_image = True
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=max(1, config.request_timeout) * 1000),  # ミリ秒
        )
        self._use_schema = True

    def _gen_config(self, system: str, image: bool) -> types.GenerateContentConfig:
        kw: dict = dict(
            system_instruction=system,
            temperature=self.config.temperature,
            max_output_tokens=self.config.max_output_tokens,
            response_mime_type="application/json",
        )
        if self._use_schema:
            kw["response_json_schema"] = COMPACT_SCHEMA
        level = self.config.gemini_thinking_level.strip().upper()
        if level:
            kw["thinking_config"] = types.ThinkingConfig(thinking_level=level)
        if image:
            kw["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_LOW
        return types.GenerateContentConfig(**kw)

    def generate(self, system: str, user: str, image: bytes | None = None) -> LLMResult:
        contents: list = []
        if image is not None:
            contents.append(types.Part.from_bytes(data=image, mime_type="image/jpeg"))
        contents.append(user)
        try:
            try:
                resp = self._call(system, contents, image is not None)
            except errors.ClientError:
                if not self._use_schema:
                    raise
                # スキーマ非対応モデル等: スキーマ無しJSONモードで1回だけ再試行
                self._use_schema = False
                resp = self._call(system, contents, image is not None)
        except errors.ClientError as e:
            raise LLMError(f"Gemini APIエラー（モデル名・APIキー・設定を確認）: {e}") from e
        text = resp.text or ""
        if not text.strip():
            raise LLMError("Geminiの応答が空でした（出力上限・安全フィルタの可能性）")
        um = resp.usage_metadata
        usage = Usage(
            input_tokens=(um.prompt_token_count or 0) if um else 0,
            output_tokens=((um.candidates_token_count or 0) + (um.thoughts_token_count or 0)) if um else 0,
            total_tokens=(um.total_token_count or 0) if um else 0,
        )
        return LLMResult(text, usage)

    def _call(self, system: str, contents: list, image: bool):
        try:
            return self.client.models.generate_content(
                model=self.model, contents=contents, config=self._gen_config(system, image)
            )
        except errors.ClientError as e:
            if getattr(e, "code", None) == 429:
                raise RateLimitError("Geminiのレート上限に達しました。しばらく待ってから再送してください") from e
            if getattr(e, "code", None) == 400:
                raise
            raise LLMError(f"Gemini APIエラー: {e}") from e
        except errors.APIError as e:
            raise LLMError(f"Gemini APIエラー: {e}") from e
