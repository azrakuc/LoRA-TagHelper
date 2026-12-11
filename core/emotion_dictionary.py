"""感情の辞書: 条件のタグがすべてある画像に、感情の名前を付ける（v0.15）。

プロンプトセット抽出で、行の名前をファイル名の代わりにこの名前にする。例: ``smile`` と ``:3`` がある画像は
「猫口笑顔」。複数の登録に当てはまるときは、条件のタグが多いもの（同じ数なら先にあるもの）を使う。
"""

import json
from dataclasses import dataclass
from functools import cached_property
from typing import List, Optional, Sequence, Tuple

from .tag_dictionary import normalize_tag
from .tag_parser import parse_tags


@dataclass(frozen=True)
class EmotionRule:
    name: str
    tags: Tuple[str, ...]   # すべてある画像に当てはまる

    @cached_property
    def condition(self) -> frozenset:
        """照合に使う形のタグの組。同じ登録を何度も照合するので、1 回だけ作る。"""
        return _condition(self.tags)


def _condition(tags: Sequence[str]) -> frozenset:
    return frozenset(normalize_tag(tag) for tag in tags)


def find_emotion_name(tags: Sequence[str], rules: Sequence[EmotionRule]) -> Optional[str]:
    """当てはまる登録の名前。なければ None。"""
    present = _condition(tags)
    matched = [rule for rule in rules if rule.tags and rule.condition <= present]
    return max(matched, key=lambda rule: len(rule.condition)).name if matched else None


def merge_rules(current: Sequence[EmotionRule], added: Sequence[EmotionRule]) -> List[EmotionRule]:
    """added を足す。条件のタグの組が同じ登録は、added の名前にする。"""
    merged = {rule.condition: rule for rule in current}
    merged.update((rule.condition, rule) for rule in added)
    return list(merged.values())


def parse_replacement_json(text: str) -> List[EmotionRule]:
    """civitai-tagwork の tag_replacement.json（replacement と trigger_tags の一覧）を読む。形が違えば ValueError。

    名前か条件のタグがない項目は飛ばす。
    """
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("the top level is not a list")
    rules = []
    for entry in data:
        if not isinstance(entry, dict) or not isinstance(entry.get("trigger_tags", []), list):
            raise ValueError("an entry is not a replacement rule")
        name = str(entry.get("replacement", "")).strip()
        tags = tuple(str(tag).strip() for tag in entry.get("trigger_tags", []) if str(tag).strip())
        if name and tags:
            rules.append(EmotionRule(name, tags))
    return rules


def parse_expression_line(line: str) -> Optional[EmotionRule]:
    """「名前 (条件のタグ, ...)」の 1 行。名前は行の全体、条件は末尾の括弧の中。条件がなければ None。"""
    line = line.strip()
    start = line.rfind(" (")        # タグの中の括弧（:( など）は、空白を前に置かない
    if start >= 0:
        start += 1
    else:
        start = line.rfind("(")
    if start < 0 or not line.endswith(")"):
        return None
    tags = tuple(parse_tags(line[start + 1:-1]))
    return EmotionRule(line, tags) if tags else None


def parse_expression_text(text: str) -> Tuple[List[EmotionRule], int]:
    """1 行に「名前 (条件のタグ, ...)」を書いた一覧（civitai-tagwork の expression.txt）を読む。

    名前は行の全体（例: ``猫口笑顔 (smile, :3)``）、条件は末尾の括弧の中。(登録, 条件がなくて飛ばした行の数) を返す。
    """
    parsed = [parse_expression_line(line) for line in text.splitlines() if line.strip()]
    rules = [rule for rule in parsed if rule]
    return rules, len(parsed) - len(rules)


__all__ = [
    "EmotionRule", "find_emotion_name", "merge_rules", "parse_expression_line", "parse_expression_text",
    "parse_replacement_json",
]
