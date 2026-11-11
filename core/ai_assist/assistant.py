"""タグ補完のオーケストレーション.

入力 → 辞書逆引き(ヒント) → 充足判定 → プロンプト → キャッシュ確認 → 上限チェック → LLM
→ 短縮JSON解析（失敗時1回だけ再試行）→ 検証 → 結果
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from .settings import AISettings
from .llm.base import LLMProvider
from .llm.usage import ResponseCache, UsageTracker
from .models import Answer, AssistResult
from .categories import CategoryMap
from .coverage import missing_categories
from .prompt import PromptState, build_system, build_user
from .booru_dictionary import TagDictionary
from .validator import DEFAULT_META_TAGS, CompactParseError, ValidationContext, parse_compact, validate

MAX_PRIOR_INPUTS = 3


@dataclass
class AssistRequest:
    text: str
    existing: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    answered: list[Answer] = field(default_factory=list)
    prior_inputs: list[str] = field(default_factory=list)
    focus: list[str] = field(default_factory=list)
    image: bytes | None = None  # 指示された時のみ（縮小済みJPEG）


# Pillow で 16ビットのグレースケール（PNG など）を開いたときのモード
_HIGH_BIT_GRAY_MODES = {"I;16", "I;16L", "I;16B", "I;16N"}


def _to_8bit(im):
    """16ビットのグレースケール画像を8ビット（L）に縮める。それ以外はそのまま返す.

    Pillow の convert("RGB") は 16ビットの値を 0〜255 で切り捨てるため、そのままでは
    ほぼ真っ白な画像になる（Issue #9）。値を 256 で割って8ビットにしてから変換する。
    古い Pillow は 16ビット PNG をモード "I"（32ビット整数）で開くため、値が 255 を
    超えるときだけ同じように縮める。
    """
    if im.mode in _HIGH_BIT_GRAY_MODES or (im.mode == "I" and im.getextrema()[1] > 255):
        return im.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    return im


def prepare_image(path: str | Path, max_side: int = 512) -> bytes:
    """画像を縮小してJPEG化（トークン節約）."""
    from PIL import Image

    with Image.open(path) as im:
        im = _to_8bit(im).convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        return buf.getvalue()


class Assistant:
    def __init__(
        self,
        config: AISettings,
        dictionary: TagDictionary,
        catdict: CategoryMap,
        provider: LLMProvider,
        tracker: UsageTracker,
        cache: ResponseCache | None = None,
    ) -> None:
        self.config = config
        self.dictionary = dictionary
        self.catdict = catdict
        self.provider = provider
        self.tracker = tracker
        self.cache = cache if config.cache_enabled else None
        self.system = build_system(config.max_s, config.max_p, config.max_q)

    def _prompt_existing(self, tags: list[str]) -> list[str]:
        """メタ・除外タグを除き、件数を絞る（重複除外はローカル検証で保証済み）."""
        out = [
            t for t in tags
            if t not in DEFAULT_META_TAGS
            and not self.catdict.is_excluded(t)
            and not self.dictionary.is_excluded_category(t)
        ]
        return out[: self.config.max_existing_in_prompt]

    def build(self, req: AssistRequest) -> tuple[str, ValidationContext]:
        blocked = set(req.existing) | set(req.pending) | set(req.rejected)
        hints = [t for t in self.dictionary.search(req.text, limit=self.config.max_hints * 2)
                 if t not in blocked][: self.config.max_hints]
        missing = missing_categories([*req.existing, *req.pending], self.catdict, req.focus or None)
        if missing == req.focus:
            missing = []  # FOCUS と同一なら送らない（トークン節約）
        state = PromptState(
            text=req.text,
            existing=self._prompt_existing(req.existing),
            pending=req.pending,
            rejected=req.rejected,
            answered=req.answered,
            prior_inputs=req.prior_inputs[-MAX_PRIOR_INPUTS:],
            focus=req.focus,
            missing=missing,
            hints=hints,
            image=req.image is not None,
        )
        ctx = ValidationContext(
            dictionary=self.dictionary,
            catdict=self.catdict,
            existing=set(req.existing),
            pending=set(req.pending),
            rejected=set(req.rejected),
            answered={a.question for a in req.answered},
            focus=[f for f in req.focus if f in self.catdict.all_categories()],
            hints=hints,
            max_s=self.config.max_s,
            max_p=self.config.max_p,
            max_q=self.config.max_q,
        )
        return build_user(state), ctx

    def request(self, req: AssistRequest) -> AssistResult:
        user, ctx = self.build(req)
        key = ResponseCache.key(self.provider.name, self.provider.model, self.system, user, req.image)
        if self.cache and (cached := self.cache.get(key)) is not None:
            try:
                result = validate(parse_compact(cached), ctx)
                result.from_cache = True
                return result
            except CompactParseError:
                pass

        data = None
        usage = None
        for attempt in range(2):  # 形式崩れ時のみ1回だけ再試行
            self.tracker.check()
            try:
                res = self.provider.generate(self.system, user, req.image)
            except Exception as error:
                # 空応答などでも、使ったトークンと API の呼び出し回数は記録する（上限の計算に使う）
                self.tracker.record(getattr(error, "usage", None), requests=getattr(error, "requests", 1))
                raise
            self.tracker.record(res.usage, requests=res.requests)
            usage = res.usage
            try:
                data = parse_compact(res.text)
                if self.cache:
                    self.cache.put(key, res.text)
                break
            except CompactParseError:
                if attempt == 1:
                    data = {}
        result = validate(data or {}, ctx)
        result.usage = usage
        return result
