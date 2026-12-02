"""Rule and dictionary based tag quality checks for a loaded dataset."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Optional

from core.i18n import N_
from core.tag_dictionary import normalize_tag, tag_sort_key


# TagIssue.issue の値（画面側の絞り込み・並び順でも参照する）
ISSUE_SPACING_VARIANT = N_("アンダースコア/スペース表記ゆれ")
ISSUE_CONTRADICTION = N_("矛盾するタグの併存")
ISSUE_CSV_UNKNOWN = N_("Danbooru CSV未登録")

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
    def _normalized_csv(self, csv_tags) -> set:
        """csv_tags（Danbooru タグ CSV。10 万件ほど）を正規化した集合。同じ集合（同じオブジェクトで、数が同じ）を
        続けて渡されたときは、前の結果を使う（find_issues と find_unknown_tags が、1 回の更新で続けて呼ぶ）。"""
        cached = getattr(self, "_csv_cache", None)
        if cached is not None and cached[0] is csv_tags and cached[1] == len(csv_tags):
            return cached[2]
        normalized = {normalize_tag(tag) for tag in csv_tags}
        self._csv_cache = (csv_tags, len(csv_tags), normalized)
        return normalized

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
            frequency=sorted(tag_counts.items(), key=lambda pair: (-pair[1], tag_sort_key(pair[0]))),
            isolated_tags=sorted(
                ((tag, count) for tag, count in tag_counts.items() if count <= 2),
                key=lambda pair: (pair[1], tag_sort_key(pair[0])),
            ),
            sparse_images=[(item, len(item.current_tags)) for item in dataset.items
                           if len(item.current_tags) <= sparse_threshold],
            empty_images=[item for item in dataset.items if not item.has_txt or not item.current_tags],
            category_counts=sorted(category_counts.items()),
        )

    def find_issues(self, dataset, csv_tags: Optional[set[str]] = None):
        counts = Counter(tag for item in dataset.items for tag in set(item.current_tags))
        key_of = {tag: normalize_tag(tag) for tag in counts}     # 各タグのキーは 1 回だけ求める
        normalized = defaultdict(list)
        for tag in counts:
            normalized[key_of[tag]].append(tag)
        issues = []
        for variants in normalized.values():
            if len(variants) > 1:
                variants.sort(key=tag_sort_key)
                canonical = next((tag for tag in variants if "_" not in tag), variants[0])
                for tag in variants:
                    if tag != canonical:
                        issues.append(TagIssue(tag, ISSUE_SPACING_VARIANT, counts[tag], (canonical,)))
        for group in CONTRADICTION_GROUPS:
            present = sorted((tag for tag in counts if key_of[tag] in group), key=tag_sort_key)
            if len(present) > 1:
                for tag in present:
                    issues.append(TagIssue(tag, ISSUE_CONTRADICTION, counts[tag], tuple(t for t in present if t != tag)))
        if csv_tags is not None:
            normalized_csv = self._normalized_csv(csv_tags)
            for tag, count in counts.items():
                if key_of[tag] not in normalized_csv:
                    issues.append(TagIssue(tag, ISSUE_CSV_UNKNOWN, count))
        return sorted(issues, key=lambda issue: (issue.issue, tag_sort_key(issue.tag)))

    def find_unknown_tags(self, dataset, dictionary, csv_tags=()):
        known = set()
        for category in dictionary.get("categories", {}).values():
            if isinstance(category, dict):
                known.update(normalize_tag(tag) for tag in category.get("tags", []))
        known.update(normalize_tag(tag) for tag in dictionary.get("aliases", {}))
        known.update(normalize_tag(tag) for tag in dictionary.get("aliases", {}).values())
        csv_normalized = self._normalized_csv(csv_tags)
        counts = Counter(tag for item in dataset.items for tag in set(item.current_tags))
        return [UnknownTag(tag, count, normalize_tag(tag) in csv_normalized)
                for tag, count in sorted(counts.items(), key=lambda pair: tag_sort_key(pair[0]))
                if normalize_tag(tag) not in known]


def parse_dictionary_category_map(dictionary):
    result = {}
    categories = dictionary.get("categories", {}) if isinstance(dictionary, dict) else {}
    for name, category in categories.items():
        if isinstance(category, dict):
            for tag in category.get("tags", []):
                result[normalize_tag(tag)] = name
    return result
