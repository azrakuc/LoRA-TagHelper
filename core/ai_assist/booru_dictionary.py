"""タグ辞書（存在確認・訳語・逆引き・近似候補）.

標準形式: `tag,訳語` の2列CSV（ヘッダなし）。列位置は DictConfig で変更でき、
tagcomplete 形式（name,category,count,aliases）など同様の形式の辞書も読める。
"""
from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process

from ..tag_dictionary import to_booru_tag

# Danbooru カテゴリ番号: 0 general, 1 artist, 3 copyright, 4 character, 5 meta
EXCLUDED_DANBOORU_CATEGORIES = {"1", "3", "4", "5"}

# Danbooru 形式の正規化（小文字・括弧エスケープ解除・空白→_）。実装は core.tag_dictionary にまとめてある
# （アプリ本体の normalize_tag と同じ規則で、空白をアンダースコアにしたもの。Issue #7）
normalize_tag = to_booru_tag


@dataclass
class DictConfig:
    path: str = ""
    tag_col: int = 0
    translation_col: int | None = 1
    category_col: int | None = None  # Danbooru カテゴリ番号の列
    alias_col: int | None = None  # カンマ区切りエイリアスの列
    header: str = "auto"  # "auto" | "yes" | "no"
    encoding: str = "utf-8-sig"


@dataclass
class TagEntry:
    tag: str
    translation: str
    rank: int
    danbooru_category: str | None


_HIRAGANA_ONLY = re.compile(r"^[぀-ゟ]+$")
_HAS_HIRAGANA = re.compile(r"[぀-ゟ]")


def _terms(text: str) -> set[str]:
    text = text.lower()
    if len(text) == 1:
        return {text}
    return {text[i : i + 2] for i in range(len(text) - 1)}


def _term_weight(term: str) -> float:
    # 「して」「いる」等の送り仮名は意味が薄いので重みを下げる
    if _HIRAGANA_ONLY.match(term):
        return 0.1
    if _HAS_HIRAGANA.search(term):  # 「強す」等の漢字＋送り仮名の境目
        return 0.4
    return 1.0


