#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a reviewable candidate dictionary from a standalone JSON tag dump.

Only exact matches in the base dictionary are assigned to an existing
category. New or ambiguous tags are placed in ``other`` for manual review.
This tool does not modify the application or its configured dictionary.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

# python tools/<script>.py でも python -m tools.<script> でも、リポジトリの core を使えるようにする
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from core.tag_dictionary import normalize_tag  # noqa: E402  タグの正規化はアプリと同じ実装を使う（Issue #7）

DEFAULT_BASE_DICTIONARY = Path(__file__).with_name("minimal_tag_dictionary.json")
TAG_NAME_FIELDS = ("name", "tag", "value")
TAG_COUNT_FIELDS = ("post_count", "count", "frequency")


def read_source(path: Path) -> List[Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("tags", "data", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    raise ValueError(f"Unsupported input structure: {path}")


def load_base_dictionary(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        dictionary = json.load(handle)
    if not isinstance(dictionary, dict) or not isinstance(dictionary.get("categories"), dict):
        raise ValueError("Base dictionary must contain a categories object")
    if not isinstance(dictionary.get("category_order"), list):
        raise ValueError("Base dictionary must contain a category_order list")
    if "other" not in dictionary["categories"]:
        raise ValueError("Base dictionary must define the 'other' category")
    return dictionary


def get_tag_name(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    for field in TAG_NAME_FIELDS:
        value = item.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def get_tag_count(item: Dict[str, Any]) -> int | None:
    for field in TAG_COUNT_FIELDS:
        value = item.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def build_seed_dictionary(
    items: Iterable[Any], base_dictionary: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    seed = deepcopy(base_dictionary)
    categories = seed["categories"]
    category_order = list(seed["category_order"])
    if "other" not in category_order:
        category_order.append("other")
        seed["category_order"] = category_order

    known_categories: Dict[str, set[str]] = {}
    base_tag_count = 0
    for category_id, category_data in categories.items():
        if not isinstance(category_data, dict):
            continue
        tags = category_data.get("tags", [])
        if not isinstance(tags, list):
            raise ValueError(f"Category '{category_id}' must have a tags list")
        for tag in tags:
            if isinstance(tag, str) and normalize_tag(tag):
                known_categories.setdefault(normalize_tag(tag), set()).add(category_id)
                base_tag_count += 1

    aggregated: Dict[str, Dict[str, Any]] = {}
    invalid_items: List[Dict[str, Any]] = []
    input_count = 0
    source_categories: Counter[str] = Counter()

    for index, item in enumerate(items):
        input_count += 1
        tag_name = get_tag_name(item)
        if tag_name is None:
            invalid_items.append({"index": index, "reason": "missing_tag_name"})
            continue

        key = normalize_tag(tag_name)
        if not key:
            invalid_items.append({"index": index, "reason": "empty_tag_name"})
            continue

        source_category = item.get("category") if isinstance(item, dict) else None
        source_category_text = str(source_category) if source_category is not None else ""
        if source_category_text:
            source_categories[source_category_text] += 1

        record = aggregated.setdefault(
            key,
            {"tag": key, "raw_names": set(), "source_categories": set(), "counts": []},
        )
        record["raw_names"].add(tag_name)
        if source_category_text:
            record["source_categories"].add(source_category_text)
        tag_count = get_tag_count(item) if isinstance(item, dict) else None
        if tag_count is not None:
            record["counts"].append(tag_count)

    duplicate_input_count = input_count - len(aggregated) - len(invalid_items)
    review_rows: List[Dict[str, Any]] = []
    classification_counts: Counter[str] = Counter()
    unclassified_tags: List[str] = []
    ambiguous_tags: List[str] = []

    for key in sorted(aggregated):
        record = aggregated[key]
        matches = known_categories.get(key, set())
        if len(matches) == 1:
            category_id = next(iter(matches))
            status = "known"
        elif len(matches) > 1:
            category_id = "other"
            status = "ambiguous_base_match"
            ambiguous_tags.append(key)
        else:
            category_id = "other"
            status = "review_other"
            unclassified_tags.append(key)

        category_data = categories[category_id]
        tags = category_data.setdefault("tags", [])
        if key not in {normalize_tag(tag) for tag in tags if isinstance(tag, str)}:
            tags.append(key)
        classification_counts[status] += 1
        review_rows.append(
            {
                "tag": key,
                "raw_names": " | ".join(sorted(record["raw_names"])),
                "category": category_id,
                "status": status,
                "source_categories": " | ".join(sorted(record["source_categories"])),
                "post_count": max(record["counts"]) if record["counts"] else "",
                "normalization_variants": len(record["raw_names"]),
            }
        )

    seed["category_order"] = category_order
    seed["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    counts_by_category = {
        category_id: len(categories.get(category_id, {}).get("tags", []))
        for category_id in category_order
    }
    summary = {
        "generated_at": seed["updated_at"],
        "input_count": input_count,
        "valid_input_count": len(aggregated) + duplicate_input_count,
        "invalid_input_count": len(invalid_items),
        "invalid_input_samples": invalid_items[:50],
        "unique_source_tags": len(aggregated),
        "duplicate_input_count": duplicate_input_count,
        "normalization_variant_count": sum(
            max(0, row["normalization_variants"] - 1) for row in review_rows
        ),
        "base_tag_count": base_tag_count,
        "output_tag_count": sum(counts_by_category.values()),
        "counts_by_category": counts_by_category,
        "source_category_counts": dict(sorted(source_categories.items())),
        "classification_counts": dict(sorted(classification_counts.items())),
        "unclassified_count": len(unclassified_tags),
        "unclassified_samples": unclassified_tags[:100],
        "ambiguous_base_match_count": len(ambiguous_tags),
        "ambiguous_base_match_samples": ambiguous_tags[:100],
        "needs_manual_review": True,
    }
    return seed, summary, review_rows


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_review_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "tag",
        "raw_names",
        "category",
        "status",
        "source_categories",
        "post_count",
        "normalization_variants",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create an app-compatible candidate tag dictionary from a JSON dump."
    )
    parser.add_argument("--input", required=True, help="JSON list or object containing tag entries")
    parser.add_argument("--base-dictionary", default=str(DEFAULT_BASE_DICTIONARY), help="Base dictionary JSON")
    parser.add_argument("--output", required=True, help="Candidate dictionary output JSON")
    parser.add_argument("--review-output", help="Review summary JSON (default: <output>.review.json)")
    parser.add_argument("--csv-output", help="Per-tag review CSV (default: <output>.review.csv)")
    parser.add_argument("--dry-run", action="store_true", help="Print summary without writing files")
    args = parser.parse_args()

    input_path = Path(args.input)
    base_path = Path(args.base_dictionary)
    output_path = Path(args.output)
    review_path = Path(args.review_output) if args.review_output else output_path.with_name(
        f"{output_path.stem}.review.json"
    )
    csv_path = Path(args.csv_output) if args.csv_output else output_path.with_name(
        f"{output_path.stem}.review.csv"
    )

    resolved_paths = {path.resolve() for path in (input_path, base_path)}
    if not args.dry_run and any(path.resolve() in resolved_paths for path in (output_path, review_path, csv_path)):
        parser.error("Output paths must not overwrite the input or base dictionary")
    if len({output_path.resolve(), review_path.resolve(), csv_path.resolve()}) != 3:
        parser.error("Dictionary, review JSON, and review CSV paths must be different")

    raw_items = read_source(input_path)
    base_dictionary = load_base_dictionary(base_path)
    seed, summary, review_rows = build_seed_dictionary(raw_items, base_dictionary)

    print(f"Input records: {summary['input_count']}")
    print(f"Unique tags: {summary['unique_source_tags']}")
    print(f"Invalid records: {summary['invalid_input_count']}")
    print(f"New tags for review: {summary['unclassified_count']}")
    print("Tags by category:")
    for category_id, count in summary["counts_by_category"].items():
        print(f"  {category_id}: {count}")

    if args.dry_run:
        for row in review_rows[:20]:
            print(f"{row['tag']}: {row['category']} ({row['status']})")
        return

    write_json(output_path, seed)
    write_json(review_path, summary)
    write_review_csv(csv_path, review_rows)
    print(f"Candidate dictionary: {output_path}")
    print(f"Review summary: {review_path}")
    print(f"Per-tag review: {csv_path}")


if __name__ == "__main__":
    main()
