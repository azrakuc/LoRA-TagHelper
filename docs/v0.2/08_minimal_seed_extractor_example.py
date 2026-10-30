#!/usr/bin/env python3
"""
最小のタグ抽出サンプル

目的:
- 公開データからタグを取得する
- 1〜5カテゴリに対応する候補だけを抽出する
- 辞書にないタグは other として保留できるようにする
- まずは dry-run で確認し、正式辞書には反映しない

使い方:
    python 08_minimal_seed_extractor_example.py --input ./sample_tags.json --output ./seed_tags.json
    python 08_minimal_seed_extractor_example.py --input ./sample_tags.json --dry-run
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


CATEGORY_MAP = {
    "trigger": {
        "keywords": [
            "1girl", "solo", "girl", "boy", "male", "female",
            "portrait", "full_body", "front_view", "side_view"
        ]
    },
    "body": {
        "keywords": [
            "hair", "eyes", "eye", "face", "skin", "lips",
            "bangs", "long_hair", "short_hair", "blonde_hair"
        ]
    },
    "outfit": {
        "keywords": [
            "dress", "shirt", "pants", "skirt", "coat",
            "hat", "gloves", "boots", "jacket", "uniform"
        ]
    },
    "expression": {
        "keywords": [
            "smile", "angry", "blush", "sad", "surprised",
            "open_mouth", "laugh", "crying"
        ]
    },
    "camera": {
        "keywords": [
            "close-up", "upskirt", "from_above", "from_side",
            "from_below", "angle", "viewpoint", "wide_shot"
        ]
    },
    "other": {
        "keywords": []
    },
}


def normalize_tag(tag: str) -> str:
    return tag.strip().lower().replace("_", " ")


def infer_category(tag: str) -> str:
    normalized = normalize_tag(tag)
    for category, config in CATEGORY_MAP.items():
        if category == "other":
            continue
        for keyword in config["keywords"]:
            if keyword == normalized or keyword in normalized:
                return category
    return "other"


def load_tags(input_path: Path) -> List[Dict[str, Any]]:
    with input_path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        if "tags" in payload and isinstance(payload["tags"], list):
            return payload["tags"]
        if "data" in payload and isinstance(payload["data"], list):
            return payload["data"]

    raise ValueError(f"入力形式が未対応です: {input_path}")


def extract_tag_name(item: Dict[str, Any]) -> str:
    for key in ("name", "tag", "value"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    raise ValueError(f"タグ名の取得に失敗しました: {item}")


def build_seed_entries(tags: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}

    for item in tags:
        raw_name = extract_tag_name(item)
        tag_name = normalize_tag(raw_name)
        if not tag_name:
            continue

        category = infer_category(tag_name)
        if category == "other":
            # ここでは未登録タグを one-time で保留候補として残す
            entry = {
                "group": "other",
                "priority": 999,
                "fixed_position": None,
                "source": "seed",
                "confidence": 0.10,
                "aliases": [],
                "last_updated": "2026-10-28T00:00:00Z",
            }
        else:
            entry = {
                "group": category,
                "priority": 100,
                "fixed_position": None,
                "source": "seed",
                "confidence": 0.80,
                "aliases": [],
                "last_updated": "2026-10-28T00:00:00Z",
            }

        result[tag_name] = entry

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="公開データから seed 用タグ辞書を生成する最小スクリプト")
    parser.add_argument("--input", required=True, help="入力JSONファイルのパス")
    parser.add_argument("--output", help="出力JSONファイルのパス")
    parser.add_argument("--dry-run", action="store_true", help="ファイル保存せずに出力のみ表示")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output) if args.output else None

    tags = load_tags(input_path)
    seed = build_seed_entries(tags)

    if args.dry_run:
        print(f"取得件数: {len(tags)}")
        print(f"生成件数: {len(seed)}")
        sample = list(seed.items())[:10]
        for key, value in sample:
            print(f"{key}: {value}")
        return

    if output_path is None:
        raise ValueError("--output が必要です。dry-run にする場合は --dry-run を使用してください。")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(seed, f, ensure_ascii=False, indent=2)

    print(f"seed 辞書を書き出しました: {output_path}")
    print(f"総件数: {len(seed)}")


if __name__ == "__main__":
    main()