class TagDictionary:
    def __init__(self) -> None:
        self.entries: dict[str, TagEntry] = {}
        self.aliases: dict[str, str] = {}
        self._names: list[str] = []
        self._index: dict[str, list[int]] | None = None
        self._idf: dict[str, float] = {}
        self._tr_terms: list[set[str]] = []
        self._tr_ids: list[str] = []

    # ---------- 読み込み ----------
    @classmethod
    def load(cls, config: DictConfig) -> "TagDictionary":
        d = cls()
        path = Path(config.path)
        with path.open(encoding=config.encoding, newline="") as f:
            rows = list(csv.reader(f))
        if rows and cls._is_header(rows[0], config):
            rows = rows[1:]
        for row in rows:
            d._add_row(row, config)
        d._names = list(d.entries)
        return d

    @classmethod
    def from_rows(cls, rows: list[list[str]], config: DictConfig | None = None) -> "TagDictionary":
        """CSV の行から辞書を作る（アプリはファイルから load する。テストで小さな辞書を作るために残す）。"""
        config = config or DictConfig()
        d = cls()
        for row in rows:
            d._add_row(row, config)
        d._names = list(d.entries)
        return d

    @staticmethod
    def _is_header(row: list[str], config: DictConfig) -> bool:
        if config.header == "yes":
            return True
        if config.header == "no" or not row:
            return False
        first = row[config.tag_col].strip().lower() if len(row) > config.tag_col else ""
        return first in {"tag", "name", "tags", "tag_name"}

    def _add_row(self, row: list[str], config: DictConfig) -> None:
        def col(i: int | None) -> str:
            return row[i].strip() if i is not None and i < len(row) else ""

        tag = normalize_tag(col(config.tag_col))
        if not tag or tag in self.entries:
            return
        translation = col(config.translation_col)
        if "�" in translation or normalize_tag(translation) == tag:
            translation = ""  # 文字化け・未翻訳は訳語なし扱い
        cat = col(config.category_col) or None
        self.entries[tag] = TagEntry(tag, translation, len(self.entries), cat)
        for alias in col(config.alias_col).split(","):
            a = normalize_tag(alias)
            if a and a not in self.aliases:
                self.aliases[a] = tag

    # ---------- 参照 ----------
    def __len__(self) -> int:
        return len(self.entries)

    def __contains__(self, tag: str) -> bool:
        return normalize_tag(tag) in self.entries

    def resolve(self, raw: str) -> str | None:
        """正規化＋エイリアス解決。辞書に無ければ None."""
        t = normalize_tag(raw)
        if t in self.entries:
            return t
        return self.aliases.get(t)

    def translation(self, tag: str) -> str:
        e = self.entries.get(normalize_tag(tag))
        return e.translation if e else ""

    def popularity(self, tag: str) -> float:
        """1.0（最上位）〜0.0。行順を人気順の目安とする."""
        e = self.entries.get(tag)
        if not e or not self.entries:
            return 0.0
        return 1.0 - e.rank / len(self.entries)

    def is_excluded_category(self, tag: str) -> bool:
        e = self.entries.get(tag)
        return bool(e and e.danbooru_category in EXCLUDED_DANBOORU_CATEGORIES)

    def similar(self, raw: str, cutoff: float = 85.0) -> str | None:
        """辞書に無いタグの近似候補（例: hand_on_cheek→hand_on_own_cheek）."""
        if not self._names:
            return None
        t = normalize_tag(raw)
        tokens = set(t.split("_"))
        for name, score, _ in process.extract(
            t, self._names, scorer=fuzz.ratio, score_cutoff=cutoff, limit=5
        ):
            other = set(name.split("_"))
            # 単語構成が包含関係（own の有無等）か、ごく軽微な綴り違いのみ採用
            if tokens <= other or other <= tokens or score >= 90:
                return name
        return None

    # ---------- 訳語による逆引き ----------
    def prepare_search(self) -> None:
        if self._index is None:
            self._build_index()

    def _build_index(self) -> None:
        index: dict[str, list[int]] = defaultdict(list)
        for tag, e in self.entries.items():
            # 訳語なし・ASCIIのみ（ローマ字のまま等）は逆引き対象外
            if not e.translation or e.translation.isascii():
                continue
            terms = _terms(e.translation)
            i = len(self._tr_ids)
            self._tr_ids.append(tag)
            self._tr_terms.append(terms)
            for term in terms:
                index[term].append(i)
        n = max(len(self._tr_ids), 1)
        self._idf = {
            k: (math.log(n / len(v)) + 0.1) * _term_weight(k) for k, v in index.items()
        }
        self._index = dict(index)

    def search(self, text: str, limit: int = 15, min_score: float = 0.6) -> list[str]:
        """入力文に訳語がよく一致するタグを返す（人気度も加味）."""
        text = text.strip()
        if not text:
            return []
        hits: dict[str, float] = {}
        # 英語入力: 単語の連なりがそのままタグ名になっていれば採用
        words = re.findall(r"[a-z0-9]+", text.lower())
        for n in (3, 2, 1):
            for i in range(len(words) - n + 1):
                cand = "_".join(words[i : i + n])
                if cand in self.entries:
                    hits.setdefault(cand, 1.0 + self.popularity(cand))
        # 訳語のn-gram一致（IDF重み付き）
        if self._index is None:
            self._build_index()
        assert self._index is not None
        q_terms = _terms(text) | {c for c in text.lower() if not c.isascii()}
        shared: dict[int, float] = defaultdict(float)
        for term in q_terms:
            for i in self._index.get(term, ()):
                shared[i] += self._idf[term]
        for i, w in shared.items():
            terms = self._tr_terms[i]
            if all(_HIRAGANA_ONLY.match(t) for t in terms & q_terms):
                continue  # 送り仮名だけの一致は無視
            total = sum(self._idf[t] for t in terms)
            score = w / total if total else 0.0
            if score < min_score:
                continue
            tag = self._tr_ids[i]
            final = score * (0.6 + 0.4 * self.popularity(tag))
            if final >= min_score * 0.75 and final > hits.get(tag, 0.0):
                hits[tag] = final
        return [t for t, _ in sorted(hits.items(), key=lambda kv: -kv[1])[:limit]]
