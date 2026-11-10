"""AIタグ補完の共通データモデル（ai-assist から移植）."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]
CONF_SHORT = {"h": "high", "m": "medium", "l": "low"}


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class TagCandidate(BaseModel):
    tag: str  # Danbooru 形式（小文字・アンダースコア）
    confidence: Confidence
    kind: Literal["suggested", "possible"]
    categories: list[str] = Field(default_factory=list)  # 表示用のカテゴリ名
    translation: str = ""
    note: str = ""  # 例: "hand_on_cheek→補正", "辞書検索"


class Question(BaseModel):
    id: str
    question: str
    yes_tags: list[str] = Field(default_factory=list)
    no_tags: list[str] = Field(default_factory=list)


class AssistResult(BaseModel):
    suggested_tags: list[TagCandidate] = Field(default_factory=list)
    possible_tags: list[TagCandidate] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    dropped: list[str] = Field(default_factory=list)  # 検証で除外したタグ
    fallback_used: bool = False
    from_cache: bool = False
    usage: Usage | None = None

    @property
    def candidates(self) -> list[TagCandidate]:
        return [*self.suggested_tags, *self.possible_tags]

    def to_spec_json(self) -> dict:
        """仕様書の出力JSON形式."""
        return {
            "suggested_tags": [{"tag": c.tag, "confidence": c.confidence} for c in self.suggested_tags],
            "possible_tags": [{"tag": c.tag, "confidence": c.confidence} for c in self.possible_tags],
            "questions": [{"id": q.id, "question": q.question} for q in self.questions],
        }


class Answer(BaseModel):
    question: str
    answer: str


class ChatEntry(BaseModel):
    role: Literal["user", "ai", "info"]
    text: str


class ImageSession(BaseModel):
    """画像1枚ごとの会話状態（データセットフォルダに保存して再開できる）.

    追加したタグそのものは LoRA-TagHelper の未保存の変更（ImageItem.current_tags）として持つため、
    ここには AI への再提案を防ぐための情報と会話履歴だけを保存する。
    """

    rejected: list[str] = Field(default_factory=list)  # Danbooru 形式
    answered: list[Answer] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)
    log: list[ChatEntry] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (self.rejected or self.answered or self.inputs or self.log)

    def add_rejected(self, tag: str) -> None:
        if tag not in self.rejected:
            self.rejected.append(tag)

    def unreject(self, tag: str) -> None:
        if tag in self.rejected:
            self.rejected.remove(tag)
