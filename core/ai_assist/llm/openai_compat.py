"""OpenAI互換API（OpenAI / OpenRouter / LM Studio / Ollama / vLLM / Text Generation WebUI）."""
from __future__ import annotations

import base64

import openai
from openai import OpenAI

from ..settings import AISettings
from ..models import Usage
from .base import EmptyResponseError, LLMError, LLMProvider, LLMResult, RateLimitError
from core.i18n import tr


def list_openai_models(base_url: str, api_key: str, timeout: int) -> list[str]:
    client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=max(1, timeout), max_retries=1)
    return [model.id for model in client.models.list() if model.id]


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

    def generate(self, system: str, user: str, image: bytes | None = None, schema: dict | None = None) -> LLMResult:
        # JSON モードは形を指定できないので、schema は使わない（指示文で形を伝える）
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
                raise LLMError(tr("リクエストが拒否されました（モデル名・画像対応を確認してください）"))
            self._json_mode = False  # JSONモード非対応サーバー: 以後は指定しない
            resp = self._call(messages)
        text = (resp.choices[0].message.content or "") if resp.choices else ""
        u = resp.usage
        usage = Usage(
            input_tokens=getattr(u, "prompt_tokens", 0) or 0,
            output_tokens=getattr(u, "completion_tokens", 0) or 0,
            total_tokens=getattr(u, "total_tokens", 0) or 0,
        )
        if not text.strip():
            raise EmptyResponseError(self._explain_empty(resp, usage), usage=usage)
        return LLMResult(text, usage)

    def _explain_empty(self, resp, usage: Usage) -> str:
        """本文が空だった理由（Issue #11）。終了理由と使ったトークン数を示す."""
        tokens = tr("[入力 {input_tokens}・出力 {output_tokens} トークン]", input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
        if not resp.choices:
            return tr("応答が空でした（候補が含まれていません）。{tokens}", tokens=tokens)
        reason = resp.choices[0].finish_reason or tr("不明")
        if reason == "length":
            return (tr("応答が空でした（出力上限 {max_output_tokens} トークンに達しました。思考するモデルでは、思考で上限を使い切ることがあります。設定の「最大出力トークン」を増やしてください）。{tokens}", max_output_tokens=self.config.max_output_tokens, tokens=tokens))
        if reason == "content_filter":
            return tr("応答が空でした（コンテンツフィルタで止められました。入力文を言い換えてください）。{tokens}", tokens=tokens)
        return tr("応答が空でした（終了理由: {reason}）。{tokens}", reason=reason, tokens=tokens)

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
            raise RateLimitError(tr("レート上限に達しました。しばらく待ってから再送してください")) from e
        except openai.BadRequestError:
            raise
        except openai.APIConnectionError as e:
            raise LLMError(tr("接続できません: {openai_base_url}", openai_base_url=self.config.openai_base_url)) from e
        except openai.APIError as e:
            raise LLMError(tr("APIエラー: {error}", error=e)) from e
