"""OpenAI互換API（OpenAI / OpenRouter / LM Studio / Ollama / vLLM / Text Generation WebUI）."""
from __future__ import annotations

import base64

import openai
from openai import OpenAI

from ..settings import AISettings
from ..models import Usage
from .base import LLMError, LLMProvider, LLMResult, RateLimitError


class OpenAICompatProvider(LLMProvider):
    name = "openai"

    def __init__(self, config: AISettings, api_key: str) -> None:
        self.config = config
        self.model = config.openai_model
        self.supports_image = config.openai_vision
        self.client = OpenAI(
            base_url=config.openai_base_url, api_key=api_key or "not-needed",
            timeout=max(1, config.request_timeout), max_retries=1,
        )
        self._json_mode = config.openai_json_mode

    def generate(self, system: str, user: str, image: bytes | None = None) -> LLMResult:
        if image is not None:
            b64 = base64.b64encode(image).decode("ascii")
            content: object = [
                {"type": "text", "text": user},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ]
        else:
            content = user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        try:
            resp = self._call(messages)
        except openai.BadRequestError:
            if not self._json_mode:
                raise LLMError("リクエストが拒否されました（モデル名・画像対応を確認してください）")
            self._json_mode = False  # JSONモード非対応サーバー: 以後は指定しない
            resp = self._call(messages)
        text = (resp.choices[0].message.content or "") if resp.choices else ""
        if not text.strip():
            raise LLMError("応答が空でした")
        u = resp.usage
        usage = Usage(
            input_tokens=getattr(u, "prompt_tokens", 0) or 0,
            output_tokens=getattr(u, "completion_tokens", 0) or 0,
            total_tokens=getattr(u, "total_tokens", 0) or 0,
        )
        return LLMResult(text, usage)

    def _call(self, messages: list):
        kw: dict = dict(
            model=self.model,
            messages=messages,
            temperature=self.config.temperature,
            max_tokens=self.config.max_output_tokens,
        )
        if self._json_mode:
            kw["response_format"] = {"type": "json_object"}
        try:
            return self.client.chat.completions.create(**kw)
        except openai.RateLimitError as e:
            raise RateLimitError("レート上限に達しました。しばらく待ってから再送してください") from e
        except openai.BadRequestError:
            raise
        except openai.APIConnectionError as e:
            raise LLMError(f"接続できません: {self.config.openai_base_url}") from e
        except openai.APIError as e:
            raise LLMError(f"APIエラー: {e}") from e
