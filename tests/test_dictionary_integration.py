# -*- coding: utf-8 -*-
import unittest
from pathlib import Path
import tempfile
import json

from core.config_manager import ConfigManager
from core.tag_sorter import TagSorter
from core.dataset import DatasetModel, ImageItem


class TestDictionaryIntegration(unittest.TestCase):
    def test_config_can_load_tag_dictionary_and_apply_to_sorting(self):
        repo_root = Path(__file__).resolve().parents[1]
        dict_path = repo_root / "tools" / "minimal_tag_dictionary.json"

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_mgr = ConfigManager(config_path)
            config_mgr.tag_dictionary_path = str(dict_path)

            loaded = config_mgr.load_tag_dictionary_data()
            self.assertEqual(loaded["version"], 1)

            custom_dict = config_mgr.get_tag_dictionary_custom_dict()
            self.assertEqual(custom_dict["blonde_hair"], "hair")
            self.assertEqual(custom_dict["school_uniform"], "onepiece")

            tags = ["1girl", "blonde_hair", "school_uniform", "custom_magic_tag"]
            sorted_tags = TagSorter.sort_caption_tags(
                tags,
                fixed_count=1,
                group_order=config_mgr.tag_group_order,
                custom_dict=custom_dict,
            )

            self.assertEqual(
                sorted_tags,
                ["1girl", "blonde_hair", "school_uniform", "custom_magic_tag"],
            )

    def test_selected_dictionary_controls_sort_groups_and_order(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            dictionary_path = Path(tmpdir) / "selected_dictionary.json"
            dictionary_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "category_order": ["face", "expression", "other"],
                        "categories": {
                            "face": {"label": "顔パーツ", "tags": ["nose"]},
                            "expression": {"label": "表情", "tags": ["smile"]},
                            "other": {"label": "その他", "tags": []},
                        },
                        "aliases": {},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            config_mgr = ConfigManager(config_path)
            config_mgr.tag_dictionary_path = str(dictionary_path)

            tags = ["unknown_tag", "smile", "nose"]
            sorted_tags = TagSorter.sort_caption_tags(
                tags,
                fixed_count=0,
                group_order=config_mgr.get_tag_dictionary_group_order(),
                custom_dict=config_mgr.get_tag_dictionary_custom_dict(),
            )

            self.assertEqual(config_mgr.get_tag_dictionary_group_order(), ["face", "expression", "other"])
            self.assertEqual(sorted_tags, ["nose", "smile", "unknown_tag"])

    def test_unlisted_swimsuit_variants_share_configured_attire_group(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            dictionary_path = Path(tmpdir) / "selected_dictionary.json"
            dictionary_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "category_order": ["hair", "attire", "expression", "other"],
                        "categories": {
                            "hair": {"label": "髪", "tags": []},
                            "attire": {"label": "衣装", "tags": ["swimsuit"]},
                            "expression": {"label": "表情", "tags": ["smile"]},
                            "other": {"label": "その他", "tags": []},
                        },
                        "aliases": {},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            config_mgr = ConfigManager(config_path)
            config_mgr.tag_dictionary_path = str(dictionary_path)
            tags = [
                "irie matsuri",
                "swimsuit",
                "one-piece swimsuit",
                "swimsuit print",
                "multiple girls",
                "short hair",
                "bikini",
                "bikini top",
                "pink bikini",
                "school swimsuit",
                "smile",
            ]

            sorted_tags = TagSorter.sort_caption_tags(
                tags,
                fixed_count=1,
                group_order=config_mgr.get_tag_dictionary_group_order(),
                custom_dict=config_mgr.get_tag_dictionary_custom_dict(),
                legacy_group_map=config_mgr.get_tag_dictionary_legacy_group_map(),
            )

            self.assertEqual(
                sorted_tags,
                [
                    "irie matsuri",
                    "short hair",
                    "swimsuit",
                    "one-piece swimsuit",
                    "swimsuit print",
                    "bikini",
                    "bikini top",
                    "pink bikini",
                    "school swimsuit",
                    "smile",
                    "multiple girls",
                ],
            )

    def test_fixed_tag_positions_round_trip_through_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_mgr = ConfigManager(config_path)
            config_mgr.fixed_tag_positions = {"Swimsuit": 5}
            config_mgr.save()

            reloaded = ConfigManager(config_path)

            self.assertEqual(reloaded.fixed_tag_positions, {"Swimsuit": 5})
            self.assertEqual(reloaded.get_fixed_tag_positions(), {"swimsuit": 4})

    def test_dictionary_order_override_is_used_and_other_stays_last(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dictionary_path = Path(tmpdir) / "dict.json"
            dictionary_path.write_text(
                json.dumps({
                    "version": 1,
                    "categories": {
                        "hair": {"label": "Hair", "tags": ["short hair"]},
                        "eyes": {"label": "Eyes", "tags": ["blue eyes"]},
                        "face": {"label": "Face", "tags": ["smile"]},
                        "expression": {"label": "Expression", "tags": ["blush"]},
                        "attire": {"label": "Attire", "tags": ["dress"]},
                        "other": {"label": "Other", "tags": ["1girl"], "position": "keep"}
                    }
                }, ensure_ascii=False),
                encoding="utf-8"
            )
            config_mgr = ConfigManager(Path(tmpdir) / "config.json")
            config_mgr.tag_dictionary_path = str(dictionary_path)
            default_order = config_mgr.get_tag_dictionary_group_order()
            self.assertEqual(default_order[:3], ["hair", "eyes", "face"])

            config_mgr.tag_dictionary_group_order = ["expression", "attire", "face", "other"]

            selected_order = config_mgr.get_tag_dictionary_group_order()
            self.assertEqual(selected_order[:3], ["expression", "attire", "face"])
            self.assertEqual(selected_order[-1], "other")

    def test_saved_dictionary_order_changes_sort_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            dictionary_path = Path(tmpdir) / "dictionary.json"
            dictionary_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "category_order": ["attire", "expression", "other"],
                        "categories": {
                            "attire": {"label": "衣装", "tags": ["swimsuit"]},
                            "expression": {"label": "表情", "tags": ["smile"]},
                            "other": {"label": "その他", "tags": []},
                        },
                    }
                ),
                encoding="utf-8",
            )
            config_mgr = ConfigManager(config_path)
            config_mgr.tag_dictionary_path = str(dictionary_path)
            config_mgr.tag_dictionary_group_order = ["expression", "attire", "other"]

            sorted_tags = TagSorter.sort_caption_tags(
                ["swimsuit", "smile"],
                fixed_count=0,
                group_order=config_mgr.get_tag_dictionary_group_order(),
                custom_dict=config_mgr.get_tag_dictionary_custom_dict(),
            )

            self.assertEqual(sorted_tags, ["smile", "swimsuit"])

    def test_dataset_resort_uses_previously_sorted_source_order(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            item = ImageItem(Path(tmpdir) / "sample.png")
            source_tags = ["1girl", "unknown tag", "blonde hair", "school uniform", "smile"]
            item.current_tags = TagSorter.sort_caption_tags(source_tags, fixed_count=1)
            dataset = DatasetModel()
            dataset.items = [item]

            modified = TagSorter.sort_dataset(
                dataset,
                fixed_count=3,
                source_tags_by_path={str(item.image_path): source_tags},
            )

            self.assertEqual(modified, 1)
            self.assertEqual(item.current_tags[:3], source_tags[:3])


if __name__ == "__main__":
    unittest.main()
