# -*- coding: utf-8 -*-
import unittest
from unittest.mock import patch

from core.tag_dictionary import build_custom_tag_dict
from tools.build_wiki_tag_dictionary import build_dictionary, extract_wiki_tags


class TestWikiTagDictionaryBuilder(unittest.TestCase):
    def test_extract_wiki_links_preserves_order_and_skips_non_tags(self):
        body = (
            "[[first_tag]] [[second tag|label]] [[help:wiki]] "
            "[[first_tag]] [[third_tag#section]]"
        )

        self.assertEqual(
            extract_wiki_tags(body),
            ["first tag", "second tag", "third tag"],
        )

    @patch("tools.build_wiki_tag_dictionary.fetch_tag_details")
    @patch("tools.build_wiki_tag_dictionary.fetch_wiki_page")
    def test_builder_preserves_category_order_and_filters_tag_metadata(
        self, fetch_wiki_page, fetch_tag_details
    ):
        bodies = {
            "hair_page": "[[first_tag]] [[non_general]] [[duplicate_tag]] [[deprecated_tag]]",
            "hair_page_2": "[[second_tag]] [[duplicate_tag]] [[missing_tag]]",
            "body_page": "[[duplicate_tag]] [[body_tag]] [[nose]] [[closed_eyes]] [[facial_part]]",
            "eyes_page": "[[closed_eyes]] [[blue_eyes]]",
            "expression_page": "[[nose]] [[closed_eyes]] [[sad_face]]",
        }
        fetch_wiki_page.side_effect = lambda title, *args: bodies[title]
        fetch_tag_details.return_value = {
            "first tag": {"name": "first_tag", "category": 0, "post_count": 500},
            "non general": {"name": "non_general", "category": 4, "post_count": 1000},
            "duplicate tag": {"name": "duplicate_tag", "category": 0, "post_count": 900},
            "deprecated tag": {
                "name": "deprecated_tag",
                "category": 0,
                "post_count": 900,
                "is_deprecated": True,
            },
            "second tag": {"name": "second_tag", "category": 0, "post_count": 499},
            "body tag": {"name": "body_tag", "category": 0, "post_count": 700},
            "nose": {"name": "nose", "category": 0, "post_count": 800},
            "facial part": {"name": "facial_part", "category": 0, "post_count": 650},
            "closed eyes": {"name": "closed_eyes", "category": 0, "post_count": 900},
            "blue eyes": {"name": "blue_eyes", "category": 0, "post_count": 1000},
            "sad face": {"name": "sad_face", "category": 0, "post_count": 1100},
        }
        config = {
            "min_posts": 500,
            "sources": [
                {"category": "hair", "pages": ["hair_page", "hair_page_2"]},
                {"category": "eyes", "pages": ["eyes_page"]},
                {"category": "body_parts", "pages": ["body_page"]},
                {"category": "expression", "pages": ["expression_page"]},
            ],
            "derived_categories": [
                {
                    "category": "face",
                    "from_page": "expression_page",
                    "overlap_page": "body_page",
                    "exclude_pages": ["eyes_page"],
                    "include_tags": ["facial_part"],
                    "insert_before": "body_parts",
                }
            ],
        }

        dictionary, summary = build_dictionary(config, delay=0)

        self.assertEqual(
            dictionary["category_order"],
            ["hair", "eyes", "face", "body_parts", "expression", "other"],
        )
        self.assertEqual(dictionary["categories"]["hair"]["tags"], ["first tag", "duplicate tag"])
        self.assertEqual(dictionary["categories"]["eyes"]["tags"], ["closed eyes", "blue eyes"])
        self.assertEqual(dictionary["categories"]["face"]["tags"], ["nose", "facial part"])
        self.assertEqual(dictionary["categories"]["body_parts"]["tags"], ["body tag"])
        self.assertEqual(dictionary["categories"]["expression"]["tags"], ["sad face"])
        self.assertEqual(summary["wiki_link_count"], 16)
        self.assertEqual(summary["accepted_tag_count"], 8)
        self.assertEqual(summary["derived_categories"]["face"]["candidate_count"], 2)
        self.assertEqual(summary["duplicate_assignments"], [
            {"tag": "duplicate tag", "kept_category": "hair", "skipped_category": "body_parts"},
            {"tag": "closed eyes", "kept_category": "eyes", "skipped_category": "body_parts"},
            {"tag": "closed eyes", "kept_category": "eyes", "skipped_category": "expression"},
        ])
        self.assertEqual(summary["filtered_counts"]["non_general"], 1)
        self.assertEqual(summary["filtered_counts"]["deprecated"], 1)
        self.assertEqual(summary["filtered_counts"]["below_min_posts"], 1)
        self.assertEqual(summary["filtered_counts"]["not_found"], 1)
        custom_dict = build_custom_tag_dict(dictionary)
        self.assertEqual(custom_dict["first tag"], "hair")
        self.assertEqual(custom_dict["body tag"], "body_parts")
        self.assertEqual(custom_dict["nose"], "face")
        self.assertEqual(custom_dict["facial part"], "face")
        self.assertEqual(custom_dict["sad face"], "expression")


if __name__ == "__main__":
    unittest.main()