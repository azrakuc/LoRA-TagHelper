#!/usr/bin/env python3
"""v0.15 段階 1: サムネイルの作成を、A（今の Python）と B（工夫した Python）で測る。

使い方（開発版のリポジトリの直下で）:
    python tools/bench_thumbs.py WORK_DIR --png 1000 --jpg 200 --webp 200 --repeat 5

- A: ui/thumbnails.py の load_thumbnail_pixmap を 1 枚ずつ順に呼ぶ（今のタブ3・4 と同じ）。ディスクのキャッシュはない。
- B: 同じ QImageReader をスレッドで並べて呼び、縮小した画像を PNG のキャッシュに書く。2 回目からはキャッシュを読む。
- Rust の試作（C）は、段階 1 の判断で使わないと決めたので削除した（結果は計画書の 10.6）。
- 「最初の 40 枚」は、一覧の最初の画面が埋まるまで（130 px のカードで、だいたい 1 画面分）。
- 画像は先に作っておく（OS のファイルのキャッシュが効いた状態で、読み込みと縮小の時間を比べる）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import bench_data  # noqa: E402
from PySide6.QtGui import QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from ui.thumbnails import load_scaled_image, load_thumbnail_pixmap  # noqa: E402

BOX = 130
FIRST_SCREEN = 40
THREADS = os.cpu_count() or 4


def thumbs_a(paths):
    return [load_thumbnail_pixmap(p, BOX) for p in paths]


def _b_make(args):
    path, cache_path = args
    image = load_scaled_image(path, BOX)
    if not image.isNull():
        image.save(str(cache_path), "PNG")
    return image


def thumbs_b(paths, cache_paths):
    with ThreadPoolExecutor(THREADS) as pool:
        images = list(pool.map(_b_make, zip(paths, cache_paths)))
    return [QPixmap.fromImage(i) for i in images]


def thumbs_b_cached(cache_paths):
    with ThreadPoolExecutor(THREADS) as pool:
        images = list(pool.map(QImage, [str(p) for p in cache_paths]))
    return [QPixmap.fromImage(i) for i in images]


def median_time(fn, repeat, before=None):
    times = []
    result = None
    for _ in range(repeat):
        if before:
            before()
        started = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - started)
    return statistics.median(times), result


def fmt(seconds):
    if seconds is None:
        return "—"
    if seconds < 0.01:
        return f"{seconds * 1000:.1f} ms"
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.2f} 秒"


def sizes(pixmaps):
    return [(p.width(), p.height()) for p in pixmaps]


def check(name, expected, actual):
    """縮小のしかたが違うので、画素ではなく大きさ（±1 px）だけを比べる。"""
    bad = [i for i, (a, b) in enumerate(zip(expected, actual))
           if abs(a[0] - b[0]) > 1 or abs(a[1] - b[1]) > 1]
    if len(expected) != len(actual) or bad:
        raise SystemExit(f"サムネイルの大きさが A と違います: {name} {bad[:5]}")


def run_format(work_dir, image_format, count, repeat):
    folder = work_dir / f"images_{image_format}_{count}"
    if not folder.exists() or len(list(folder.glob(f"*.{image_format}"))) != count:
        print(f"（{image_format} の画像を {count} 枚作ります）", flush=True)
        shutil.rmtree(folder, ignore_errors=True)
        bench_data.write_images(folder, count, image_format)
    paths = sorted(folder.glob(f"*.{image_format}"))
    cache = work_dir / f"thumb_cache_{image_format}"

    def clear_cache():
        shutil.rmtree(cache, ignore_errors=True)
        cache.mkdir(parents=True)

    cache_paths = [cache / (p.stem + ".png") for p in paths]
    rows = []
    for label, subset in ((f"最初の {FIRST_SCREEN} 枚", slice(0, FIRST_SCREEN)), (f"全 {count:,} 枚", slice(None))):
        ps, cs = paths[subset], cache_paths[subset]
        a_t, a_res = median_time(lambda: thumbs_a(ps), repeat)
        b_t, b_res = median_time(lambda: thumbs_b(ps, cs), repeat, clear_cache)
        check("B", sizes(a_res), sizes(b_res))
        b_ct, _ = median_time(lambda: thumbs_b_cached(cs), repeat)
        rows.append((f"{image_format.upper()} {label}（キャッシュなし）", a_t, b_t))
        rows.append((f"{image_format.upper()} {label}（キャッシュあり）", None, b_ct))
        for row in rows[-2:]:
            print(f"| {row[0]} | " + " | ".join(fmt(x) for x in row[1:]) + " |", flush=True)
    return rows


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # 3.13 以前は、リダイレクト先が CP932 になる
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work_dir", type=Path)
    parser.add_argument("--png", type=int, default=1000)
    parser.add_argument("--jpg", type=int, default=200)
    parser.add_argument("--webp", type=int, default=200)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication([])  # noqa: F841  QPixmap に必要
    print(f"Python {sys.version.split()[0]} / サムネイル {BOX} px / スレッド {THREADS}")
    print("| 処理 | A 今の Python | B 工夫した Python |")
    print("|---|---|---|")
    for image_format, count in (("png", args.png), ("jpg", args.jpg), ("webp", args.webp)):
        if count:
            run_format(args.work_dir, image_format, count, args.repeat)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
