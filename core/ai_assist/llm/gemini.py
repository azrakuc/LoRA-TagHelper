from __future__ import annotations

import logging
import time

from google import genai
from google.genai import errors, types

from ..settings import AISettings
from ..models import Usage
from .base import (
    COMPACT_SCHEMA, EmptyResponseError, LLMError, LLMProvider, LLMResult, RateLimitError, ServerBusyError,
)
from core.i18n import N_, tr

logger = logging.getLogger(__name__)

# 安全フィルタなどで止まったことを示す終了理由
_FILTER_FINISH_REASONS = {
    "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE",
    "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION",
}
# Google の利用ポリシーによる拒否（安全フィルタの設定では緩められない）
_POLICY_REASONS = {"PROHIBITED_CONTENT", "IMAGE_PROHIBITED_CONTENT"}
_POLICY_HINT = N_(
    "この拒否は Google の利用ポリシーによるもので、アプリの設定では解除できません。"
    "画像を添付していた場合は画像を外す、入力文を変える、"
    "または接続先を「OpenAI互換」（ローカルのモデルなど）に切り替えて試してください。"
)

# サーバーの混雑など、時間をおけば通ることが多いエラー（Issue #11）。間隔を空けて最大2回まで再送する
_SERVER_BUSY_CODES = {500, 503, 504}
_SERVER_RETRY_DELAYS = (2.0, 4.0)  # 秒
_sleep = time.sleep  # テストで差し替える


def _name(value) -> str:
    """列挙型・文字列・None を表示用の名前にする."""
    if value is None:
        return ""
    return getattr(value, "name", None) or str(value)


def _usage(resp) -> tuple[Usage, int]:
    """(使用量, 思考トークン数)。出力トークンには思考のトークンを含める（課金と上限の対象のため）."""
    um = getattr(resp, "usage_metadata", None)
    if not um:
        return Usage(), 0
    thoughts = um.thoughts_token_count or 0
    usage = Usage(
        input_tokens=um.prompt_token_count or 0,
        output_tokens=(um.candidates_token_count or 0) + thoughts,
        total_tokens=um.total_token_count or 0,
    )
    return usage, thoughts


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        total_tokens=a.total_tokens + b.total_tokens,
    )


def explain_empty_response(resp, max_output_tokens: int) -> tuple[str, bool]:
    """本文が空だった応答の理由を説明する（Issue #11）。戻り値は (説明, 出力上限が原因か)。

    入力のブロック、終了理由（出力上限・安全フィルタなど）、安全フィルタの判定、
    使ったトークン数（思考を含む）を、利用者と開発者が原因を判別できる形で並べる。
    """
    usage, thoughts = _usage(resp)
    tokens = (tr("入力 {input_tokens}・出力 {output_tokens}・思考 {thoughts} トークン", input_tokens=usage.input_tokens, output_tokens=usage.output_tokens - thoughts, thoughts=thoughts))
    feedback = getattr(resp, "prompt_feedback", None)
    block = _name(getattr(feedback, "block_reason", None)) if feedback else ""
    if block and block != "BLOCKED_REASON_UNSPECIFIED":
        detail = getattr(feedback, "block_reason_message", None) or ""
        if block in _POLICY_REASONS:
            return (tr("Google の利用ポリシーにより、入力が受け付けられませんでした（理由: {block}{detail}）。{hint}[{tokens}]", block=block, detail=tr('、') + detail if detail else '', hint=tr(_POLICY_HINT), tokens=tokens)), False
        return (tr("入力がブロックされました（理由: {block}{detail}）。入力文や画像を変えて試してください。[{tokens}]", block=block, detail=tr('、') + detail if detail else '', tokens=tokens)), False

    candidates = getattr(resp, "candidates", None) or []
    if not candidates:
        return tr("応答に候補が含まれていませんでした。[{tokens}]", tokens=tokens), False
    candidate = candidates[0]
    reason = _name(getattr(candidate, "finish_reason", None)) or tr("不明")
    if reason == "MAX_TOKENS":
        hint = tr("思考で上限を使い切った可能性があります。") if thoughts else ""
        return (tr("出力上限（{max_output_tokens} トークン）に達し、本文が空でした。{hint}設定の「最大出力トークン」「再試行時の最大出力トークン」を増やすか、思考レベルを下げてください。[{tokens}]", max_output_tokens=max_output_tokens, hint=hint, tokens=tokens)), True
    if reason in _POLICY_REASONS:
        return (tr("Google の利用ポリシーにより、出力が止められました（終了理由: {reason}）。{hint}[{tokens}]", reason=reason, hint=tr(_POLICY_HINT), tokens=tokens)), False
    if reason in _FILTER_FINISH_REASONS:
        flagged = [
            f"{_name(r.category)}={_name(r.probability)}"
            for r in (getattr(candidate, "safety_ratings", None) or [])
            if getattr(r, "blocked", False) or _name(getattr(r, "probability", None)) in ("MEDIUM", "HIGH")
        ]
        detail = tr("、判定: {flagged}", flagged=', '.join(flagged)) if flagged else ""
        return (tr("安全フィルタなどで出力が止められました（終了理由: {reason}{detail}）。入力文を言い換えて試してください。[{tokens}]", reason=reason, detail=detail, tokens=tokens)), False
    message = getattr(candidate, "finish_message", None) or ""
    return (tr("応答が空でした（終了理由: {reason}{detail}）。[{tokens}]", reason=reason, detail=tr('、') + message if message else '', tokens=tokens)), False


