#!/usr/bin/env python3
"""テストのあとに、画面の部品（Qt のオブジェクト）が循環参照に残っていないかを確かめる（Issue #41）。

使い方（リポジトリの直下で）:
    python tools/check_qt_cycles.py                  # 全テストを、テストのクラスごとに確かめる
    python tools/check_qt_cycles.py tests.test_x     # 一部だけ（モジュール・クラス・テストの名前）

- テストのクラスを 1 つずつ流し、そのあと循環のごみ（参照カウントでは消えず、GC でしか消えないもの）に
  Qt のオブジェクトが残っていれば、クラスの名前と種類を出す。1 つでもあれば終了コード 1。
- テストが失敗した場合も、終了コード 1（循環を確かめる前提が崩れるため）。
- 部品が循環に残ると、GC が「いつ・どのスレッドで」回収するかによって、アプリやテストが落ちることがある
  （v0.14.2 の開発中に見つけた。#40・#41）。普段のテストとは別に、テストを足したときに流す。
"""

from __future__ import annotations

import argparse
import collections
import gc
import io
import os
import sys
import unittest
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))


def qt_objects_left_in_cycles() -> Dict[str, int]:
    """いま循環のごみになっている Qt のオブジェクトを、種類ごとに数える。数えたあと、ごみは実際に回収する。

    ``gc.DEBUG_SAVEALL`` で集めたごみは ``gc.garbage`` に保管されて消えないので、数えたら手放して、もう一度
    回収する（手放さないと、ごみが積み上がって数が増え、プロセスが落ちることがあった）。
    """
    import shiboken6

    old_debug = gc.get_debug()
    gc.set_debug(old_debug | gc.DEBUG_SAVEALL)
    try:
        gc.collect()
    finally:
        gc.set_debug(old_debug)
    counts = collections.Counter(type(o).__name__ for o in gc.garbage
                                 if isinstance(o, shiboken6.Shiboken.Object))
    gc.garbage.clear()
    gc.collect()
    return dict(counts)


def _test_cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _test_cases(test)
        else:
            yield test


def suites_by_class(suite: unittest.TestSuite) -> "collections.OrderedDict[str, unittest.TestSuite]":
    """テストを、テストのクラスごとのスイートに分ける（読み込みに失敗したモジュールも 1 つのクラスとして扱う）。"""
    by_class: "collections.OrderedDict[str, unittest.TestSuite]" = collections.OrderedDict()
    for test in _test_cases(suite):
        name = f"{type(test).__module__}.{type(test).__qualname__}"
        by_class.setdefault(name, unittest.TestSuite()).addTest(test)
    return by_class


def check(suite: unittest.TestSuite) -> Tuple[List[Tuple[str, Dict[str, int]]], List[str]]:
    """クラスごとに流し、(循環が残ったクラスと数, 失敗したクラス) を返す。"""
    leaks: List[Tuple[str, Dict[str, int]]] = []
    failures: List[str] = []
    qt_objects_left_in_cycles()   # 始める前のごみを片付ける
    for name, class_suite in suites_by_class(suite).items():
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(class_suite)
        if not result.wasSuccessful():
            failures.append(name)
        del result, class_suite
        counts = qt_objects_left_in_cycles()
        if counts:
            leaks.append((name, counts))
    return leaks, failures


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", help="確かめるテスト（省略すると全テスト）")
    args = parser.parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.chdir(_ROOT_DIR)
    loader = unittest.defaultTestLoader
    suite = (loader.loadTestsFromNames(args.names) if args.names
             else loader.discover("tests", top_level_dir=str(_ROOT_DIR)))
    classes = len(suites_by_class(suite))
    leaks, failures = check(suite)
    for name, counts in leaks:
        top = ", ".join(f"{kind} {count}" for kind, count in sorted(counts.items(), key=lambda kv: -kv[1])[:5])
        print(f"循環に残った: {name}: {sum(counts.values())} 個（{top}）")
    for name in failures:
        print(f"テストが失敗した: {name}（python -m unittest {name} で詳しく確かめる）")
    print(f"確かめたテストのクラス: {classes}、循環が残ったクラス: {len(leaks)}、失敗したクラス: {len(failures)}")
    return 1 if leaks or failures else 0


if __name__ == "__main__":
    sys.exit(main())
