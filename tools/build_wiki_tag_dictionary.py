#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build an ordered tag dictionary from Danbooru tag-group wiki pages."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

# python tools/<script>.py でも python -m tools.<script> でも、リポジトリの core を使えるようにする
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from core.tag_dictionary import normalize_tag  # noqa: E402  タグの正規化はアプリと同じ実装を使う（Issue #7）

DEFAULT_API_BASE = "https://danbooru.donmai.us"
DEFAULT_CONFIG = Path(__file__).with_name("tag_group_sources.json")
DEFAULT_USER_AGENT = "LoRA-TagHelper-DictionarySeed/1.0"
WIKI_LINK_PATTERN = re.compile(r"\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|[^\]]*)?\]\]")
MAX_NAME_COMMA_TAGS = 100


def request_json(url: str, timeout: float, retries: int) -> Any:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"},
    )
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"Danbooru API returned HTTP {error.code}: {url}") from error
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error

        if attempt < retries:
            time.sleep(min(2 ** attempt, 30))

    raise RuntimeError(f"Danbooru API request failed after {retries + 1} attempts: {last_error}") from last_error


def load_config(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    sources = config.get("sources") if isinstance(config, dict) else None
    if not isinstance(sources, list) or not sources:
        raise ValueError("Config must contain a non-empty sources list")
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("Each source must be an object")
        category = source.get("category")
        pages = source.get("pages")
        if not isinstance(category, str) or not category.strip() or category == "other":
            raise ValueError("Each source needs a non-empty category other than 'other'")
        if not isinstance(pages, list) or not pages or any(not isinstance(page, str) or not page.strip() for page in pages):
            raise ValueError(f"Source category '{category}' needs a non-empty pages list")
    derived_categories = config.get("derived_categories", [])
    if not isinstance(derived_categories, list):
        raise ValueError("derived_categories must be a list")
    source_categories = {source["category"] for source in sources}
    for rule in derived_categories:
        if not isinstance(rule, dict):
            raise ValueError("Each derived category must be an object")
        category = rule.get("category")
        page_fields = ("from_page", "overlap_page")
        if not isinstance(category, str) or not category.strip() or category in source_categories or category == "other":
            raise ValueError("Derived category must have a unique non-empty category name")
        if any(not isinstance(rule.get(field), str) or not rule[field].strip() for field in page_fields):
            raise ValueError(f"Derived category '{category}' needs from_page and overlap_page")
        exclude_pages = rule.get("exclude_pages", [])
        if not isinstance(exclude_pages, list) or any(not isinstance(page, str) or not page.strip() for page in exclude_pages):
            raise ValueError(f"Derived category '{category}' has invalid exclude_pages")
        include_tags = rule.get("include_tags", [])
        if not isinstance(include_tags, list) or any(not isinstance(tag, str) or not tag.strip() for tag in include_tags):
            raise ValueError(f"Derived category '{category}' has invalid include_tags")
        source_categories.add(category)
    min_posts = config.get("min_posts", 500)
    if not isinstance(min_posts, int) or min_posts < 0:
        raise ValueError("min_posts must be a non-negative integer")
    return config


def extract_wiki_tags(body: str) -> List[str]:
    seen: set[str] = set()
    tags: List[str] = []
    for match in WIKI_LINK_PATTERN.findall(body):
        tag = normalize_tag(match)
        if not tag or ":" in tag or tag in seen:
            continue
        seen.add(tag)
        tags.append(tag)
    return tags


def fetch_wiki_page(
    title: str, api_base: str = DEFAULT_API_BASE, timeout: float = 30.0, retries: int = 3
) -> str:
    query = urllib.parse.urlencode({"search[title]": title, "limit": "1"})
    url = f"{api_base.rstrip('/')}/wiki_pages.json?{query}"
    payload = request_json(url, timeout, retries)
    if not isinstance(payload, list):
        raise ValueError(f"Wiki API returned a non-list response for '{title}'")
    page = next(
        (
            item
            for item in payload
            if isinstance(item, dict)
            and isinstance(item.get("title"), str)
            and item["title"].casefold() == title.casefold()
        ),
        None,
    )
    if page is None:
        raise ValueError(f"Wiki page not found: {title}")
    body = page.get("body")
    if not isinstance(body, str):
        raise ValueError(f"Wiki page has no DText body: {title}")
    return body


def fetch_tag_details(
    names: List[str],
    api_base: str = DEFAULT_API_BASE,
    delay: float = 0.2,
    timeout: float = 30.0,
    retries: int = 3,
) -> Dict[str, Dict[str, Any]]:
    details: Dict[str, Dict[str, Any]] = {}
    for offset in range(0, len(names), MAX_NAME_COMMA_TAGS):
        chunk = names[offset : offset + MAX_NAME_COMMA_TAGS]
        query = urllib.parse.urlencode(
            {
                "search[name_comma]": ",".join(name.replace(" ", "_") for name in chunk),
                "limit": "1000",
            }
        )
        url = f"{api_base.rstrip('/')}/tags.json?{query}"
        payload = request_json(url, timeout, retries)
        if not isinstance(payload, list):
            raise ValueError("Tag API returned a non-list response")
        requested = set(chunk)
        for item in payload:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            normalized = normalize_tag(item["name"])
            if normalized in requested:
                details[normalized] = item
        if offset + MAX_NAME_COMMA_TAGS < len(names) and delay:
            time.sleep(delay)
    return details


def build_dictionary(
    config: Dict[str, Any],
    min_posts: int | None = None,
    api_base: str = DEFAULT_API_BASE,
    delay: float = 0.2,
    timeout: float = 30.0,
    retries: int = 3,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    threshold = config.get("min_posts", 500) if min_posts is None else min_posts
    if threshold < 0:
        raise ValueError("min_posts must be non-negative")
    if delay < 0 or timeout <= 0 or retries < 0:
        raise ValueError("delay and retries must be non-negative, and timeout must be positive")

    category_tags: Dict[str, List[str]] = {}
    category_labels: Dict[str, str] = {}
    page_reports: Dict[str, List[Dict[str, Any]]] = {}
    all_names: List[str] = []
    page_cache: Dict[str, List[str]] = {}
    wiki_duplicate_count = 0
    wiki_request_count = 0

    for source in config["sources"]:
        category = source["category"].strip()
        category_tags.setdefault(category, [])
        category_labels[category] = source.get("label", category.replace("_", " "))
        page_reports.setdefault(category, [])
        seen_in_category = set(category_tags[category])
        for title in source["pages"]:
            if title not in page_cache:
                if wiki_request_count and delay:
                    time.sleep(delay)
                page_cache[title] = extract_wiki_tags(
                    fetch_wiki_page(title, api_base, timeout, retries)
                )
                wiki_request_count += 1
            page_names = page_cache[title]
            page_reports[category].append({"title": title, "link_count": len(page_names)})
            for name in page_names:
                if name in seen_in_category:
                    wiki_duplicate_count += 1
                    continue
                seen_in_category.add(name)
                category_tags[category].append(name)
                all_names.append(name)

    derived_reports: Dict[str, Dict[str, Any]] = {}
    for rule in config.get("derived_categories", []):
        category = rule["category"].strip()
        from_page = rule["from_page"]
        overlap_page = rule["overlap_page"]
        required_pages = [from_page, overlap_page, *rule.get("exclude_pages", [])]
        missing_pages = [page for page in required_pages if page not in page_cache]
        if missing_pages:
            raise ValueError(
                f"Derived category '{category}' references pages not listed in sources: "
                + ", ".join(missing_pages)
            )

        overlap_names = set(page_cache[overlap_page])
        excluded_names = {
            name
            for page in rule.get("exclude_pages", [])
            for name in page_cache[page]
        }
        derived_names = [
            name
            for name in page_cache[from_page]
            if name in overlap_names and name not in excluded_names
        ]
        available_names = set(page_cache[from_page]) | overlap_names
        for tag in rule.get("include_tags", []):
            name = normalize_tag(tag)
            if name in available_names and name not in excluded_names and name not in derived_names:
                derived_names.append(name)
        derived_set = set(derived_names)
        for existing_category in list(category_tags):
            category_tags[existing_category] = [
                name for name in category_tags[existing_category] if name not in derived_set
            ]

        insert_before = rule.get("insert_before")
        if insert_before and insert_before in category_tags:
            reordered: Dict[str, List[str]] = {}
            for existing_category, names in category_tags.items():
                if existing_category == insert_before:
                    reordered[category] = derived_names
                reordered[existing_category] = names
            category_tags = reordered
        else:
            category_tags[category] = derived_names
        category_labels[category] = rule.get("label", category.replace("_", " "))
        derived_reports[category] = {
            "from_page": from_page,
            "overlap_page": overlap_page,
            "exclude_pages": list(rule.get("exclude_pages", [])),
            "candidate_count": len(derived_names),
        }

    if wiki_request_count and all_names and delay:
        time.sleep(delay)
    details = fetch_tag_details(all_names, api_base, delay, timeout, retries)
    accepted_tags: Dict[str, List[str]] = {category: [] for category in category_tags}
    assigned: Dict[str, str] = {}
    filtered_counts: Counter[str] = Counter()
    duplicate_assignments: List[Dict[str, str]] = []

    for category, names in category_tags.items():
        for name in names:
            item = details.get(name)
            if item is None:
                filtered_counts["not_found"] += 1
                continue
            if item.get("is_deprecated"):
                filtered_counts["deprecated"] += 1
                continue
            try:
                item_category = int(item.get("category"))
                post_count = int(item.get("post_count", 0))
            except (TypeError, ValueError):
                filtered_counts["invalid_metadata"] += 1
                continue
            if item_category != 0:
                filtered_counts["non_general"] += 1
                continue
            if post_count < threshold:
                filtered_counts["below_min_posts"] += 1
                continue
            if name in assigned:
                duplicate_assignments.append(
                    {"tag": name, "kept_category": assigned[name], "skipped_category": category}
                )
                continue

            assigned[name] = category
            accepted_tags[category].append(name)

    category_order = list(category_tags)
    category_order.append("other")
    categories: Dict[str, Dict[str, Any]] = {
        category: {"label": category_labels[category], "tags": accepted_tags[category]}
        for category in accepted_tags
    }
    categories["other"] = {"label": "その他", "tags": [], "position": "keep"}
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    dictionary = {
        "version": 1,
        "updated_at": generated_at,
        "category_order": category_order,
        "categories": categories,
        "aliases": {},
        "other": {"position": "keep"},
        "rules": {
            "normalize": ["lowercase", "underscore_to_space", "trim", "collapse_spaces"],
            "match_mode": "exact",
            "duplicate_policy": "keep_first_source_category",
            "other_position": "keep",
        },
    }
    summary = {
        "generated_at": generated_at,
        "source": "danbooru_tag_group_wiki",
        "api_base": api_base,
        "min_posts": threshold,
        "wiki_link_count": len(all_names),
        "wiki_duplicate_count": wiki_duplicate_count,
        "accepted_tag_count": sum(len(tags) for tags in accepted_tags.values()),
        "counts_by_category": {category: len(tags) for category, tags in accepted_tags.items()},
        "filtered_counts": dict(sorted(filtered_counts.items())),
        "duplicate_assignments": duplicate_assignments,
        "derived_categories": derived_reports,
        "wiki_pages": page_reports,
        "needs_manual_review": True,
    }
    return dictionary, summary


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an ordered candidate dictionary from Danbooru tag-group wiki pages."
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Wiki source/category mapping JSON")
    parser.add_argument("--output", required=True, help="Candidate dictionary output JSON")
    parser.add_argument("--review-output", help="Review summary JSON (default: <output>.review.json)")
    parser.add_argument("--min-posts", type=int, help="Override the config post-count threshold")
    parser.add_argument("--delay", type=float, default=0.2, help="Seconds between tag lookup batches")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout in seconds")
    parser.add_argument("--retries", type=int, default=3, help="Retries for rate limits/transient errors")
    parser.add_argument("--api-base", default=DEFAULT_API_BASE, help="Danbooru-compatible API base URL")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and summarize without writing files")
    args = parser.parse_args()

    output_path = Path(args.output)
    review_path = Path(args.review_output) if args.review_output else output_path.with_name(
        f"{output_path.stem}.review.json"
    )
    if output_path.resolve() == review_path.resolve():
        parser.error("Dictionary and review output paths must be different")

    try:
        config = load_config(Path(args.config))
        dictionary, summary = build_dictionary(
            config,
            min_posts=args.min_posts,
            api_base=args.api_base,
            delay=args.delay,
            timeout=args.timeout,
            retries=args.retries,
        )
    except (OSError, json.JSONDecodeError, RuntimeError, ValueError) as error:
        parser.error(str(error))

    print(f"Wiki links: {summary['wiki_link_count']}")
    print(f"Accepted tags (category=0, posts >= {summary['min_posts']}): {summary['accepted_tag_count']}")
    for category, count in summary["counts_by_category"].items():
        print(f"  {category}: {count}")
    print(f"Filtered: {summary['filtered_counts']}")
    print(f"Duplicate category assignments: {len(summary['duplicate_assignments'])}")
    if args.dry_run:
        return

    write_json(output_path, dictionary)
    write_json(review_path, summary)
    print(f"Candidate dictionary: {output_path}")
    print(f"Review summary: {review_path}")


if __name__ == "__main__":
    main()