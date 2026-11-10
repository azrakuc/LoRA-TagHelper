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


@dataclass
class LLMResult:
    text: str
    usage: Usage


class LLMProvider(ABC):
    name: str = ""
    model: str = ""
    supports_image: bool = False

    @abstractmethod
    def generate(self, system: str, user: str, image: bytes | None = None) -> LLMResult:
        """image は縮小済みJPEG。指示された時のみ渡される."""
