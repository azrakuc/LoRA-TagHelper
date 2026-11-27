#!/usr/bin/env python3
"""v0.15 段階 1: 読み込み・集計・まとめての編集を、A（今の Python）と B（工夫した Python）で測る。
段階 3 の TagIndex（編集のあとの全タグの件数の数え直し）も、最後に測る。

使い方（開発版のリポジトリの直下で）:
    python tools/bench_core.py WORK_DIR --images 1000 10000 --repeat 5

- WORK_DIR に仮のデータセット（tools/bench_data.py）を作る。「初めて読む」測定では、毎回ファイルを作り直す。
- 各処理を repeat 回測り、真ん中の値を出す。B の結果は、A と同じかを毎回確かめる（違えば止める）。
- Rust の試作（C）は、段階 1 の判断で使わないと決めたので削除した（結果は計画書の 10.6）。
"""

from __future__ import annotations

import argparse
import os
import random
import shutil
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import bench_data  # noqa: E402
from core.dataset import DatasetModel, ImageItem, list_image_files  # noqa: E402
from core.tag_dictionary import normalize_tag  # noqa: E402
from core.tag_edit_service import add_tags, remove_tags, replace_tag, tag_usage  # noqa: E402
from core.tag_index import TagIndex  # noqa: E402
from core.tag_parser import parse_tags  # noqa: E402
from core.undo_stack import UndoStack  # noqa: E402

READ_THREADS = 16
SELECTION_SIZE = 2000


# ---------------------------------------------------------------- B: 工夫した Python

def _read_caption(path: Path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    return parse_tags(text.strip())


def _make_item(image_path: Path, root: Path, tags) -> ImageItem:
    """ImageItem と同じ属性を、ファイルを読まずに作る（読み込みは別に並列で済ませる）。"""
    item = ImageItem.__new__(ImageItem)
    item.image_path = image_path
    item.txt_path = image_path.with_suffix(".txt")
    item.relative_path = image_path.relative_to(root)
    item.has_txt = tags is not None
    tags = tags or []
    item.original_caption = ", ".join(tags)
    item.original_tags = tags
    item.current_tags = list(tags)
    item.is_checked = False
    item.deleted_tags = []
    item.removed_always_tags = []
    return item


def _txt_names(folder: Path) -> set:
    with os.scandir(folder) as entries:
        return {e.name for e in entries if e.name.endswith(".txt")}


def load_b(folder: Path) -> list:
    images = list_image_files(folder)
    txts = _txt_names(folder)
    targets = [p.with_suffix(".txt") for p in images]
    with ThreadPoolExecutor(READ_THREADS) as pool:
        tag_lists = list(pool.map(lambda t: _read_caption(t) if t.name in txts else None, targets))
    return [_make_item(p, folder, tags) for p, tags in zip(images, tag_lists)]


class KeyMemo(dict):
    """正規化の結果を覚える（同じ表記は 1 回だけ normalize_tag を呼ぶ）。"""

    def __missing__(self, tag):
        key = self[tag] = normalize_tag(tag)
        return key


class PyTagIndex:
    """タグを番号にした索引。画像ごとのキー番号（重複なし、出てきた順）と、キーごとの画像の一覧を持つ。"""

    def __init__(self, tag_lists, memo: KeyMemo):
        self.memo = memo
        self.key_ids: dict = {}
        self.keys: list = []
        self.images: list = []
        self.postings: list = []
        for image, tags in enumerate(tag_lists):
            ids = {}
            for tag in tags:
                key = memo[tag]
                if not key:
                    continue
                kid = self.key_ids.get(key)
                if kid is None:
                    kid = self.key_ids[key] = len(self.keys)
                    self.keys.append(key)
                    self.postings.append([])
                if kid not in ids:
                    ids[kid] = None
                    self.postings[kid].append(image)
            self.images.append(list(ids))

    def usage(self):
        result = [(self.keys[k], len(p)) for k, p in enumerate(self.postings) if p]
        result.sort(key=lambda r: (r[1], r[0]))
        return result

    def selection(self, indices):
        counts: dict = {}
        get = counts.get
        for i in indices:
            for k in self.images[i]:
                counts[k] = get(k, 0) + 1
        result = [(self.keys[k], c) for k, c in counts.items()]
        result.sort(key=lambda r: (-r[1], r[0]))
        return result

    def filter(self, tags, all_: bool):
        ids = [self.key_ids.get(self.memo[t]) for t in tags]
        if all_:
            if None in ids:
                return []
            sets = sorted((self.postings[k] for k in ids), key=len)
            result = set(sets[0])
            for s in sets[1:]:
                result &= set(s)
            return sorted(result)
        result = set()
        for k in ids:
            if k is not None:
                result.update(self.postings[k])
        return sorted(result)

    def remove_key(self, tag):
        kid = self.key_ids.get(self.memo[tag])
        if kid is None:
            return []
        images, self.postings[kid] = self.postings[kid], []
        for i in images:
            self.images[i].remove(kid)
        return images


# ---------------------------------------------------------------- 測り方

def measure(fn: Callable, repeat: int, setup: Callable | None = None):
    """setup()（測らない）→ fn(準備したもの) を repeat 回。真ん中の値（秒）と、最後の結果を返す。"""
    times = []
    result = None
    for _ in range(repeat):
        prepared = setup() if setup else None
        started = time.perf_counter()
        result = fn(prepared) if setup else fn()
        times.append(time.perf_counter() - started)
    return statistics.median(times), result


def fmt(seconds: float) -> str:
    if seconds < 0.01:
        return f"{seconds * 1000:.1f} ms"
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.2f} 秒"


