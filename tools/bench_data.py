#!/usr/bin/env python3
"""v0.15 の測定（段階 1）で使う、仮のデータセットを作る。開発版でだけ使う。

使い方（リポジトリの直下で）:
    python tools/bench_data.py captions OUT_DIR --images 10000      # 空の画像と txt
    python tools/bench_data.py images OUT_DIR --images 1000 --format png

- キャプションは、実際のデータセットに近い形にする: 1 枚のタグ数は平均 36（0〜99、1 割弱は空）、
  タグの出方は Zipf 分布（よく使うタグほど多い）。1 割ほどの出現は、表記ゆれ（大文字・アンダースコア）にする。
- 画像は 1024×1024（実際のデータセットで最も多い大きさ）。PNG は 1 枚 500 KB 前後になるよう、
  なめらかな模様に雑音を混ぜる。
- 同じ seed なら、同じ内容になる（ファイルを作り直して「初めて読む」測定をするため）。
"""

from __future__ import annotations

import argparse
import bisect
import itertools
import random
import sys
from pathlib import Path

VOCABULARY_SIZE = 5000
ZIPF_EXPONENT = 0.95
MEAN_TAGS = 39  # 空のキャプションと上下の切り捨てで、平均が 36 前後になる
SD_TAGS = 18
MAX_TAGS = 99
EMPTY_RATIO = 0.08
VARIANT_RATIO = 0.10
IMAGE_SIZE = 1024
_SYLLABLES = ["ka", "mi", "ro", "su", "te", "na", "ri", "lo", "ve", "sh", "or", "an", "el", "ub", "iz", "po"]


def vocabulary(size: int = VOCABULARY_SIZE, seed: int = 1) -> list[str]:
    rng = random.Random(seed)
    words: list[str] = []
    seen: set[str] = set()
    while len(words) < size:
        parts = ["".join(rng.choice(_SYLLABLES) for _ in range(rng.randint(2, 3))) for _ in range(rng.choice((1, 2, 2, 3)))]
        word = " ".join(parts)
        if word not in seen:
            seen.add(word)
            words.append(word)
    return words


def _variant(tag: str, rng: random.Random) -> str:
    choice = rng.random()
    if choice < 0.5:
        return tag.replace(" ", "_")
    if choice < 0.8:
        return tag.title()
    return tag.upper()


def captions(count: int, seed: int = 7) -> list[str]:
    """count 枚分のキャプション（カンマ区切り）を返す。"""
    rng = random.Random(seed)
    words = vocabulary(VOCABULARY_SIZE)
    cumulative = list(itertools.accumulate(1 / (rank ** ZIPF_EXPONENT) for rank in range(1, len(words) + 1)))
    total = cumulative[-1]
    result = []
    for _ in range(count):
        if rng.random() < EMPTY_RATIO:
            result.append("")
            continue
        wanted = max(1, min(MAX_TAGS, round(rng.gauss(MEAN_TAGS, SD_TAGS))))
        picked: dict[int, None] = {}
        while len(picked) < wanted:
            picked[bisect.bisect_left(cumulative, rng.random() * total)] = None
        tags = [words[i] if rng.random() >= VARIANT_RATIO else _variant(words[i], rng) for i in picked]
        result.append(", ".join(tags))
    return result


def write_captions(out_dir: Path, count: int, seed: int = 7) -> None:
    """空の画像ファイル（読み込みでは中身を見ない）と txt を作る。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    for index, caption in enumerate(captions(count, seed)):
        stem = out_dir / f"{index:06d}"
        stem.with_suffix(".png").write_bytes(b"")
        stem.with_suffix(".txt").write_text(caption, encoding="utf-8")


def write_images(out_dir: Path, count: int, image_format: str, seed: int = 11) -> None:
    from PIL import Image, ImageFilter

    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    gradient = Image.linear_gradient("L").resize((IMAGE_SIZE, IMAGE_SIZE))
    for index in range(count):
        noise = Image.effect_noise((IMAGE_SIZE, IMAGE_SIZE), rng.uniform(10, 20)).filter(ImageFilter.GaussianBlur(1.5))
        channels = [gradient.rotate(rng.randint(0, 359)), noise, gradient.transpose(Image.Transpose.FLIP_LEFT_RIGHT)]
        rng.shuffle(channels)
        image = Image.merge("RGB", channels)
        path = out_dir / f"{index:06d}.{image_format}"
        if image_format == "png":
            image.save(path, optimize=False)
        elif image_format == "jpg":
            image.save(path, quality=92)
        elif image_format == "webp":
            image.save(path, quality=90)
        else:
            raise ValueError(image_format)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=("captions", "images"))
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--images", type=int, default=1000)
    parser.add_argument("--format", default="png", choices=("png", "jpg", "webp"))
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)
    if args.kind == "captions":
        write_captions(args.out_dir, args.images, args.seed)
    else:
        write_images(args.out_dir, args.images, args.format, args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
