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

from typing import Callable, Iterable, List, Sequence, Set, Tuple, Union

from .dataset import ImageItem
from .tag_dictionary import normalize_tag

MATCH_EXACT = "exact"
MATCH_NORMALIZED = "normalized"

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
    raise ValueError(f"不明な一致判定です: {match!r}")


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
                   match: Match = MATCH_NORMALIZED) -> Additions:
    """各画像に追加されるタグ（まだ付いていないものだけ）を計算する。何も変えない。

    追加されるタグがある画像だけを返す。
    """
    key = tag_key_function(match)
    wanted = unique_tags(tags, match)
    plan: Additions = []
    for item in items:
        present = {key(tag) for tag in item.current_tags}
        additions = [tag for tag in wanted if key(tag) not in present]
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


def remove_tags(items: Sequence[ImageItem], tags: Iterable[str],
                match: Match = MATCH_NORMALIZED, *, keep_original: bool = False) -> List[ImageItem]:
    """指定したタグ（match で同じとみなすものすべて）を取り除く。変更した画像を返す。

    keep_original=True のときは、元のキャプション（original_tags）にあったタグは残す
    （AIタグ補完で「追加したタグだけを外す」ため）。
    """
    key = tag_key_function(match)
    targets = {key(tag) for tag in tags}
    targets.discard("")
    changed = []
    for item in items:
        protected = {key(tag) for tag in item.original_tags} if keep_original else set()
        kept = [tag for tag in item.current_tags if key(tag) not in targets or key(tag) in protected]
        if kept != item.current_tags:
            item.current_tags = kept
            changed.append(item)
    return changed


def replace_tag(items: Sequence[ImageItem], old: str, new: str,
                match: Match = MATCH_NORMALIZED) -> List[ImageItem]:
    """old と同じタグ（すべての表記）を new に置き換える。変更した画像を返す。

    - 最初に見つかった位置に new を1つだけ入れ、残りの old は取り除く。
    - その画像に new と同じタグ（old とは別のタグ）がすでにある場合は、old を取り除くだけにする
      （new を重複させない）。
    """
    key = tag_key_function(match)
    old_key, new_key = key(old), key(new)
    changed = []
    for item in items:
        if not any(key(tag) == old_key for tag in item.current_tags):
            continue
        inserted = new_key != old_key and any(key(tag) == new_key for tag in item.current_tags)
        replaced = []
        for tag in item.current_tags:
            if key(tag) == old_key:
                if not inserted:
                    replaced.append(new)
                    inserted = True
            else:
                replaced.append(tag)
        if replaced != item.current_tags:
            item.current_tags = replaced
            changed.append(item)
    return changed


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
    key = tag_key_function(match)
    keys = {key(tag) for tag in tags}
    keys.discard("")
    if not items:
        return set()
    for item in items:
        keys &= {key(tag) for tag in item.current_tags}
        if not keys:
            break
    return keys


__all__ = [
    "MATCH_EXACT",
    "MATCH_NORMALIZED",
    "add_tags",
    "plan_additions",
    "remove_tags",
    "replace_tag",
    "set_tags",
    "tag_key_function",
    "tags_on_every_item",
    "unique_tags",
]
