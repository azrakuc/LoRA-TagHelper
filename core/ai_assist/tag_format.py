"""Danbooru 形式（long_hair）とデータセットの表記（long hair など）の変換.

AI とのやりとり・辞書照合は Danbooru 形式で行い、キャプションに追加するときだけ
そのデータセットで多い表記（スペース区切りかアンダースコアか、括弧のエスケープ）に合わせる。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from .booru_dictionary import normalize_tag as to_booru

# ^_^ や o_o のような顔文字はアンダースコアのまま扱う
_KEEP_UNDERSCORE = re.compile(r"^[^a-z]*$|^.{1,3}$")


@dataclass(frozen=True)
class CaptionStyle:
    use_spaces: bool = True  # "long hair" 形式か "long_hair" 形式か
    escape_parens: bool = False  # "\(" 形式か


def detect_style(tags: Iterable[str]) -> CaptionStyle:
    """タグ群で多い表記を判定する（同数・タグなしはスペース形式）."""
    spaced = underscored = 0
    escape = False
    for tag in tags:
        text = tag.strip()
        if " " in text:
            spaced += 1
        if "_" in text and not _KEEP_UNDERSCORE.match(text.lower()):
            underscored += 1
        if "\\(" in text or "\\)" in text:
            escape = True
    return CaptionStyle(use_spaces=spaced >= underscored, escape_parens=escape)


def to_caption(tag: str, style: CaptionStyle) -> str:
    """Danbooru 形式のタグをデータセットの表記に変換する."""
    out = to_booru(tag)
    if style.use_spaces and not _KEEP_UNDERSCORE.match(out):
        out = out.replace("_", " ")
    if style.escape_parens:
        out = out.replace("(", "\\(").replace(")", "\\)")
    return out


def booru_tags(tags: Iterable[str]) -> list[str]:
    """Danbooru 形式に揃え、順序を保って重複を除く."""
    out: list[str] = []
    for tag in tags:
        key = to_booru(tag)
        if key and key not in out:
            out.append(key)
    return out


__all__ = ["CaptionStyle", "booru_tags", "detect_style", "to_booru", "to_caption"]