def list_gemini_models(api_key: str, timeout: int) -> list[str]:
    """文章の生成に使えるモデルの名前（先頭の models/ は除く）。"""
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=max(1, timeout) * 1000))
    return [
        model.name.removeprefix("models/") for model in client.models.list()
        if model.name and "generateContent" in (model.supported_actions or [])
    ]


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
        self._requests = 0

    def _gen_config(self, system: str, image: bool, max_output_tokens: int | None = None,
                    schema: dict | None = None) -> types.GenerateContentConfig:
        kw: dict = dict(
            system_instruction=system,
            temperature=self.config.temperature,
            max_output_tokens=max_output_tokens or self.config.max_output_tokens,
            response_mime_type="application/json",
        )
        if self._use_schema:
            kw["response_json_schema"] = schema or COMPACT_SCHEMA
        level = self.config.gemini_thinking_level.strip().upper()
        if level:
            kw["thinking_config"] = types.ThinkingConfig(thinking_level=level)
        if image:
            kw["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_LOW
        return types.GenerateContentConfig(**kw)

    def generate(self, system: str, user: str, image: bytes | None = None, schema: dict | None = None) -> LLMResult:
        contents: list = []
        if image is not None:
            contents.append(types.Part.from_bytes(data=image, mime_type="image/jpeg"))
        contents.append(user)
        has_image = image is not None
        self._requests = 0  # この問い合わせで API を呼んだ回数（_call が数える）
        self._schema = schema
        try:
            try:
                resp = self._call(system, contents, has_image)
            except errors.ClientError:
                if not self._use_schema:
                    raise
                # スキーマ非対応モデル等: スキーマ無しJSONモードで1回だけ再試行
                self._use_schema = False
                resp = self._call(system, contents, has_image)
        except errors.ClientError as e:
            raise LLMError(tr("Gemini APIエラー（モデル名・APIキー・設定を確認）: {error}", error=e)) from e

        usage, _ = _usage(resp)
        requests = self._requests
        limit = self.config.max_output_tokens
        text = resp.text or ""
        if not text.strip():
            explanation, hit_limit = explain_empty_response(resp, limit)
            logger.warning("Geminiの応答が空でした: %s", explanation)
            # 出力上限で本文が空になった場合だけ、設定の「再試行時の最大出力トークン」で1回だけ再試行する
            # （Gemini では思考のトークンも出力上限に含まれる）。設定が0か最大出力トークン以下なら再試行しない
            retry_limit = self.config.retry_max_output_tokens
            if not hit_limit or retry_limit <= limit:
                raise EmptyResponseError(tr("Geminiの応答が空でした。{explanation}", explanation=explanation), usage=usage, requests=requests)
            limit = retry_limit
            try:
                resp = self._call(system, contents, has_image, max_output_tokens=limit)
            except errors.ClientError as e:
                raise LLMError(tr("Gemini APIエラー（モデル名・APIキー・設定を確認）: {error}", error=e)) from e
            except ServerBusyError as e:
                e.usage = usage  # 1回目の応答で使った分も使用量に数える
                raise
            requests = self._requests
            retry_usage, _ = _usage(resp)
            usage = _add(usage, retry_usage)
            text = resp.text or ""
            if not text.strip():
                explanation, _ = explain_empty_response(resp, limit)
                logger.warning("Geminiの応答が空でした（上限 %d で再試行後）: %s", limit, explanation)
                raise EmptyResponseError(
                    tr("Geminiの応答が空でした（出力上限を {limit} トークンに広げて再試行しても空）。{explanation}", limit=limit, explanation=explanation),
                    usage=usage, requests=requests,
                )
            logger.info("出力上限を %d トークンに広げて再試行し、応答を得ました", limit)
        return LLMResult(text, usage, requests=requests)

    def _call(self, system: str, contents: list, image: bool, max_output_tokens: int | None = None):
        """API を1回呼ぶ。サーバーの混雑（503 など）のときだけ、間隔を空けて最大2回まで再送する."""
        config = self._gen_config(system, image, max_output_tokens, getattr(self, "_schema", None))
        attempts = len(_SERVER_RETRY_DELAYS) + 1
        for attempt in range(1, attempts + 1):
            self._requests += 1
            try:
                return self.client.models.generate_content(model=self.model, contents=contents, config=config)
            except errors.ClientError as e:
                if getattr(e, "code", None) == 429:
                    raise RateLimitError(tr("Geminiのレート上限に達しました。しばらく待ってから再送してください")) from e
                if getattr(e, "code", None) == 400:
                    raise
                raise LLMError(tr("Gemini APIエラー: {error}", error=e)) from e
            except errors.ServerError as e:
                code = getattr(e, "code", None)
                if code not in _SERVER_BUSY_CODES:
                    raise LLMError(tr("Gemini APIエラー: {error}", error=e)) from e
                if attempt == attempts:
                    logger.warning("Gemini のサーバーエラーが続きました（%d回送信）: %s", attempts, e)
                    raise ServerBusyError(
                        tr("Gemini のサーバーが混み合っていて応答できませんでした（エラー {code}、{attempts}回送信）。Google 側の一時的な混雑です。少し待ってから再送するか、設定で別のモデルを選んでください。", code=code, attempts=attempts),
                        requests=self._requests,
                    ) from e
                delay = _SERVER_RETRY_DELAYS[attempt - 1]
                logger.warning("Gemini のサーバーが混み合っています（エラー %s）。%.0f 秒後に再送します（%d/%d）",
                               code, delay, attempt, attempts - 1)
                _sleep(delay)
            except errors.APIError as e:
                raise LLMError(tr("Gemini APIエラー: {error}", error=e)) from e
