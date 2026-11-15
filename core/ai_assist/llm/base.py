from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..models import Usage

# LLMに返させる短縮JSONのスキーマ（s:確定候補, p:推測候補, q:質問）
TAG_PAIRS = {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}
COMPACT_SCHEMA = {
    "type": "object",
    "properties": {
        "s": TAG_PAIRS,
        "p": TAG_PAIRS,
        "q": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "i": {"type": "string"},
                    "t": {"type": "string"},
                    "y": {"type": "array", "items": {"type": "string"}},
                    "n": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["i", "t"],
            },
        },
    },
    "required": ["s", "p", "q"],
}


class LLMError(Exception):
    pass


class RateLimitError(LLMError):
    pass


class EmptyResponseError(LLMError):
    """応答の本文が空だった（理由はメッセージに含める）。使ったトークンと API 呼び出し回数も持つ."""

    def __init__(self, message: str, usage: Usage | None = None, requests: int = 1) -> None:
        super().__init__(message)
        self.usage = usage
        self.requests = requests


class ServerBusyError(LLMError):
    """サーバーの混雑など（503 など）で、間隔を空けて再送しても応答を得られなかった。API 呼び出し回数も持つ."""

    def __init__(self, message: str, usage: Usage | None = None, requests: int = 1) -> None:
        super().__init__(message)
        self.usage = usage
        self.requests = requests


@dataclass
class LLMResult:
    text: str
    usage: Usage
    requests: int = 1  # API を呼んだ回数（出力上限やサーバーの混雑で再試行した分も含む）


class LLMProvider(ABC):
    name: str = ""
    model: str = ""
    supports_image: bool = False

    @abstractmethod
    def generate(self, system: str, user: str, image: bytes | None = None, schema: dict | None = None) -> LLMResult:
        """image は縮小済みJPEG。指示された時のみ渡される.

        schema は応答の JSON スキーマ（省略時はタグ候補用の COMPACT_SCHEMA）。タグの訳などほかの用途で使う.
        """
