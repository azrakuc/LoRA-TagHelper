"""タグエディタ（v0.15 段階 3）のための、タグの数え方を速くする仕組み。

- ``TagKeyCache``: 「タグの並び → キー」を覚える。同じ並びは 1 回だけ数える。Undo で元に戻った並びも、
  覚えた結果をそのまま使う。``TagIndex`` と ``summarize_selection`` で共有する。
- ``TagIndex``: データセット全体のタグの件数を、変わった画像の分だけ数え直して持つ。編集のたびに
  ``tag_usage``（1 万枚で約 0.25 秒）で全部を数え直さずに済ませる。画像ごとに「最後に数えたときのタグ」を
  覚えておき、``sync()`` で今のタグと比べて、違う画像だけ件数を足し引きする。どの画像が変わったかを
  知らせてもらう必要はないので、Undo・読み込み直し・ほかのタブでの変更のあとも、``sync()`` を 1 回
  呼べば正しい件数になる。
- ``summarize_selection``: 選んだ画像のタグを、タグごとにまとめる（タグエディタの「選んだ画像のタグ」）。

数え方は ``tag_usage`` と同じ: 同じタグ（match で判定）の表記はまとめ、同じ画像の表記ゆれ・重複は
1 つと数え、空のタグは数えない。数える処理は、できるだけ Counter・dict.fromkeys（C で動く）に任せる。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import chain
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .dataset import ImageItem
from .tag_edit_service import MATCH_NORMALIZED, Match, _KeyMemo, tag_key_function

# TagKeyCache が覚える並びの数の上限（超えたら、いったん忘れて覚え直す。1 万枚の 2〜3 回の編集分）
TAG_KEY_CACHE_LIMIT = 50_000


class _Keys:
    """1 つのタグの並びのキー: 出てきた順のキー（重複なし）・その集合・表記（空のタグを除く）。"""

    __slots__ = ("ordered", "keys", "spellings")

    def __init__(self, ordered: Tuple[str, ...], spellings: frozenset):
        self.ordered = ordered
        self.keys = frozenset(ordered)
        self.spellings = spellings


class TagKeyCache:
    """タグの並び（tuple）→ キーを覚える（GUI スレッドだけで使う）。"""

    def __init__(self, match: Match = MATCH_NORMALIZED, limit: int = TAG_KEY_CACHE_LIMIT) -> None:
        key = tag_key_function(match)
        # タグ（前後の空白を含む表記のまま）→ キー。空のタグはキーが空
        self.key_of = _KeyMemo(lambda tag: key(tag.strip()) if tag.strip() else "")
        self._limit = limit
        self._entries: Dict[Tuple[str, ...], _Keys] = {}

    def keys(self, tags: Sequence[str]) -> _Keys:
        tags = tuple(tags)
        entry = self._entries.get(tags)
        if entry is None:
            if len(self._entries) >= self._limit:
                self._entries.clear()
            key_of = self.key_of
            ordered = tuple(dict.fromkeys(map(key_of.__getitem__, tags)))
            if "" in ordered:   # 空のタグ（キーが空になる表記も）は数えない
                ordered = tuple(k for k in ordered if k)
                spellings = frozenset(tag for tag in tags if key_of[tag])
            else:
                spellings = frozenset(tags)
            entry = self._entries[tags] = _Keys(ordered, spellings)
        return entry


@dataclass(frozen=True)
class TagCount:
    """全体の 1 つのタグ: キー・表記（並べ替え済み）・付いている画像の数。"""
    key: str
    variants: Tuple[str, ...]
    count: int

    @property
    def label(self) -> str:
        return " / ".join(self.variants)


class _Counted:
    """1 枚の画像について、最後に数えたときのタグと、そのキー。"""

    __slots__ = ("item", "tags", "keys")

    def __init__(self, item: ImageItem, tags: List[str], keys: _Keys):
        self.item = item
        self.tags = tags
        self.keys = keys


class TagIndex:
    """全タグの件数（GUI スレッドだけで使う）。``sync(items)`` で今の状態に合わせる。"""

    def __init__(self, cache: Optional[TagKeyCache] = None) -> None:
        self.cache = cache or TagKeyCache()
        self._counted: Dict[int, _Counted] = {}     # id(画像) → 数えた内容
        self._counts: Counter = Counter()           # キー → 付いている画像の数
        self._spellings: Counter = Counter()        # 表記（タグの文字列のまま）→ その表記がある画像の数

    def sync(self, items: Sequence[ImageItem]) -> int:
        """items の今のタグに合わせる。数え直した画像（増えた・消えた・変わった）の数を返す。"""
        old = self._counted
        current: Dict[int, _Counted] = {}
        # 足す・引くのは、キー（と表記）の「差」だけ。1 つのタグを全画像に足したときに、1 万枚 × 30 タグを
        # 引いて足し直さずに済む（v0.15 段階 6）
        added_keys: List[frozenset] = []
        removed_keys: List[frozenset] = []
        added_spellings: List[frozenset] = []
        removed_spellings: List[frozenset] = []
        recounted = 0
        keys_of = self.cache.keys
        for item in items:
            record = old.pop(id(item), None)
            if record is not None and record.item is item and record.tags == item.current_tags:
                current[id(item)] = record
                continue
            recounted += 1
            keys = keys_of(item.current_tags)
            current[id(item)] = _Counted(item, list(item.current_tags), keys)
            if record is None or record.item is not item:
                if record is not None:      # 同じ id の別の画像（前の画像は消えた）
                    removed_keys.append(record.keys.keys)
                    removed_spellings.append(record.keys.spellings)
                added_keys.append(keys.keys)
                added_spellings.append(keys.spellings)
            else:
                before = record.keys
                added_keys.append(keys.keys - before.keys)
                removed_keys.append(before.keys - keys.keys)
                added_spellings.append(keys.spellings - before.spellings)
                removed_spellings.append(before.spellings - keys.spellings)
        for record in old.values():     # データセットから消えた画像
            removed_keys.append(record.keys.keys)
            removed_spellings.append(record.keys.spellings)
        # 足す分・引く分は、まとめて数えてから 1 回で足し引きする（Counter は C で数えるので、1 件ずつより速い）
        self._counts.update(chain.from_iterable(added_keys))
        self._spellings.update(chain.from_iterable(added_spellings))
        _subtract(self._counts, Counter(chain.from_iterable(removed_keys)))
        _subtract(self._spellings, Counter(chain.from_iterable(removed_spellings)))
        self._counted = current
        return recounted + len(old)

    def __len__(self) -> int:
        """タグ（キー）の種類の数。"""
        return len(self._counts)

    def count(self, tag: str) -> int:
        """tag と同じタグが付いている画像の数（なければ 0）。"""
        return self._counts.get(self.cache.key_of[tag], 0)

    def tag_counts(self) -> List[TagCount]:
        """全タグを、付いている画像の多い順（同数ならキーの順）で返す。"""
        key_of = self.cache.key_of
        variants: Dict[str, set] = {}
        for text in self._spellings:
            variants.setdefault(key_of[text], set()).add(text.strip())
        result = [TagCount(k, tuple(sorted(variants[k])), n) for k, n in self._counts.items()]
        result.sort(key=lambda entry: (-entry.count, entry.key))
        return result


# 複数のタグで画像を絞り込むときの条件
FILTER_ALL = "all"   # すべてのタグを持つ画像（AND）
FILTER_ANY = "any"   # どれかのタグを持つ画像（OR）
FILTER_XOR = "xor"   # 指定したタグのうち、ちょうど 1 つだけを持つ画像（XOR）
FILTER_NOT = "not"   # 指定したタグを 1 つも持たない画像（NOT）


def filter_items(items: Sequence[ImageItem], tags: Sequence[str], mode: str = FILTER_ALL,
                 cache: Optional[TagKeyCache] = None) -> List[ImageItem]:
    """tags で画像を絞り込み、items の順で返す（tags が空なら items のまま）。

    比べ方はタグの一覧と同じ（キーで比べるので、表記ゆれも同じタグ）。mode は FILTER_ALL（すべて持つ）・
    FILTER_ANY（どれかを持つ）・FILTER_XOR（ちょうど 1 つだけ持つ）・FILTER_NOT（1 つも持たない）。
    """
    cache = cache or TagKeyCache()
    wanted = frozenset(key for key in map(cache.key_of.__getitem__, tags) if key)
    if not wanted:
        return list(items)
    keys_of = cache.keys
    if mode == FILTER_ANY:
        return [item for item in items if not wanted.isdisjoint(keys_of(item.current_tags).keys)]
    if mode == FILTER_XOR:
        return [item for item in items if len(wanted & keys_of(item.current_tags).keys) == 1]
    if mode == FILTER_NOT:
        return [item for item in items if wanted.isdisjoint(keys_of(item.current_tags).keys)]
    return [item for item in items if wanted <= keys_of(item.current_tags).keys]


def _subtract(counter: Counter, removed: Counter) -> None:
    """counter から removed の数を引き、0 になったものは消す。"""
    for entry, count in removed.items():
        left = counter[entry] - count
        if left > 0:
            counter[entry] = left
        else:
            del counter[entry]


class SelectionTag:
    """選んだ画像の 1 つのタグ: キー・表記（出てきた順）・カテゴリ・持っている画像の数。

    持っている画像（``items``）は、使うとき（一覧で行を開く・1 枚から削除する）に初めて求める。
    選んだ画像が多いと、すべてのタグについて先に求めるのは重いため。
    """

    __slots__ = ("key", "variants", "category", "count", "_selection", "_items")

    def __init__(self, key: str, variants: List[str], category: str, count: int, selection: "_Selection"):
        self.key = key
        self.variants = variants
        self.category = category
        self.count = count
        self._selection = selection
        self._items: Optional[List[ImageItem]] = None

    @property
    def label(self) -> str:
        return " / ".join(self.variants)

    @property
    def items(self) -> List[ImageItem]:
        """このタグを持っている画像（選んだ画像の順）。"""
        if self._items is None:
            key = self.key
            self._items = [item for item, keys in self._selection.pairs if key in keys.keys]
        return self._items


class _Selection:
    """summarize_selection の結果のタグが共有する、選んだ画像とそのキー。"""

    __slots__ = ("pairs",)

    def __init__(self, pairs: List[Tuple[ImageItem, _Keys]]):
        self.pairs = pairs


def summarize_selection(items: Sequence[ImageItem], cache: Optional[TagKeyCache] = None,
                        classify: Optional[Callable[[str], str]] = None) -> List[SelectionTag]:
    """選んだ画像のタグを、同じタグごとにまとめる。

    並びは、画像の順にタグを見て、先に出てきた順（1 枚目のタグの並びが先頭になる）。表記（variants）も
    出てきた順。同じ画像の表記ゆれ・重複は 1 つと数える。classify（タグ → カテゴリID）を渡すと
    category を埋める（最初の表記で分ける。渡さなければ空文字）。
    """
    cache = cache or TagKeyCache()
    keys_of, key_of = cache.keys, cache.key_of
    pairs = [(item, keys_of(item.current_tags)) for item in items]
    counts = Counter(chain.from_iterable(keys.keys for _item, keys in pairs))
    order = dict.fromkeys(chain.from_iterable(keys.ordered for _item, keys in pairs))
    variants: Dict[str, List[str]] = {k: [] for k in order}
    for tag in dict.fromkeys(chain.from_iterable(item.current_tags for item in items)):
        k = key_of[tag]
        if k:
            text = tag.strip()
            if text not in variants[k]:
                variants[k].append(text)
    selection = _Selection(pairs)
    return [SelectionTag(k, variants[k], classify(variants[k][0]) if classify else "", counts[k], selection)
            for k in order]


# 新しいタグの行を入れる場所（番号なら、その位置の前）
NEW_TAGS_FIRST, NEW_TAGS_LAST = "start", "end"
# 覚えておく、タグの状態ごとの並びの数（Undo・Redo で戻ったときに、そのときの並びにする。Undo は 30 段）
ORDER_HISTORY_LIMIT = 32


def keep_tag_order(shown: Sequence[str], keys: Sequence[str], position=NEW_TAGS_LAST) -> List[str]:
    """今の並び shown を保って、keys（今あるタグ）を並べる。

    なくなったタグは外し、残ったタグの順は変えない。新しいタグは、keys の順のまま position
    （NEW_TAGS_FIRST・NEW_TAGS_LAST・番号）にまとめて入れる。
    """
    present = set(keys)
    kept = [key for key in shown if key in present]
    known = set(kept)
    added = [key for key in keys if key not in known]
    if position == NEW_TAGS_FIRST:
        index = 0
    elif position == NEW_TAGS_LAST:
        index = len(kept)
    else:
        index = max(0, min(position, len(kept)))
    kept[index:index] = added
    return kept


class SelectionOrder:
    """選んだ画像のタグの行の並びを、同じ画像を選んでいる間は保つ。

    ``summarize_selection`` の並び（画像の順に先に出てきた順）は、タグを足すと行が割り込んだり移ったり
    するので、2 枚以上を選んでいるときは、前の並びを保って新しいタグだけを入れる。1 枚のときは、
    いつもキャプションの順。並べ直すのは、画像を選び直したとき・``reset`` のあと（並べ替え）・ほかの画面で
    タグが変わったとき。前に出したのと同じタグの状態（Undo・Redo）に戻ったら、そのときの並びにする。
    """

    def __init__(self):
        self._items: Tuple[ImageItem, ...] = ()
        self._order: List[str] = []
        self._signature: Optional[int] = None
        self._history: Dict[int, List[str]] = {}

    def same_selection(self, items: Sequence[ImageItem]) -> bool:
        """items が、前に並べたのと同じ画像か。"""
        return len(items) == len(self._items) and all(a is b for a, b in zip(items, self._items))

    def reset(self) -> None:
        """次は、並びを保たずに、渡された順にする（Undo で戻る分の記録は残す）。"""
        self._order, self._signature = [], None

    def replace(self, old: str, new: str) -> None:
        """タグを書き換える前に呼ぶ: 新しいタグ（キー new）が、old の行の場所に出るようにする。"""
        if old in self._order and new not in self._order:
            self._order.insert(self._order.index(old), new)

    def arrange(self, items: Sequence[ImageItem], usages: Sequence[SelectionTag], position=NEW_TAGS_LAST,
                external: bool = False) -> List[SelectionTag]:
        """usages を、出す順に並べる。external はほかの画面の変更（Undo を含む）を反映するとき。"""
        if not self.same_selection(items):
            self._items = tuple(items)
            self.reset()
            self._history.clear()
        signature = hash(tuple(tuple(item.current_tags) for item in items))
        keys = [usage.key for usage in usages]
        if len(items) < 2:
            order = keys
        elif signature == self._signature:
            order = keep_tag_order(self._order, keys)
        elif self._signature is None:          # 選び直した直後か、並べ替えた直後
            order = keys
        elif signature in self._history:
            order = keep_tag_order(self._history[signature], keys)
        elif external:
            order = keys
        else:
            order = keep_tag_order(self._order, keys, position)
        self._order, self._signature = list(order), signature
        self._history.pop(signature, None)
        self._history[signature] = list(order)
        while len(self._history) > ORDER_HISTORY_LIMIT:
            del self._history[next(iter(self._history))]
        by_key = {usage.key: usage for usage in usages}
        return [by_key[key] for key in order]


__all__ = [
    "NEW_TAGS_FIRST", "NEW_TAGS_LAST", "SelectionOrder", "keep_tag_order",
    "FILTER_ALL", "FILTER_ANY", "FILTER_NOT", "FILTER_XOR", "SelectionTag", "TAG_KEY_CACHE_LIMIT", "TagCount", "TagIndex", "TagKeyCache",
    "filter_items", "summarize_selection",
]
