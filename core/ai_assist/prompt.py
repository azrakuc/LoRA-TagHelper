"""プロンプト組み立て（トークン節約のため英語・短縮・会話全文は送らず状態のみ送る）."""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import Answer

SYSTEM_TEMPLATE = """You are a Danbooru tag completion assistant for image training data.
Propose ONLY NEW Danbooru general tags to append, from the user's rough description (Japanese or English).
Rules:
- Real Danbooru tags only: lowercase, underscores. No artist/character/copyright/meta tags.
- Never output tags in EXISTING, PENDING or REJECTED. Never suggest removing or changing tags.
- Always return candidates, even with little info; ask only about important missing aspects.
- Tag visible appearance, not emotions or story.
- s: tags directly stated by INPUT (conf h). p: tags inferred from typical context (m) or needing visual check (l).
- q: max {max_q} short questions in Japanese about MISSING aspects only; y/n = tags to add if answered yes/no.
- Max {max_s} in s, {max_p} in p. If FOCUS is given, propose only tags of those aspects.
- Aspects: person,hair,face,expression,gaze,hands,arms,pose,clothing,background,objects,action,environment.
JSON only: {{"s":[["tag","h"]],"p":[["tag","m"]],"q":[{{"i":"id","t":"question","y":["tag"],"n":["tag"]}}]}}"""


def build_system(max_s: int, max_p: int, max_q: int) -> str:
    return SYSTEM_TEMPLATE.format(max_s=max_s, max_p=max_p, max_q=max_q)


@dataclass
class PromptState:
    text: str
    existing: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    answered: list[Answer] = field(default_factory=list)
    prior_inputs: list[str] = field(default_factory=list)
    focus: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    image: bool = False


def build_user(s: PromptState) -> str:
    """空の項目は送らない。各行は必要最小限."""
    lines: list[str] = []

    def add(key: str, values: list[str], sep: str = ",") -> None:
        if values:
            lines.append(f"{key}: {sep.join(values)}")

    add("EXISTING", s.existing)
    add("PENDING", s.pending)
    add("REJECTED", s.rejected)
    add("CONTEXT", s.prior_inputs, " / ")
    add("ANSWERED", [f"{a.question}={a.answer}" for a in s.answered], " / ")
    add("FOCUS", s.focus)
    add("MISSING", s.missing)
    add("HINTS", s.hints)
    if s.image:
        lines.append("IMAGE: attached (use it to confirm visible details)")
    lines.append(f"INPUT: {s.text}")
    return "\n".join(lines)
