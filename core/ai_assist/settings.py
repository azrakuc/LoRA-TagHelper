"""AIタグ補完の設定.

設定値は LoRA-TagHelper の config.json の "ai_assist" に保存する。
APIキーは config.json には書かず、Windows 資格情報マネージャー（keyring）または環境変数から読む。
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, Field
from core.i18n import tr

logger = logging.getLogger(__name__)

CONFIG_KEY = "ai_assist"
KEYRING_SERVICE = "LoRA-TagHelper"
ENV_KEYS = {"gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "openai": ("OPENAI_API_KEY",),
            "google_translate": ("GOOGLE_TRANSLATE_API_KEY",)}
PROVIDERS = ("gemini", "openai")

# 廃止した「AIチェック」の設定キー（OpenAI 互換・平文のAPIキー）
LEGACY_KEYS = ("ai_api_key", "ai_base_url", "ai_model")


DEFAULT_MAX_OUTPUT_TOKENS = 1024
DEFAULT_RETRY_MAX_OUTPUT_TOKENS = 2048
LEGACY_DEFAULT_MAX_OUTPUT_TOKENS = 400  # 版1までの既定値
SETTINGS_VERSION = 2


def _upgrade(raw: dict[str, Any]) -> dict[str, Any]:
    """古い版で保存された設定を、今の版に合わせる（元の dict は変えない）.

    版1（settings_version なし）: 最大出力トークンが古い既定値（400）のままなら、新しい既定値に置き換える。
    利用者が400以外に変えていた場合は、その値を残す。版2以降で保存された値は、400でもそのまま使う。
    """
    data = dict(raw)
    if int(data.get("settings_version", 1) or 1) < 2:
        if data.get("max_output_tokens") == LEGACY_DEFAULT_MAX_OUTPUT_TOKENS:
            data["max_output_tokens"] = DEFAULT_MAX_OUTPUT_TOKENS
        data["settings_version"] = SETTINGS_VERSION
    return data


class AISettings(BaseModel):
    provider: str = "gemini"  # gemini | openai
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_thinking_level: str = "minimal"  # 空文字なら送らない
    openai_base_url: str = "http://localhost:11434/v1"
    openai_model: str = "gemma3"
    openai_json_mode: bool = True
    openai_vision: bool = False

    temperature: float = 0.2
    request_timeout: int = 90  # 秒。終了時に応答を待つため、無期限にはしない
    # Gemini では思考に使うトークンも含む。400 では思考で使い切って本文が空になることがあった（Issue #11）
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    # 出力上限で本文が空だったときに、1回だけ再試行するときの最大出力トークン。
    # 0（または max_output_tokens 以下）なら再試行しない
    retry_max_output_tokens: int = DEFAULT_RETRY_MAX_OUTPUT_TOKENS
    rpm_limit: int = 10  # 0 = 無制限。無料枠の実際の値は AI Studio で確認して設定
    rpd_limit: int = 0
    cache_enabled: bool = True

    max_existing_in_prompt: int = 60
    max_hints: int = 15
    max_s: int = 8
    max_p: int = 8
    max_q: int = 2
    image_max_side: int = 512

    focus_batch: list[str] = Field(default_factory=list)  # 複数選択時の対象カテゴリID
    focus_single: list[str] = Field(default_factory=list)  # 1枚ずつの対象カテゴリID

    # 設定の版。古い既定値を新しい既定値に置き換える処理を、1回だけ行うために使う
    settings_version: int = SETTINGS_VERSION

    @property
    def model_name(self) -> str:
        return self.gemini_model if self.provider == "gemini" else self.openai_model

    @property
    def supports_image(self) -> bool:
        return self.provider == "gemini" or self.openai_vision

    # ---- config.json との変換 ----
    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "AISettings":
        raw = config.get(CONFIG_KEY)
        if isinstance(raw, dict):
            try:
                return cls.model_validate(_upgrade(raw))
            except ValueError:
                logger.warning("AIタグ補完の設定を読み込めませんでした。既定値を使います")
        return cls()

    def to_config(self, config: dict[str, Any]) -> None:
        config[CONFIG_KEY] = self.model_dump()


# ---------------------------------------------------------------- APIキー
_T = TypeVar("_T")


def _call_keyring(action: Callable[[], _T]) -> _T:
    """keyring の操作 action() を、短い別スレッドで呼び、終わるまで待つ。例外はそのまま投げ直す。

    Windows で、資格情報が保存されていないときの keyring の読み込みは、ライブラリ（pywin32-ctypes）の中で
    「例外 → トレースバック → 例外を持つ関数の実行状態 → 例外」の循環を作ったまま、例外を捨てる。
    実行状態は呼び出し元を順に持つので、画面部品を作る途中で読むと、その部品が GC まで消えなくなる（#40）。
    別スレッドで呼べば、循環がたどれるのは、そのスレッドの中の関数だけになる。
    呼び出し元は待っているだけ（部品を消さない）なので、そのスレッドで GC が走っても、部品とぶつからない。
    """
    outcome: list = []

    def run() -> None:
        try:
            outcome.append((True, action()))
        except BaseException as error:  # noqa: BLE001 - 呼び出し元のスレッドで投げ直す
            # トレースバックを外す（投げ直すと、呼び出し元の実行状態がつながり、循環になるため）
            outcome.append((False, error.with_traceback(None)))

    thread = threading.Thread(target=run, name="keyring", daemon=True)
    thread.start()
    thread.join()
    ok, value = outcome.pop()
    if ok:
        return value
    try:
        raise value
    finally:
        value = None   # この関数の実行状態が、投げた例外を持たないようにする（循環を作らない）


def get_api_key(provider: str) -> str:
    """資格情報マネージャー → 環境変数の順に探す."""
    try:
        import keyring

        key = _call_keyring(lambda: keyring.get_password(KEYRING_SERVICE, provider))
        if key:
            return key
    except Exception:  # noqa: BLE001 - keyring のバックエンドが無い環境でも環境変数で動かす
        pass
    for env in ENV_KEYS.get(provider, ()):
        if os.environ.get(env):
            return os.environ[env]
    return ""


def prepare_keyring() -> None:
    """keyring の最初の初期化を、浅い場所で先に済ませる（アプリの起動の最初と、テストの読み込み時に呼ぶ）。

    keyring は最初の呼び出しで使える保存先を探し、読み込めなかった部品のエラーとトレースバックを持ち続ける。
    トレースバックには、呼び出し元の関数の実行状態（self などのローカル変数）が含まれる。画面部品を
    作る途中（``MainWindow.__init__`` → … → ``get_api_key``）で初めて呼ばれると、その部品が消えなくなる
    （Linux で確認。Windows では読み込みに成功するので起きない見込み。#25）。
    keyring がない・保存先がない・初期化で例外が出る環境でも、起動は止めない（``get_api_key`` と同じ扱い）。
    """
    try:
        import keyring

        keyring.get_keyring()
    except Exception:  # noqa: BLE001 - keyring が使えなくても、環境変数で動かす
        pass


def set_api_key(provider: str, key: str) -> None:
    """空文字なら削除する。保存できない場合は例外を送出する."""
    import keyring

    if key:
        # 保存の前に、すでにあるかを読む（ない場合の読み込みが、get_api_key と同じ循環を作る）
        _call_keyring(lambda: keyring.set_password(KEYRING_SERVICE, provider, key))
    else:
        try:
            _call_keyring(lambda: keyring.delete_password(KEYRING_SERVICE, provider))
        except Exception:  # noqa: BLE001 - 未登録の削除は無視
            pass


# ---------------------------------------------------------------- 旧設定の移行
def migrate_legacy_settings(config: dict[str, Any]) -> list[str]:
    """廃止した「AIチェック」の設定を AIタグ補完の OpenAI 互換設定へ移す.

    - 接続先とモデル名は OpenAI 互換の設定へ（AIタグ補完がまだ設定されていない場合のみ）
    - 平文の APIキーは資格情報マネージャーへ移し、config.json から消す
      （保存できなかった場合は消さずに残し、警告を返す）
    戻り値はユーザーへの通知文（何もしなければ空）。config の保存は呼び出し側で行う。
    """
    present = [k for k in LEGACY_KEYS if k in config]
    if not present:
        return []
    messages: list[str] = []
    base_url = str(config.get("ai_base_url") or "").strip().rstrip("/")
    model = str(config.get("ai_model") or "").strip()
    api_key = str(config.get("ai_api_key") or "").strip()

    if CONFIG_KEY not in config and (base_url or model):
        settings = AISettings(provider="openai")
        if base_url:
            settings.openai_base_url = base_url
        if model:
            settings.openai_model = model
        settings.to_config(config)
        messages.append(tr("以前のAIチェック設定（接続先・モデル）をAIタグ補完のOpenAI互換設定に引き継ぎました。"))

    if api_key:
        try:
            if not get_api_key("openai"):
                set_api_key("openai", api_key)
        except Exception as error:  # noqa: BLE001
            logger.warning("旧APIキーを資格情報マネージャーへ移せませんでした: %s", error)
            messages.append(tr("以前のAPIキーを資格情報マネージャーへ移せませんでした。設定画面で入力し直してください。"))
            for key in ("ai_base_url", "ai_model"):
                config.pop(key, None)
            return messages
        messages.append(tr("以前のAPIキーを資格情報マネージャーへ移しました（設定ファイルからは削除）。"))
    for key in LEGACY_KEYS:
        config.pop(key, None)
    return messages