def report(count: int, name: str, a=None, b=None):
    cells = [fmt(x) if x is not None else "—" for x in (a, b)]
    print(f"| {count:,} | {name} | " + " | ".join(cells) + " |", flush=True)


def tags_of(items):
    return [item.current_tags for item in items]


def check(name: str, expected, actual):
    if expected != actual:
        raise SystemExit(f"結果が A と違います: {name}")


def rewrite_captions(folder: Path, count: int):
    if folder.exists():
        shutil.rmtree(folder)
    bench_data.write_captions(folder, count)


def run(work_dir: Path, count: int, repeat: int, cold_repeat: int):
    folder = work_dir / f"captions_{count}"
    rng = random.Random(3)

    # 1. 読み込み（初めて）: 毎回ファイルを作り直す
    a_cold, a_items = measure(lambda d: DatasetModel(str(folder)).items, cold_repeat,
                              lambda: rewrite_captions(folder, count))
    b_cold, b_items = measure(lambda d: load_b(folder), cold_repeat, lambda: rewrite_captions(folder, count))
    check("読み込み B", tags_of(a_items), tags_of(b_items))
    report(count, "読み込み（初めて）", a_cold, b_cold)

    # 2. 読み込み（2 回目）
    a_warm, _ = measure(lambda: DatasetModel(str(folder)).items, repeat)
    b_warm, _ = measure(lambda: load_b(folder), repeat)
    report(count, "読み込み（2 回目）", a_warm, b_warm)

    items = DatasetModel(str(folder)).items
    lists = tags_of(items)
    memo = KeyMemo()

    # 3. 索引を作る（B だけ。読み込みの直後に 1 回）
    b_build, _ = measure(lambda: PyTagIndex(lists, KeyMemo()), repeat)
    b_index = PyTagIndex(lists, memo)
    report(count, "索引を作る（読み込みのあと 1 回）", None, b_build)

    # 4. 全体の集計
    def usage_a():
        return [(u.key, u.count) for u in tag_usage(items)]
    a_t, a_usage = measure(usage_a, repeat)
    b_t, b_usage = measure(b_index.usage, repeat)
    check("集計 B", a_usage, b_usage)
    report(count, "全体の集計（タグごとの画像数）", a_t, b_t)

    # 5. 選んだ画像の集計（タグの欄に出す数）
    for size in sorted({min(SELECTION_SIZE, count), count}):
        selected = sorted(rng.sample(range(count), size))

        def selection_a():
            result = [(u.key, u.count) for u in tag_usage([items[i] for i in selected])]
            result.sort(key=lambda r: (-r[1], r[0]))
            return result
        a_t, a_sel = measure(selection_a, repeat)
        b_t, b_sel = measure(lambda: b_index.selection(selected), repeat)
        check("選択 B", a_sel, b_sel)
        report(count, f"{size:,} 枚を選んだときの集計", a_t, b_t)

    # 6. 絞り込み（AND 2 つ / OR 3 つ）
    popular = [key for key, _n in a_usage[-40:]]
    for label, tags, all_ in (("絞り込み AND（2 タグ）", popular[-2:], True), ("絞り込み OR（3 タグ）", popular[:3], False)):
        def filter_a():
            keys = {normalize_tag(t) for t in tags}
            hit = []
            for i, item in enumerate(items):
                present = {normalize_tag(t) for t in item.current_tags}
                if (keys <= present) if all_ else (keys & present):
                    hit.append(i)
            return hit
        a_t, a_hit = measure(filter_a, repeat)
        b_t, b_hit = measure(lambda: b_index.filter(tags, all_), repeat)
        check(label + " B", a_hit, b_hit)
        report(count, label, a_t, b_t)

    # 7. まとめての編集と Undo の記録。毎回、新しいデータセットに対して行う
    target = popular[-1]          # 多くの画像に付いているタグ
    replacement = "bench replacement tag"
    selected = sorted(rng.sample(range(count), min(SELECTION_SIZE, count)))

    def fresh():
        fresh_items = [_make_item(i.image_path, folder, list(i.original_tags)) for i in items]
        dataset = DatasetModel()
        dataset.folder_path = folder
        dataset.items = fresh_items
        fresh_memo = KeyMemo(memo)
        return dataset, fresh_memo, PyTagIndex(tags_of(fresh_items), fresh_memo)

    def edit_a(op):
        def run_a(prepared):
            dataset = prepared[0]
            stack = UndoStack()
            with stack.record(dataset):
                op(dataset.items)
            return tags_of(dataset.items)
        return run_a

    def edit_indexed(op):
        def run_indexed(prepared):
            dataset, fresh_memo, index = prepared
            undo = []          # 差分の Undo: (画像, 前のタグ) を、変わった画像の分だけ
            op(dataset.items, fresh_memo, index, undo)
            return tags_of(dataset.items)
        return run_indexed

    def remove_indexed(items_, memo_, index, undo):
        key = memo_[target]
        for i in index.remove_key(target):
            item = items_[i]
            undo.append((item, item.current_tags))
            item.current_tags = [t for t in item.current_tags if memo_[t] != key]

    def replace_indexed(items_, memo_, index, undo):
        # 置き換えは除去と同じ画像だけを見る（索引の更新は除去で代える。測定用の簡略化）
        old_key, new_key = memo_[target], memo_[replacement]
        for i in index.remove_key(target):
            item = items_[i]
            undo.append((item, item.current_tags))
            inserted = new_key != old_key and any(memo_[t] == new_key for t in item.current_tags)
            new_tags = []
            for t in item.current_tags:
                if memo_[t] == old_key:
                    if not inserted:
                        new_tags.append(replacement)
                        inserted = True
                else:
                    new_tags.append(t)
            item.current_tags = new_tags

    def add_indexed(items_, memo_, index, undo):
        key = memo_[replacement]
        for i in selected:
            item = items_[i]
            if all(memo_[t] != key for t in item.current_tags):
                undo.append((item, item.current_tags))
                item.current_tags = item.current_tags + [replacement]
                item.has_txt = True

    edits = (
        ("全画像から 1 タグを除去 + Undo の記録", lambda its: remove_tags(its, [target]), remove_indexed),
        ("全画像で 1 タグを置き換え + Undo の記録", lambda its: replace_tag(its, target, replacement), replace_indexed),
        (f"{len(selected):,} 枚に 1 タグを追加 + Undo の記録",
         lambda its: add_tags([its[i] for i in selected], [replacement]), add_indexed),
    )
    for label, op_a, op_indexed in edits:
        a_t, a_res = measure(edit_a(op_a), repeat, fresh)
        b_t, b_res = measure(edit_indexed(op_indexed), repeat, fresh)
        check(label + " B", a_res, b_res)
        report(count, label, a_t, b_t)

    run_tag_index(count, items, rng, repeat)


