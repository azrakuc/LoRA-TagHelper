#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Download a bounded set of popular tags from the Danbooru public API."""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_API_URL = "https://danbooru.donmai.us/tags.json"
DEFAULT_USER_AGENT = "LoRA-TagHelper-DictionarySeed/1.0"
MAX_PAGE_SIZE = 1000


def build_page_url(
    api_url: str, page: int, limit: int, category: int | None
) -> str:
    query: Dict[str, str] = {
        "limit": str(limit),
        "page": str(page),
        "search[order]": "count",
        "search[hide_empty]": "true",
    }
    if category is not None:
        query["search[category]"] = str(category)
    separator = "&" if urllib.parse.urlsplit(api_url).query else "?"
    return f"{api_url}{separator}{urllib.parse.urlencode(query)}"


def request_page(url: str, timeout: float, retries: int) -> List[Dict[str, Any]]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"},
    )
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
                raise ValueError("API response must be a JSON array of tag objects")
            return payload
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"Danbooru API returned HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error

        if attempt < retries:
            time.sleep(min(2 ** attempt, 30))

    raise RuntimeError(f"Danbooru API request failed after {retries + 1} attempts: {last_error}") from last_error


def fetch_tags(
    api_url: str = DEFAULT_API_URL,
    max_tags: int = 10000,
    page_size: int = 1000,
    category: int | None = 0,
    delay: float = 1.0,
    timeout: float = 30.0,
    retries: int = 3,
) -> List[Dict[str, Any]]:
    if max_tags < 1:
        raise ValueError("max_tags must be greater than zero")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")
    if delay < 0 or timeout <= 0 or retries < 0:
        raise ValueError("delay and retries must be non-negative, and timeout must be positive")

    tags: List[Dict[str, Any]] = []
    page = 1
    while len(tags) < max_tags:
        request_limit = min(page_size, max_tags - len(tags))
        url = build_page_url(api_url, page, request_limit, category)
        page_tags = request_page(url, timeout, retries)
        if not page_tags:
            break

        valid_page_tags = [
            item
            for item in page_tags
            if isinstance(item.get("name"), str) and item["name"].strip()
        ]
        tags.extend(valid_page_tags[:request_limit])
        if len(page_tags) < request_limit:
            break

        page += 1
        if len(tags) < max_tags and delay:
            time.sleep(delay)

    return tags


def write_download(
    path: Path, tags: List[Dict[str, Any]], category: int | None, api_url: str = DEFAULT_API_URL
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": "danbooru",
        "source_url": api_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "query": {
            "order": "count",
            "category": category,
            "tag_count": len(tags),
        },
        "tags": tags,
    }
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download popular tags from Danbooru for standalone dictionary seeding."
    )
    parser.add_argument("--output", required=True, help="Downloaded tag JSON output path")
    parser.add_argument("--max-tags", type=int, default=10000, help="Maximum tags to download (default: 10000)")
    parser.add_argument("--page-size", type=int, default=1000, help="Tags per API request (maximum: 1000)")
    parser.add_argument(
        "--category",
        choices=("0", "1", "3", "4", "5", "all"),
        default="0",
        help="Danbooru category to fetch; defaults to general tags",
    )
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between API requests")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout in seconds")
    parser.add_argument("--retries", type=int, default=3, help="Retries for rate limits and transient errors")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Danbooru-compatible tags.json endpoint")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and preview without writing a file")
    args = parser.parse_args()

    category = None if args.category == "all" else int(args.category)
    try:
        tags = fetch_tags(
            api_url=args.api_url,
            max_tags=args.max_tags,
            page_size=args.page_size,
            category=category,
            delay=args.delay,
            timeout=args.timeout,
            retries=args.retries,
        )
    except (RuntimeError, ValueError) as error:
        parser.error(str(error))

    print(f"Fetched tags: {len(tags)}")
    for tag in tags[:10]:
        print(f"{tag['name']} (category={tag.get('category')}, post_count={tag.get('post_count')})")
    if args.dry_run:
        return

    output_path = Path(args.output)
    write_download(output_path, tags, category, args.api_url)
    print(f"Tag data written to {output_path}")


if __name__ == "__main__":
    main()