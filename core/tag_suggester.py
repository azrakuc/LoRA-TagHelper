"""CSV-backed tag suggestions with a small built-in fallback."""

import csv
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

from core.app_paths import data_dir
from core.default_tag_dict import BUILTIN_TAG_DICT
from core.tag_dictionary import normalize_tag


class TagSuggestion(NamedTuple):
    tag: str
    translation: str = ""


def _dictionary_tags(dictionary: object) -> List[str]:
    """JSON辞書のカテゴリにあるタグ。形が違うところは読み飛ばす（手で直した辞書でも、起動できるように）。"""
    categories = dictionary.get("categories") if isinstance(dictionary, dict) else None
    if not isinstance(categories, dict):
        return []
    return [tag for category in categories.values()
            if isinstance(category, dict) and isinstance(category.get("tags"), list)
            for tag in category["tags"] if isinstance(tag, str)]


class TagSuggester:
    """Load Danbooru tags and return prefix matches in source order."""

    def __init__(self, csv_path: Optional[str | Path] = None,
                 dictionary_path: Optional[str | Path] = None):
        self.csv_path = Path(csv_path) if csv_path else self.default_csv_path()
        self.entries: List[TagSuggestion] = []
        self._three_char_index: Dict[str, List[TagSuggestion]] = {}
        loaded = self._load_csv(self.csv_path)
        if not loaded and dictionary_path and Path(dictionary_path).suffix.lower() == ".csv":
            loaded = self._load_csv(Path(dictionary_path))
        if not loaded:
            tags = list(BUILTIN_TAG_DICT)
            if dictionary_path:
                try:
                    from core.tag_dictionary import load_tag_dictionary
                    tags.extend(_dictionary_tags(load_tag_dictionary(dictionary_path)))
                except (OSError, ValueError):
                    pass
            self.entries = list(dict.fromkeys(TagSuggestion(normalize_tag(tag)) for tag in tags if tag))
        self._build_index()

    @staticmethod
    def default_csv_path() -> Path:
        return data_dir() / "output" / "danbooru-machine-jp.csv"

    def _load_csv(self, path: Path) -> int:
        if not path.is_file():
            return 0
        entries: List[TagSuggestion] = []
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                for row in csv.reader(handle):
                    if not row or not row[0].strip():
                        continue
                    tag = normalize_tag(row[0])
                    if tag:
                        entries.append(TagSuggestion(tag, row[1].strip() if len(row) > 1 else ""))
        except (OSError, UnicodeError, csv.Error):
            return 0
        seen = set()
        self.entries = []
        for entry in entries:
            if entry.tag not in seen:
                seen.add(entry.tag)
                self.entries.append(entry)
        return len(self.entries)

    def _build_index(self) -> None:
        # Search only the matching three-character bucket, then retain source order.
        buckets: Dict[str, List[TagSuggestion]] = {}
        for entry in self.entries:
            key = normalize_tag(entry.tag)
            if len(key) >= 3:
                buckets.setdefault(key[:3], []).append(entry)
        self._three_char_index = buckets

    def suggest(self, query: str, limit: int = 12) -> List[TagSuggestion]:
        prefix = normalize_tag(query)
        if len(prefix) < 3 or limit <= 0:
            return []
        matches = self._three_char_index.get(prefix[:3], ())
        return [entry for entry in matches if normalize_tag(entry.tag).startswith(prefix)][:limit]
