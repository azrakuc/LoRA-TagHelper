"""画像のタグリストを書き換える操作（追加・削除・置換・置き換え）をまとめたもの（Issue #1）。

画面（View）はタグリストを直接書き換えず、ここの関数を呼ぶ。Undo は呼び出し側で
``with undo_stack.record(dataset):`` によって積む（ここでは扱わない）。

一致判定（「同じタグか」の判断）は match で指定する:

- ``"normalized"``（MATCH_NORMALIZED、既定）: core.tag_dictionary.normalize_tag で比べる。
  大文字・小文字、アンダースコアと空白、連続した空白の違いを無視する（``Smile`` と ``smile``、
  ``long_hair`` と ``long hair`` は同じタグ）。タグの追加（タブ2・4・6）と、タブ6の削除・置換で使う。
- ``"exact"``（MATCH_EXACT）: 文字列が完全に一致するときだけ同じタグとする。
  問答無用の削除タグ・要チェックタグの削除で使う（README の「完全一致のみ」）。
- 関数: タグ → 比較用のキー。AIタグ補完は Danbooru 形式（core.ai_assist.to_booru）を渡す。

追加するタグの表記は、呼び出し側が渡したものをそのまま使う（AIタグ補完は、データセットの
表記に変換してから渡す）。
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

from .dataset import ImageItem
from .tag_dictionary import normalize_tag
from core.i18n import tr

if TYPE_CHECKING:   # tag_index が tag_edit_service を読み込むので、実行時には読み込まない
    from .tag_index import TagKeyCache

MATCH_EXACT = "exact"
MATCH_NORMALIZED = "normalized"

# add_tags_at の追加する位置（番号で指定することもできる）
POSITION_START = "start"
POSITION_END = "end"

Match = Union[str, Callable[[str], str]]
Additions = List[Tuple[ImageItem, List[str]]]


def tag_key_function(match: Match = MATCH_NORMALIZED) -> Callable[[str], str]:
    """match に対応する「タグ → 比較用キー」の関数を返す。"""
    if callable(match):
        return match
    if match == MATCH_EXACT:
        return lambda tag: tag
    if match == MATCH_NORMALIZED:
        return normalize_tag
    raise ValueError(tr("不明な一致判定です: {match!r}", match=match))


def _usable_cache(cache: "Optional[TagKeyCache]", match: Match) -> "Optional[TagKeyCache]":
    """TagKeyCache（正規化したキーの集合を覚える）は、match が MATCH_NORMALIZED のときだけ使える。

    ``cache`` を渡すと、「その画像にあるか」を、画像ごとにタグを 1 つずつ調べずに、覚えたキーの集合で調べる
    （1 万枚の全画像の追加・削除・置き換えで数百 ms 減る）。結果は渡さないときと同じ。
    """
    return cache if match == MATCH_NORMALIZED else None


class _KeyMemo(dict):
    """タグ → キーを、同じ表記は 1 回だけ求める。``memo[tag]`` で引く。

    1 万枚では同じ表記が何十万回も出てくるので、関数を呼ぶより、辞書で引くほうが速い（v0.14.2）。
    """

    def __init__(self, key: Callable[[str], str]):
        super().__init__()
        self._key = key

    def __missing__(self, tag: str) -> str:
        result = self[tag] = self._key(tag)
        return result


def unique_tags(tags: Iterable[str], match: Match = MATCH_NORMALIZED) -> List[str]:
    """同じタグ（match で判定）の2回目以降と、空のタグを除く。順序と最初の表記は保つ。"""
    key = tag_key_function(match)
    seen: Set[str] = set()
    result = []
    for tag in tags:
        text = tag.strip()
        k = key(text) if text else ""
        if k and k not in seen:
            seen.add(k)
            result.append(text)
    return result


def plan_additions(items: Sequence[ImageItem], tags: Iterable[str],
                   match: Match = MATCH_NORMALIZED, cache: "Optional[TagKeyCache]" = None) -> Additions:
    """各画像に追加されるタグ（まだ付いていないものだけ）を計算する。何も変えない。

    追加されるタグがある画像だけを返す。cache は ``_usable_cache`` を参照。
    """
    key = _KeyMemo(tag_key_function(match))
    wanted = unique_tags(tags, match)
    plan: Additions = []
    cache = _usable_cache(cache, match)
    if cache is not None:
        wanted_keys = [(tag, cache.key_of[tag]) for tag in wanted]
        for item in items:
            present = cache.keys(item.current_tags).keys
            additions = [tag for tag, tag_key in wanted_keys if tag_key not in present]
            if additions:
                plan.append((item, additions))
        return plan
    for item in items:
        present = {key[tag] for tag in item.current_tags}
        additions = [tag for tag in wanted if key[tag] not in present]
        if additions:
            plan.append((item, additions))
    return plan


def add_tags(items: Sequence[ImageItem], tags: Iterable[str],
             match: Match = MATCH_NORMALIZED) -> Additions:
    """まだ付いていないタグを末尾に追加する。既存のタグは変えない。

    戻り値は (変更した画像, 追加したタグ) の一覧（変更がない画像は含まない）。
    タグを追加した画像は、保存時に txt を書く対象として has_txt を立てる。
    """
    plan = plan_additions(items, tags, match)
    for item, additions in plan:
        item.current_tags.extend(additions)
        item.has_txt = True
    return plan


def add_tags_at(items: Sequence[ImageItem], tags: Iterable[str], position: Union[str, int] = POSITION_END,
                match: Match = MATCH_NORMALIZED, cache: "Optional[TagKeyCache]" = None) -> Additions:
    """まだ付いていないタグを、指定した位置にまとめて追加する（タグエディタ、v0.15）。

    position は POSITION_START（先頭）・POSITION_END（末尾）か、番号（0 始まり。その位置の前に入れる。
    範囲の外なら末尾）。付いているタグは飛ばし、既存のタグの順は変えない。戻り値は add_tags と同じ。
    """
    if not (position in (POSITION_START, POSITION_END) or _is_index(position)):
        raise ValueError(tr("不明な追加の位置です: {position!r}", position=position))
    plan = plan_additions(items, tags, match, cache)
    for item, additions in plan:
        tags_now = item.current_tags
        if position == POSITION_START:
            index = 0
        elif position == POSITION_END or not 0 <= position <= len(tags_now):
            index = len(tags_now)
        else:
            index = position
        tags_now[index:index] = additions
        item.has_txt = True
    return plan


def _is_index(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def remove_tags(items: Sequence[ImageItem], tags: Iterable[str],
                match: Match = MATCH_NORMALIZED, *, keep_original: bool = False,
                cache: "Optional[TagKeyCache]" = None) -> List[ImageItem]:
    """指定したタグ（match で同じとみなすものすべて）を取り除く。変更した画像を返す。

    keep_original=True のときは、元のキャプション（original_tags）にあったタグは残す
    （AIタグ補完で「追加したタグだけを外す」ため）。
    """
    key = _KeyMemo(tag_key_function(match))
    targets = {key[tag] for tag in tags}
    targets.discard("")
    changed = []
    cache = _usable_cache(cache, match)
    for item in items:
        if cache is not None and targets.isdisjoint(cache.keys(item.current_tags).keys):
            continue    # 消すタグがない画像（ほとんどの画像）は、タグを 1 つずつ調べない
        protected = {key[tag] for tag in item.original_tags} if keep_original else set()
        kept = [tag for tag in item.current_tags if key[tag] not in targets or key[tag] in protected]
        if kept != item.current_tags:
            item.current_tags = kept
            changed.append(item)
    return changed


def replace_tag(items: Sequence[ImageItem], old: str, new: str,
                match: Match = MATCH_NORMALIZED, cache: "Optional[TagKeyCache]" = None) -> List[ImageItem]:
    """old と同じタグ（すべての表記）を new に置き換える。変更した画像を返す。

    - 最初に見つかった位置に new を1つだけ入れ、残りの old は取り除く。
    - その画像に new と同じタグ（old とは別のタグ）がすでにある場合は、old を取り除くだけにする
      （new を重複させない）。
    """
    key = _KeyMemo(tag_key_function(match))
    old_key, new_key = key[old], key[new]
    changed = []
    cache = _usable_cache(cache, match) if old_key else None    # 空のキーは、集合には入っていない
    for item in items:
        if cache is not None and old_key not in cache.keys(item.current_tags).keys:
            continue
        if not any(key[tag] == old_key for tag in item.current_tags):
            continue
        inserted = new_key != old_key and any(key[tag] == new_key for tag in item.current_tags)
        replaced = []
        for tag in item.current_tags:
            if key[tag] == old_key:
                if not inserted:
                    replaced.append(new)
                    inserted = True
            else:
                replaced.append(tag)
        if replaced != item.current_tags:
            item.current_tags = replaced
            changed.append(item)
    return changed


def remove_tag_from_item(item: ImageItem, tag: str, match: Match = MATCH_NORMALIZED) -> bool:
    """1 枚の画像から、tag と同じタグ（すべての表記）を取り除く。変わったら True（タグエディタ、v0.15）。"""
    return bool(remove_tags([item], [tag], match))


def move_tag(item: ImageItem, tag: str, offset: int, match: Match = MATCH_NORMALIZED) -> bool:
    """1 枚の画像の中で、tag と同じタグ（最初に見つかったもの）を offset だけ動かす（-1 で 1 つ上）。

    行き先が範囲の外なら（端のタグをさらに外へ）何もしない。変わったら True（タグエディタ、v0.15）。
    """
    key = tag_key_function(match)
    target = key(tag.strip())
    if not target or not offset:
        return False
    index = next((i for i, current in enumerate(item.current_tags) if key(current) == target), None)
    if index is None:
        return False
    destination = index + offset
    if not 0 <= destination < len(item.current_tags):
        return False
    moved = item.current_tags.pop(index)
    item.current_tags.insert(destination, moved)
    return True


def set_tags(item: ImageItem, tags: Sequence[str]) -> bool:
    """キャプションの直接編集で、タグリストを丸ごと置き換える。変わったら True。"""
    new_tags = list(tags)
    if new_tags == item.current_tags:
        return False
    item.current_tags = new_tags
    return True


def tags_on_every_item(items: Sequence[ImageItem], tags: Iterable[str],
                       match: Match = MATCH_NORMALIZED) -> Set[str]:
    """tags のうち、items のすべての画像に付いているもののキーを返す。

    タブ6では、データセット全体に付いている共通タグ（トリガーワードなど）を誤って消さないよう、
    削除の前にこれで確かめる。items が空なら空集合。
    """
    key = _KeyMemo(tag_key_function(match))
    keys = {key[tag] for tag in tags}
    keys.discard("")
    if not items:
        return set()
    for item in items:
        keys &= {key[tag] for tag in item.current_tags}
        if not keys:
            break
    return keys


def added_since_saved(item: ImageItem, cache: "TagKeyCache") -> frozenset:
    """item の今のタグのうち、保存されている txt（original_tags）にないもののキー（Dev #12）。

    タグの比べ方は cache のとおり（大文字・小文字、``_`` と空白の違いは同じタグ）。並べ替えただけなら空。
    """
    if item.current_tags == item.original_tags:     # ほとんどの画像は、変わっていない
        return frozenset()
    return cache.keys(item.current_tags).keys - cache.keys(item.original_tags).keys


@dataclass
class TagUsage:
    """データセット内の1つのタグ（match で同じとみなす表記をまとめたもの）の使われ方。"""
    key: str
    variants: List[str]                  # 実際の表記（並べ替え済み）
    category: str                        # 分類（classify に最初の表記を渡した結果）
    items: List[ImageItem] = field(default_factory=list)  # このタグが付いている画像（データセットの順）

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def label(self) -> str:
        return " / ".join(self.variants)


def tag_usage(items: Sequence[ImageItem], classify: Optional[Callable[[str], str]] = None,
              match: Match = MATCH_NORMALIZED) -> List[TagUsage]:
    """items 全体のタグを集計する（タブ2「不要タグ削除」の一覧）。

    同じタグ（match で判定）の表記はまとめ、付いている画像の少ない順、同数ならキーの順に返す。
    classify（タグ → カテゴリID）を渡すと category を埋める（渡さなければ空文字）。
    """
    key = tag_key_function(match)
    variants: Dict[str, Set[str]] = {}

    def key_of_text(tag: str) -> str:
        text = tag.strip()
        k = key(text) if text else ""
        if k:
            variants.setdefault(k, set()).add(text)
        return k

    # 同じ表記は、キーを 1 回だけ求める（1 万枚では、同じ表記が何十万回も出てくる）
    memo = _KeyMemo(key_of_text)
    items_of: Dict[str, List[ImageItem]] = {}
    for item in items:
        keys = {memo[tag] for tag in item.current_tags}   # 同じ画像の表記ゆれ・重複は 1 つと数える
        keys.discard("")
        for k in keys:
            holders = items_of.get(k)
            if holders is None:
                items_of[k] = [item]
            else:
                holders.append(item)
    usages = []
    for k, holders in items_of.items():
        tag_variants = sorted(variants[k])
        usages.append(TagUsage(k, tag_variants, classify(tag_variants[0]) if classify else "", holders))
    return sorted(usages, key=lambda u: (u.count, u.key))


def remove_tags_with_history(items: Sequence[ImageItem], tags: Iterable[str],
                             match: Match = MATCH_NORMALIZED) -> List[Dict[str, Any]]:
    """tags を items から取り除き、削除履歴（タブ5）に残すレコードを返す。

    タブ2の削除（TagCleaner.apply_action_to_tag）と同じ形式で、消えた表記ごとに1件作る。
    消した表記は画像の deleted_tags にも記録する（タブ3の変更確認で使う）。
    """
    key = _KeyMemo(tag_key_function(match))
    targets = {key[tag] for tag in tags}
    targets.discard("")
    records: List[Dict[str, Any]] = []
    for item in items:
        removed = [tag for tag in item.current_tags if key[tag] in targets]
        if not removed:
            continue
        before = item.current_caption
        item.current_tags = [tag for tag in item.current_tags if key[tag] not in targets]
        after = item.current_caption
        for tag in unique_tags(removed, MATCH_EXACT):
            if tag not in item.deleted_tags:
                item.deleted_tags.append(tag)
            records.append({
                "filename": item.filename,
                "deleted_tag": tag,
                "before_caption": before,
                "after_caption": after,
                "is_checked": item.is_checked,
            })
    return records


__all__ = [
    "MATCH_EXACT",
    "MATCH_NORMALIZED",
    "POSITION_END",
    "POSITION_START",
    "add_tags",
    "add_tags_at",
    "added_since_saved",
    "move_tag",
    "plan_additions",
    "remove_tag_from_item",
    "remove_tags",
    "remove_tags_with_history",
    "replace_tag",
    "set_tags",
    "TagUsage",
    "tag_key_function",
    "tag_usage",
    "tags_on_every_item",
    "unique_tags",
]
