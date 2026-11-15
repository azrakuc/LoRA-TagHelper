"""AI出力の検証.

AI生成 → 正規化 → 辞書照合（エイリアス/近似補正）→ 除外（メタ・既存・保留・却下・カテゴリ外）
→ 重複除去 → 候補0件なら辞書逆引きで補完（再問い合わせはしない）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .models import CONF_SHORT, AssistResult, Question, TagCandidate
from .categories import CategoryMap
from .booru_dictionary import TagDictionary, normalize_tag
from core.i18n import tr

# カテゴリ辞書が無くても除外するメタタグ
DEFAULT_META_TAGS = {
    "highres", "absurdres", "lowres", "incredibly_absurdres", "commentary_request",
    "commentary", "translated", "translation_request", "english_commentary",
    "check_translation", "bad_id", "bad_pixiv_id", "bad_twitter_id", "md5_mismatch",
    "jpeg_artifacts", "watermark", "web_address", "signature", "artist_name",
    "dated", "twitter_username", "official_art", "tagme",
}


class CompactParseError(ValueError):
    pass


def parse_compact(text: str) -> dict[str, Any]:
    """LLMの短縮JSON（s/p/q）を辞書へ。前後の余計な文字やコードフェンスに耐える."""
    text = text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise CompactParseError(tr("JSONが見つかりません"))
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError as e:
            raise CompactParseError(str(e)) from e
    if not isinstance(data, dict):
        raise CompactParseError(tr("JSONオブジェクトではありません"))
    # 仕様の長いキーで返ってきた場合も受け付ける
    aliases = {"suggested_tags": "s", "possible_tags": "p", "questions": "q"}
    for long, short in aliases.items():
        if long in data and short not in data:
            data[short] = data[long]
    return data


def _iter_tag_items(items: Any) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = []
    if not isinstance(items, list):
        return out
    for it in items:
        if isinstance(it, str):
            out.append((it, None))
        elif isinstance(it, list) and it and isinstance(it[0], str):
            out.append((it[0], str(it[1]) if len(it) > 1 else None))
        elif isinstance(it, dict) and isinstance(it.get("tag"), str):
            out.append((it["tag"], it.get("confidence")))
    return out


def _conf(raw: str | None, default: str) -> str:
    if not raw:
        return default
    r = raw.strip().lower()
    if r in ("high", "medium", "low"):
        return r
    return CONF_SHORT.get(r[:1], default)


@dataclass
class ValidationContext:
    dictionary: TagDictionary
    catdict: CategoryMap
    existing: set[str] = field(default_factory=set)
    pending: set[str] = field(default_factory=set)
    rejected: set[str] = field(default_factory=set)
    answered: set[str] = field(default_factory=set)  # 回答済みの質問文
    focus: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)  # 辞書逆引き結果（フォールバック用）
    max_s: int = 8
    max_p: int = 8
    max_q: int = 2

    def blocked(self) -> set[str]:
        return self.existing | self.pending | self.rejected


class Validator:
    def __init__(self, ctx: ValidationContext) -> None:
        self.ctx = ctx
        self.dropped: list[str] = []
        self._seen: set[str] = set()

    def check(self, raw: str) -> tuple[str | None, str]:
        """(採用タグ or None, 注記)."""
        ctx = self.ctx
        note = ""
        tag = ctx.dictionary.resolve(raw)
        if tag is None:
            tag = ctx.dictionary.similar(raw)
            if tag is None:
                return None, tr("辞書に無い")
            note = tr("{normalize_tag}→補正", normalize_tag=normalize_tag(raw))
        if tag in DEFAULT_META_TAGS or ctx.dictionary.is_excluded_category(tag):
            return None, tr("メタ/固有名")
        if ctx.catdict.is_excluded(tag):
            return None, tr("除外カテゴリ")
        if tag in ctx.blocked():
            return None, tr("既存/保留/却下")
        if ctx.focus:
            cats = ctx.catdict.categories(tag)
            # カテゴリが判明していて対象外なら除外。未分類はユーザー判断に残す
            if cats and not set(cats) & set(ctx.focus):
                return None, tr("対象カテゴリ外")
        return tag, note

    def _candidate(self, raw: str, conf: str, kind: str) -> TagCandidate | None:
        tag, note = self.check(raw)
        if tag is None:
            self.dropped.append(tr("{tag}（{reason}）", tag=raw, reason=note))
            return None
        if tag in self._seen:
            return None
        self._seen.add(tag)
        return TagCandidate(
            tag=tag,
            confidence=conf,  # type: ignore[arg-type]
            kind=kind,  # type: ignore[arg-type]
            categories=[c for c in self.ctx.catdict.display_categories(tag)],
            translation=self.ctx.dictionary.translation(tag),
            note=note,
        )

    def _tag_list(self, raws: Any) -> list[str]:
        out: list[str] = []
        if not isinstance(raws, list):
            return out
        for raw in raws:
            if isinstance(raw, str):
                tag, _ = self.check(raw)
                if tag and tag not in out:
                    out.append(tag)
        return out

    def run(self, data: dict[str, Any]) -> AssistResult:
        ctx = self.ctx
        suggested = [
            c for raw, conf in _iter_tag_items(data.get("s"))
            if (c := self._candidate(raw, _conf(conf, "high"), "suggested"))
        ][: ctx.max_s]
        possible = [
            c for raw, conf in _iter_tag_items(data.get("p"))
            if (c := self._candidate(raw, _conf(conf, "medium"), "possible"))
        ][: ctx.max_p]

        questions: list[Question] = []
        for i, q in enumerate(data.get("q") or []):
            if isinstance(q, str):
                q = {"t": q}
            if not isinstance(q, dict):
                continue
            text = str(q.get("t") or q.get("question") or "").strip()
            if not text or text in ctx.answered or any(x.question == text for x in questions):
                continue
            questions.append(Question(
                id=str(q.get("i") or q.get("id") or f"q{i}"),
                question=text,
                yes_tags=self._tag_list(q.get("y")),
                no_tags=self._tag_list(q.get("n")),
            ))
        questions = questions[: ctx.max_q]

        fallback = False
        if not suggested and not possible:
            # 「必ず候補を返す」: AIが有効な候補を出せなかった場合は辞書逆引きで補う
            for raw in ctx.hints:
                c = self._candidate(raw, "low", "possible")
                if c:
                    c.note = tr("辞書検索")
                    possible.append(c)
                if len(possible) >= ctx.max_p:
                    break
            fallback = bool(possible)

        return AssistResult(
            suggested_tags=suggested,
            possible_tags=possible,
            questions=questions,
            dropped=self.dropped,
            fallback_used=fallback,
        )


def validate(data: dict[str, Any], ctx: ValidationContext) -> AssistResult:
    return Validator(ctx).run(data)