def run_tag_index(count: int, items: list, rng: random.Random, repeat: int):
    """段階 3 の TagIndex: 編集のあとの数え直し。A は全部を数え直す tag_usage、B は TagIndex.sync。"""
    def counts_a():
        return sorted(((u.key, u.count) for u in tag_usage(items)), key=lambda e: (-e[1], e[0]))

    def counts_b(index):
        return [(e.key, e.count) for e in index.tag_counts()]

    b_t, _ = measure(lambda: TagIndex().sync(items), repeat)
    report(count, "TagIndex を作る（読み込みのあと 1 回）", None, b_t)
    index = TagIndex()
    index.sync(items)
    for edited in (1, 100):
        def edit():
            for item in rng.sample(items, edited):
                item.current_tags = item.current_tags[1:] + ["bench_tag"]
        b_t, _ = measure(lambda d: index.sync(items), repeat, edit)
        a_t, a_res = measure(counts_a, repeat)     # B の準備で画像を変えるので、A はあとで数える
        check("TagIndex", a_res, counts_b(index))
        report(count, f"編集のあとの全タグの件数（{edited} 枚を変えた）", a_t, b_t)
    b_t, b_res = measure(index.tag_counts, repeat)
    report(count, "全タグの一覧を作る（件数の多い順）", None, b_t)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # 3.13 以前は、リダイレクト先が CP932 になる
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--images", type=int, nargs="+", default=[1000, 10000])
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--cold-repeat", type=int, default=None, help="初めて読む測定の回数（既定は --repeat）")
    args = parser.parse_args(argv)
    print(f"Python {sys.version.split()[0]} / 読み込みのスレッド {READ_THREADS}")
    print("| 枚数 | 処理 | A 今の Python | B 工夫した Python |")
    print("|---|---|---|---|")
    for count in args.images:
        run(args.work_dir, count, args.repeat, args.cold_repeat or args.repeat)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
