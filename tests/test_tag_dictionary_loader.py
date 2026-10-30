# -*- coding: utf-8 -*-
import unittest
from pathlib import Path

from core.tag_dictionary import (
    build_custom_tag_dict,
    build_group_order,
    build_empty_dictionary_template,
    load_tag_dictionary,
    normalize_tag,
)


class TestTagDictionaryLoader(unittest.TestCase):
    def test_load_tag_dictionary_and_map_tags(self):
        dictionary_path = Path(__file__).resolve().parents[1] / "tools" / "minimal_tag_dictionary.json"

        data = load_tag_dictionary(dictionary_path)
        self.assertEqual(data["version"], 1)
        self.assertIn("body_count", data["category_order"])

        custom_dict = build_custom_tag_dict(data)
        self.assertEqual(custom_dict["1girl"], "body_count")
        self.assertEqual(custom_dict["blonde hair"], "hair")
        self.assertEqual(custom_dict["blonde_hair"], "hair")

        group_order = build_group_order(data)
        self.assertEqual(group_order[0], "body_count")
        self.assertEqual(group_order[-1], "other")

    def test_normalize_tag_handles_underscore_and_whitespace(self):
        self.assertEqual(normalize_tag("  Blonde_Hair  "), "blonde hair")
        self.assertEqual(normalize_tag(" school_uniform "), "school uniform")

    def test_empty_dictionary_template_has_expected_shape(self):
        template = build_empty_dictionary_template()
        self.assertEqual(template["version"], 1)
        self.assertIn("category_order", template)
        self.assertIn("categories", template)
        self.assertIn("other", template["categories"])
        self.assertIn("aliases", template)
        self.assertIn("rules", template)


if __name__ == "__main__":
    unittest.main()
