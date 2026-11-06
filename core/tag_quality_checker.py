"""Rule and dictionary based tag quality checks for a loaded dataset."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable, Optional

from core.tag_dictionary import normalize_tag


CONTRADICTION_GROUPS = (
    {"long hair", "short hair"},
    {"1girl", "2girls", "3girls", "4girls", "5girls", "multiple girls"},
    {"1boy", "2boys", "3boys", "4boys", "5boys", "multiple boys"},
    {"smile", "expressionless"},
)


@dataclass(frozen=True)
class DatasetStatistics:
    image_count: int
    unique_tag_count: int
    isolated_tag_count: int
    frequency: list[tuple[str, int]]
    isolated_tags: list[tuple[str, int]]
    sparse_images: list[tuple[object, int]]
    empty_images: list[object]
    category_counts: list[tuple[str, int]]


@dataclass(frozen=True)
class TagIssue:
    tag: str
    issue: str
    image_count: int
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class UnknownTag:
    tag: str
    image_count: int
    csv_known: bool


class TagQualityChecker:
    def get_statistics(self, dataset, category_map=None, sparse_threshold=5):
        tag_counts = Counter(tag for item in dataset.items for tag in set(item.current_tags))
        category_counts = Counter()
        if category_map:
            for tag, count in tag_counts.items():
                category_counts[category_map.get(normalize_tag(tag), "other")] += count
        return DatasetStatistics(
            image_count=len(dataset.items),
            unique_tag_count=len(tag_counts),
            isolated_tag_count=sum(count <= 2 for count in tag_counts.values()),
            frequency=sorted(tag_counts.items(), key=lambda pair: (-pair[1], pair[0].casefold())),
            isolated_tags=sorted(
                ((tag, count) for tag, count in tag_counts.items() if count <= 2),
                key=lambda pair: (pair[1], pair[0].casefold()),
            ),
            sparse_images=[(item, len(item.current_tags)) for item in dataset.items
                           if len(item.current_tags) <= sparse_threshold],
            empty_images=[item for item in dataset.items if not item.has_txt or not item.current_tags],
            category_counts=sorted(category_counts.items()),
        )

    def find_issues(self, dataset, csv_tags: Optional[set[str]] = None):
        counts = Counter(tag for item in dataset.items for tag in set(item.current_tags))
        normalized = defaultdict(list)
        for tag in counts:
            normalized[normalize_tag(tag)].append(tag)
        issues = []
        for variants in normalized.values():
            if len(variants) > 1:
                variants.sort(key=str.casefold)
                canonical = next((tag for tag in variants if "_" not in tag), variants[0])
                for tag in variants:
                    if tag != canonical:
                        issues.append(TagIssue(tag, "アンダースコア/スペース表記ゆれ", counts[tag], (canonical,)))
        for group in CONTRADICTION_GROUPS:
            present = sorted((tag for tag in counts if normalize_tag(tag) in group), key=str.casefold)
            if len(present) > 1:
                for tag in present:
                    issues.append(TagIssue(tag, "矛盾するタグの併存", counts[tag], tuple(t for t in present if t != tag)))
        if csv_tags is not None:
            normalized_csv = {normalize_tag(tag) for tag in csv_tags}
            for tag, count in counts.items():
                if normalize_tag(tag) not in normalized_csv:
                    issues.append(TagIssue(tag, "Danbooru CSV未登録", count))
        return sorted(issues, key=lambda issue: (issue.issue, issue.tag.casefold()))

    def find_unknown_tags(self, dataset, dictionary, csv_tags=()):
        known = set()
        for category in dictionary.get("categories", {}).values():
            if isinstance(category, dict):
                known.update(normalize_tag(tag) for tag in category.get("tags", []))
        known.update(normalize_tag(tag) for tag in dictionary.get("aliases", {}))
        known.update(normalize_tag(tag) for tag in dictionary.get("aliases", {}).values())
        csv_normalized = {normalize_tag(tag) for tag in csv_tags}
        counts = Counter(tag for item in dataset.items for tag in set(item.current_tags))
        return [UnknownTag(tag, count, normalize_tag(tag) in csv_normalized)
                for tag, count in sorted(counts.items(), key=lambda pair: pair[0].casefold())
                if normalize_tag(tag) not in known]

    def bulk_replace_tag(self, dataset, old_tag, new_tag, items=None):
        targets = items if items is not None else dataset.items
        changed = 0
        for item in targets:
            if old_tag not in item.current_tags:
                continue
            replaced = [new_tag if tag == old_tag else tag for tag in item.current_tags] if new_tag else [
                tag for tag in item.current_tags if tag != old_tag
            ]
            item.current_tags = list(dict.fromkeys(replaced))
            changed += 1
        return changed

    def bulk_remove_tag(self, dataset, tag, items=None):
        return self.bulk_replace_tag(dataset, tag, "", items)

    def bulk_add_tag(self, dataset, tag, items=None):
        targets = items if items is not None else dataset.items
        changed = 0
        key = normalize_tag(tag)
        for item in targets:
            if not any(normalize_tag(existing) == key for existing in item.current_tags):
                item.current_tags.append(tag)
                changed += 1
        return changed


def parse_dictionary_category_map(dictionary):
    result = {}
    categories = dictionary.get("categories", {}) if isinstance(dictionary, dict) else {}
    for name, category in categories.items():
        if isinstance(category, dict):
            for tag in category.get("tags", []):
                result[normalize_tag(tag)] = name
    return result
