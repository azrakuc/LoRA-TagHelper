"""Characterization tests for core.config_manager (config file format)."""

import json
import os

from tests.helpers import TempDirTestCase
from core.config_manager import (
    DEFAULT_CONFIG, TAG_LIST_FONT_SIZE_DEFAULT, TAG_LIST_FONT_SIZE_MAX, TAG_LIST_FONT_SIZE_MIN, ConfigManager,
)
from core.default_tag_dict import DEFAULT_GROUP_ORDER


class ConfigManagerTest(TempDirTestCase):
    def config_path(self):
        return self.tmp / "config.json"

    def write_config(self, data):
        self.config_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def read_config(self):
        return json.loads(self.config_path().read_text(encoding="utf-8"))

    def test_missing_file_is_created_with_defaults(self):
        manager = ConfigManager(self.config_path())
        self.assertEqual(manager.config, DEFAULT_CONFIG)
        self.assertEqual(self.read_config(), json.loads(json.dumps(DEFAULT_CONFIG)))

    def test_default_keys_are_stable(self):
        self.assertEqual(sorted(DEFAULT_CONFIG), sorted([
            "always_delete_tags", "check_before_delete_tags", "recent_folders", "ui_settings",
            "fixed_tag_count", "tag_group_order", "custom_tag_groups", "tag_dictionary_path",
            "autocomplete_csv_path", "tag_dictionary_mode", "tag_dictionary_group_order",
            "other_position", "fixed_tag_positions", "protected_tags",
        ]))

    def test_protected_tags_win_over_always_delete_tags(self):
        manager = ConfigManager(self.config_path())
        self.assertIn(":3", manager.protected_tags)  # 初期値
        manager.always_delete_tags = ["solo", "Foo_Bar", "bow"]
        manager.protected_tags = [" foo bar ", "", "bow"]
        self.assertEqual(manager.protected_tags, ["foo bar", "bow"])
        self.assertEqual(manager.effective_always_delete_tags(), ["solo"])
        # 要チェックタグは、実際に自動削除されるタグだけを除く（重み除去の誤削除から除外したタグは要チェックに残る）
        manager.check_before_delete_tags = ["bow", "solo", "smile"]
        self.assertEqual(manager.effective_check_tags(), ["bow", "smile"])

    def test_existing_config_without_protected_tags_gets_the_defaults(self):
        self.write_config({"always_delete_tags": ["a"]})
        self.assertEqual(ConfigManager(self.config_path()).protected_tags, DEFAULT_CONFIG["protected_tags"])

    def test_strip_weights_on_load_is_on_by_default_and_can_be_turned_off(self):
        manager = ConfigManager(self.config_path())
        self.assertTrue(manager.strip_weights_on_load)
        self.assertIs(DEFAULT_CONFIG["ui_settings"]["strip_weights_on_load"], True)
        manager.strip_weights_on_load = False
        manager.save()
        self.assertIs(self.read_config()["ui_settings"]["strip_weights_on_load"], False)
        self.assertFalse(ConfigManager(self.config_path()).strip_weights_on_load)
        # ほかの ui_settings の値は変えない
        self.assertEqual(self.read_config()["ui_settings"]["dataset_scan_depth"], 0)

    def test_existing_config_without_strip_weights_setting_keeps_it_on(self):
        # 以前の config.json（この設定がない）でも、これまでどおり重み記号を除去する
        self.write_config({"ui_settings": {"theme": "light"}})
        manager = ConfigManager(self.config_path())
        self.assertTrue(manager.strip_weights_on_load)
        self.write_config({"ui_settings": None})
        self.assertTrue(ConfigManager(self.config_path()).strip_weights_on_load)

    def test_tag_manager_page_is_remembered_and_unknown_values_fall_back(self):
        # タブ4で最後に開いていた画面（v0.15）。初めては「タグコピペ」
        manager = ConfigManager(self.config_path())
        self.assertEqual(manager.tag_manager_page, "copy")
        manager.tag_manager_page = "edit"
        manager.save()
        self.assertEqual(ConfigManager(self.config_path()).tag_manager_page, "edit")
        with self.assertRaises(ValueError):
            manager.tag_manager_page = "other"
        self.write_config({"ui_settings": {"tag_manager_page": "broken"}})
        self.assertEqual(ConfigManager(self.config_path()).tag_manager_page, "copy")
        self.write_config({"ui_settings": None})
        self.assertEqual(ConfigManager(self.config_path()).tag_manager_page, "copy")

    def test_tag_list_font_size_defaults_to_13_and_is_remembered(self):
        # タグを 1 行ずつ並べる一覧の文字の大きさ（px。設定の「全般」で変える。#8）
        manager = ConfigManager(self.config_path())
        self.assertEqual((TAG_LIST_FONT_SIZE_MIN, TAG_LIST_FONT_SIZE_DEFAULT, TAG_LIST_FONT_SIZE_MAX), (10, 13, 24))
        self.assertEqual(manager.tag_list_font_size, 13)
        self.assertEqual(DEFAULT_CONFIG["ui_settings"]["tag_list_font_size"], 13)
        manager.tag_list_font_size = 20
        manager.save()
        self.assertEqual(self.read_config()["ui_settings"]["tag_list_font_size"], 20)
        self.assertEqual(ConfigManager(self.config_path()).tag_list_font_size, 20)
        self.assertEqual(self.read_config()["ui_settings"]["dataset_scan_depth"], 0)    # ほかの値は変えない
        for edge in (TAG_LIST_FONT_SIZE_MIN, TAG_LIST_FONT_SIZE_MAX):
            manager.tag_list_font_size = edge
            self.assertEqual(manager.tag_list_font_size, edge)

    def test_tag_list_font_size_rejects_values_outside_the_range(self):
        manager = ConfigManager(self.config_path())
        for bad in (9, 25, 0, -13, "20", 13.5, True, None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                manager.tag_list_font_size = bad
        self.assertEqual(manager.tag_list_font_size, 13)

    def test_broken_tag_list_font_size_in_the_file_falls_back_to_13(self):
        for broken in (5, 99, "big", None, True, 15.5, [18]):
            self.write_config({"ui_settings": {"tag_list_font_size": broken}})
            self.assertEqual(ConfigManager(self.config_path()).tag_list_font_size, 13, repr(broken))
        self.write_config({"ui_settings": {"theme": "dark"}})                      # 以前の config.json（この設定がない）
        self.assertEqual(ConfigManager(self.config_path()).tag_list_font_size, 13)
        self.write_config({"ui_settings": None})
        self.assertEqual(ConfigManager(self.config_path()).tag_list_font_size, 13)

    def test_existing_file_is_merged_with_defaults(self):
        self.write_config({"fixed_tag_count": 3, "ui_settings": {"theme": "light"}, "extra": 1})
        manager = ConfigManager(self.config_path())
        self.assertEqual(manager.fixed_tag_count, 3)
        self.assertEqual(manager.always_delete_tags, DEFAULT_CONFIG["always_delete_tags"])
        # Task009: ui_settings is merged one level deep; missing keys keep defaults.
        self.assertEqual(manager.ui_settings, {**DEFAULT_CONFIG["ui_settings"], "theme": "light"})
        self.assertEqual(manager.external_editor_path, "")
        self.assertEqual(manager.config["extra"], 1)
        # Loading alone does not rewrite the file.
        self.assertEqual(self.read_config()["ui_settings"], {"theme": "light"})

    def test_non_dict_ui_settings_is_kept_as_loaded(self):
        self.write_config({"ui_settings": None})
        self.assertIsNone(ConfigManager(self.config_path()).config["ui_settings"])

    def test_every_ui_setting_works_when_ui_settings_is_not_a_dict(self):
        # 手で直した config.json などで ui_settings が辞書でなくても、どの項目も既定値を返し、書き込める
        defaults = {
            "strip_weights_on_load": True, "dataset_scan_depth": 0, "external_editor_path": "", "language": "auto",
            "tag_list_font_size": 13, "tag_manager_page": "copy", "check_updates_on_startup": True,
            "skipped_update_version": "",
        }
        changed = {
            "strip_weights_on_load": False, "dataset_scan_depth": 2, "external_editor_path": "editor.exe",
            "language": "en", "tag_list_font_size": 20, "tag_manager_page": "edit", "check_updates_on_startup": False,
            "skipped_update_version": "9.9",
        }
        for broken in (None, "text", [1], 5):
            for name, default in defaults.items():
                with self.subTest(ui_settings=broken, name=name):
                    self.write_config({"ui_settings": broken})
                    manager = ConfigManager(self.config_path())
                    self.assertEqual(manager.ui_settings, {})
                    self.assertEqual(getattr(manager, name), default)
                    setattr(manager, name, changed[name])
                    self.assertEqual(getattr(manager, name), changed[name])
                    self.assertEqual(manager.config["ui_settings"], {name: changed[name]})

    def test_non_object_file_falls_back_to_defaults(self):
        self.write_config(["not", "an", "object"])
        with self.assertLogs("core.config_manager", level="WARNING"):
            self.assertEqual(ConfigManager(self.config_path()).config, DEFAULT_CONFIG)

    def test_save_failure_is_logged(self):
        manager = ConfigManager(self.config_path())
        self.config_path().unlink()
        self.config_path().mkdir()  # writing to a directory fails
        with self.assertLogs("core.config_manager", level="ERROR") as logs:
            manager.save()
        self.assertIn("設定保存エラー", logs.output[0])

    def test_config_does_not_share_objects_with_defaults(self):
        defaults_before = json.loads(json.dumps(DEFAULT_CONFIG))
        for manager in (ConfigManager(self.config_path()), ConfigManager(self.config_path())):
            manager.config["always_delete_tags"].append("mutated")
            manager.config["ui_settings"]["theme"] = "mutated"
            manager.config["recent_folders"].append("mutated")
            manager.tag_group_order.append("mutated")
        self.config_path().write_text("{broken", encoding="utf-8")
        with self.assertLogs("core.config_manager", level="WARNING"):
            ConfigManager(self.config_path()).config["custom_tag_groups"]["x"] = []
        self.assertEqual(json.loads(json.dumps(DEFAULT_CONFIG)), defaults_before)
        self.assertEqual(DEFAULT_GROUP_ORDER[-1], "other")
        self.assertNotIn("mutated", DEFAULT_GROUP_ORDER)

    def test_effective_check_tags_excludes_always_delete_tags(self):
        manager = ConfigManager(self.config_path())
        manager.always_delete_tags = ["solo", "masterpiece"]
        manager.check_before_delete_tags = ["1girl", "solo", "smile", "Solo"]
        self.assertEqual(manager.effective_check_tags(), ["1girl", "smile", "Solo"])

    def test_broken_file_is_backed_up_before_falling_back_to_defaults(self):
        self.config_path().write_text("{broken", encoding="utf-8")
        with self.assertLogs("core.config_manager", level="WARNING") as logs:
            manager = ConfigManager(self.config_path())
        self.assertIn("設定読み込みエラー", logs.output[0])
        self.assertEqual(manager.config, DEFAULT_CONFIG)
        # The broken file is moved aside, not silently overwritten.
        self.assertFalse(self.config_path().exists())
        backups = list(self.tmp.glob("config.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
        # A later save writes defaults to config.json and keeps the backup.
        manager.save()
        self.assertEqual(self.read_config(), json.loads(json.dumps(DEFAULT_CONFIG)))
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")

    def test_setters_normalize_values_and_save_round_trip(self):
        manager = ConfigManager(self.config_path())
        manager.always_delete_tags = [" a ", "", "b"]
        manager.check_before_delete_tags = ["  ", "c"]
        manager.fixed_tag_count = -4
        manager.external_editor_path = " C:/editor.exe "
        manager.tag_dictionary_path = None
        manager.tag_dictionary_mode = ""
        manager.other_position = ""
        manager.sort_strict_mode = 1
        manager.save()
        saved = self.read_config()
        self.assertEqual(saved["always_delete_tags"], ["a", "b"])
        self.assertEqual(saved["check_before_delete_tags"], ["c"])
        self.assertEqual(saved["fixed_tag_count"], 0)
        self.assertEqual(saved["ui_settings"]["external_editor_path"], "C:/editor.exe")
        self.assertEqual(saved["tag_dictionary_path"], "")
        self.assertEqual(saved["tag_dictionary_mode"], "legacy")
        self.assertEqual(saved["other_position"], "keep")
        self.assertIs(saved["sort_strict_mode"], True)
        reloaded = ConfigManager(self.config_path())
        self.assertEqual(reloaded.config, manager.config)

    def test_recent_folders_are_resolved_deduplicated_and_capped(self):
        manager = ConfigManager(self.config_path())
        for index in range(12):
            manager.add_recent_folder(str(self.tmp / f"d{index}"))
        manager.add_recent_folder(str(self.tmp / "d5"))
        folders = manager.recent_folders
        self.assertEqual(len(folders), 10)
        self.assertEqual(folders[0], str((self.tmp / "d5").resolve()))
        self.assertEqual(folders.count(str((self.tmp / "d5").resolve())), 1)
        manager.clear_recent_folders()
        self.assertEqual(self.read_config()["recent_folders"], [])

    def test_fixed_tag_positions(self):
        manager = ConfigManager(self.config_path())
        manager.fixed_tag_positions = {"Long_Hair": 2, "  ": 1, "smile": "1"}
        self.assertEqual(manager.get_fixed_tag_positions(), {"long hair": 1, "smile": 0})
        manager.fixed_tag_positions = {"x": 0}
        with self.assertRaises(ValueError):
            manager.get_fixed_tag_positions()

    def test_custom_tag_dict(self):
        manager = ConfigManager(self.config_path())
        manager.custom_tag_groups = {"clothing": [" skirt ", ""], "face_hair": ["Skirt"]}
        self.assertEqual(manager.get_custom_tag_dict(), {"skirt": "clothing", "Skirt": "face_hair"})
        self.assertEqual(manager.get_tag_dictionary_custom_dict(), manager.get_custom_tag_dict())

    def test_without_json_dictionary(self):
        manager = ConfigManager(self.config_path())
        self.assertFalse(manager.tag_dictionary_available)
        self.assertEqual(manager.tag_group_order, DEFAULT_GROUP_ORDER)
        self.assertEqual(manager.get_tag_dictionary_group_order(), DEFAULT_GROUP_ORDER)
        self.assertEqual(manager.get_tag_dictionary_legacy_group_map(), {})
        self.assertIsNone(manager.get_tag_dictionary_index())
        self.assertEqual(manager.load_tag_dictionary_data(), {})
        manager.config["sort_strict_mode"] = True
        self.assertFalse(manager.sort_strict_mode)

    def write_dictionary(self, name, tags, label="髪"):
        path = self.tmp / name
        path.write_text(json.dumps({
            "category_order": ["hair", "other"],
            "categories": {"hair": {"label": label, "tags": tags}, "other": {"tags": []}},
        }, ensure_ascii=False), encoding="utf-8")
        return path

    def test_dictionary_is_cached_until_file_changes(self):
        path = self.write_dictionary("dict.json", ["long hair"])
        manager = ConfigManager(self.config_path())
        manager.tag_dictionary_path = str(path)
        first = manager.load_tag_dictionary_data()
        self.assertIs(manager.load_tag_dictionary_data(), first)
        custom = manager.get_tag_dictionary_custom_dict()
        self.assertIs(manager.get_tag_dictionary_custom_dict(), custom)
        self.assertIs(manager.get_tag_dictionary_index(), manager.get_tag_dictionary_index())
        self.assertIs(manager.get_tag_dictionary_legacy_group_map(),
                      manager.get_tag_dictionary_legacy_group_map())

        # Rewrite with a different size and a later mtime -> reloaded.
        self.write_dictionary("dict.json", ["long hair", "twintails"])
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))
        reloaded = manager.load_tag_dictionary_data()
        self.assertIsNot(reloaded, first)
        self.assertIn("twintails", manager.get_tag_dictionary_custom_dict())
        self.assertEqual(manager.get_tag_dictionary_index()["twintails"], 1)

    def test_same_size_rewrite_with_new_mtime_is_reloaded(self):
        path = self.write_dictionary("dict.json", ["aaaa"])
        manager = ConfigManager(self.config_path())
        manager.tag_dictionary_path = str(path)
        self.assertIn("aaaa", manager.get_tag_dictionary_custom_dict())
        before = path.stat()
        self.write_dictionary("dict.json", ["bbbb"])
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 10_000_000))
        self.assertEqual(path.stat().st_size, before.st_size)
        self.assertIn("bbbb", manager.get_tag_dictionary_custom_dict())

    def test_switching_path_uses_the_new_dictionary(self):
        first = self.write_dictionary("a.json", ["long hair"], label="A")
        second = self.write_dictionary("b.json", ["twintails"], label="B")
        manager = ConfigManager(self.config_path())
        manager.tag_dictionary_path = str(first)
        self.assertEqual(manager.get_category_labels()["hair"], "A")
        manager.tag_dictionary_path = str(second)
        self.assertEqual(manager.get_category_labels()["hair"], "B")
        self.assertEqual(manager.get_tag_dictionary_custom_dict(), {"twintails": "hair"})
        manager.tag_dictionary_path = ""
        self.assertEqual(manager.load_tag_dictionary_data(), {})

    def test_broken_dictionary_raises_and_recovers_after_fix(self):
        path = self.tmp / "dict.json"
        path.write_text("{broken", encoding="utf-8")
        manager = ConfigManager(self.config_path())
        manager.tag_dictionary_path = str(path)
        with self.assertRaises(ValueError):
            manager.load_tag_dictionary_data()
        self.write_dictionary("dict.json", ["long hair"])
        self.assertEqual(manager.get_tag_dictionary_custom_dict(), {"long hair": "hair"})

    def test_category_labels(self):
        manager = ConfigManager(self.config_path())
        labels = manager.get_category_labels()
        self.assertEqual(labels["face_hair"], "顔パーツ・髪")
        manager.tag_dictionary_path = str(self.write_dictionary("dict.json", []))
        labels = manager.get_category_labels()
        self.assertEqual(labels["hair"], "髪")
        self.assertEqual(labels["other"], "other")  # dictionary category without label -> id
        self.assertEqual(labels["face_hair"], "顔パーツ・髪")  # built-in groups stay available

    def test_with_json_dictionary(self):
        dictionary_path = self.tmp / "dict.json"
        dictionary_path.write_text(json.dumps({
            "category_order": ["hair", "attire", "other"],
            "categories": {
                "hair": {"tags": ["long hair"]},
                "attire": {"tags": ["skirt"]},
                "other": {"tags": []},
            },
        }), encoding="utf-8")
        manager = ConfigManager(self.config_path())
        manager.tag_dictionary_path = str(dictionary_path)
        self.assertTrue(manager.tag_dictionary_available)
        self.assertEqual(manager.get_tag_dictionary_group_order(), ["hair", "attire", "other"])
        self.assertEqual(manager.get_tag_dictionary_custom_dict(), {"long hair": "hair", "skirt": "attire"})
        self.assertEqual(manager.get_tag_dictionary_legacy_group_map()["face_hair"], "hair")
        self.assertEqual(manager.get_tag_dictionary_index(), {"long hair": 0, "skirt": 0})
        # Configured order: unknown and "other" entries are dropped, "other" goes last.
        manager.tag_dictionary_group_order = ["other", "attire", "missing", "attire"]
        self.assertEqual(manager.get_tag_dictionary_group_order(), ["attire", "hair", "other"])
        self.assertEqual(manager.tag_group_order, ["attire", "hair", "other"])
        # レビュー #20 L3: 辞書が読めないときは、組み込みの順に戻し、理由をログに出す
        dictionary_path.write_text("{broken", encoding="utf-8")
        with self.assertLogs("core.config_manager", level="WARNING"):
            self.assertEqual(manager.tag_group_order, DEFAULT_GROUP_ORDER)
        manager.config["sort_strict_mode"] = True
        self.assertTrue(manager.sort_strict_mode)


class SortCategoryClassifierTest(TempDirTestCase):
    """get_sort_category_classifier: タブ6がタブ3の整列と同じカテゴリを使うための判定（Issue #5）。"""

    def manager(self, dictionary=None, strict=False):
        manager = ConfigManager(self.tmp / "config.json")
        if dictionary is not None:
            path = self.tmp / "dict.json"
            path.write_text(json.dumps(dictionary), encoding="utf-8")
            manager.tag_dictionary_path = str(path)
        manager.config["sort_strict_mode"] = strict
        return manager

    DICTIONARY = {
        "category_order": ["hair", "attire", "other"],
        "categories": {
            "hair": {"tags": ["long hair"]},
            "attire": {"tags": ["skirt"]},
            "other": {"tags": []},
        },
        "aliases": {"long_hair_alias": "long hair"},
    }

    def test_builtin_categories_include_rule_based_guess(self):
        classify = self.manager().get_sort_category_classifier()
        self.assertEqual(classify("long hair"), "face_hair")
        self.assertEqual(classify("Long_Hair"), "face_hair")  # normalized like tab 3
        self.assertEqual(classify("smile"), "expression")
        self.assertEqual(classify("white shirt"), "clothing")  # rule: "...shirt"
        self.assertEqual(classify("my original tag"), "other")

    def test_user_custom_dictionary_applies_without_json(self):
        manager = self.manager()
        manager.custom_tag_groups = {"pose_action": ["my pose"]}
        self.assertEqual(manager.get_sort_category_classifier()("my pose"), "pose_action")

    def test_json_dictionary_maps_builtin_groups_and_hides_unknown_groups(self):
        classify = self.manager(self.DICTIONARY).get_sort_category_classifier()
        self.assertEqual(classify("long hair"), "hair")
        self.assertEqual(classify("long_hair_alias"), "hair")
        self.assertEqual(classify("skirt"), "attire")
        self.assertEqual(classify("blue eyes"), "hair")  # built-in face_hair -> legacy map -> hair
        self.assertEqual(classify("school uniform"), "attire")  # built-in clothing -> attire
        # Built-in pose_action has no counterpart: tab 3 puts it in "other", so does this.
        self.assertEqual(classify("sitting"), "other")

    def test_strict_mode_sends_tags_outside_dictionary_to_other(self):
        classify = self.manager(self.DICTIONARY, strict=True).get_sort_category_classifier()
        self.assertEqual(classify("long hair"), "hair")
        self.assertEqual(classify("blue eyes"), "other")
        self.assertEqual(classify("school uniform"), "other")

    def test_classifier_is_reused_until_settings_change(self):
        manager = self.manager(self.DICTIONARY)
        first = manager.get_sort_category_classifier()
        self.assertIs(manager.get_sort_category_classifier(), first)
        manager.config["sort_strict_mode"] = True
        second = manager.get_sort_category_classifier()
        self.assertIsNot(second, first)
        self.assertEqual(second("blue eyes"), "other")

        builtin = self.manager()
        classifier = builtin.get_sort_category_classifier()
        self.assertIs(builtin.get_sort_category_classifier(), classifier)
        builtin.custom_tag_groups = {"expression": ["my face"]}
        self.assertEqual(builtin.get_sort_category_classifier()("my face"), "expression")

    def test_group_classifier_is_shared_until_settings_change(self):
        manager = self.manager(self.DICTIONARY)
        first = manager.get_tag_group_classifier()
        self.assertIs(manager.get_tag_group_classifier(), first)
        self.assertEqual(first("long hair"), "hair")
        self.assertEqual(first("sitting"), "pose_action")  # unlike the sort classifier, kept outside the order

        manager.config["sort_strict_mode"] = True
        strict = manager.get_tag_group_classifier()
        self.assertIsNot(strict, first)
        self.assertEqual(strict("sitting"), "other")

        builtin = self.manager()
        classifier = builtin.get_tag_group_classifier()
        self.assertIs(builtin.get_tag_group_classifier(), classifier)
        builtin.custom_tag_groups = {"expression": ["my original tag"]}
        self.assertEqual(builtin.get_tag_group_classifier()("my original tag"), "expression")

    def test_group_classifier_is_rebuilt_when_the_dictionary_file_changes(self):
        manager = self.manager(self.DICTIONARY)
        first = manager.get_tag_group_classifier()
        changed = {"category_order": ["hair", "other"], "categories": {"hair": {"tags": ["long hair", "sitting"]}}}
        (self.tmp / "dict.json").write_text(json.dumps(changed), encoding="utf-8")
        self.assertIsNot(manager.get_tag_group_classifier(), first)
        self.assertEqual(manager.get_tag_group_classifier()("sitting"), "hair")

    def test_unreadable_dictionary_uses_builtin_categories(self):
        manager = self.manager(self.DICTIONARY, strict=True)
        manager.custom_tag_groups = {"expression": ["my original tag"]}
        (self.tmp / "dict.json").write_text("{ broken", encoding="utf-8")
        with self.assertLogs("core.config_manager", "WARNING"):
            classify = manager.get_tag_group_classifier()
        self.assertEqual(classify("long hair"), "face_hair")
        self.assertEqual(classify("my original tag"), "other")  # the user custom dictionary is not used
        with self.assertLogs("core.config_manager", "WARNING"):
            sort_classify = manager.get_sort_category_classifier()
        self.assertEqual(sort_classify("long hair"), "face_hair")
        self.assertEqual(sort_classify("sitting"), "pose_action")

    def test_matches_tab3_sort_order(self):
        from core.tag_sorter import TagSorter

        tags = ["sitting", "skirt", "classroom", "long hair", "blue eyes", "smile", "unknown tag",
                "school uniform", "white shirt"]
        for dictionary, strict in ((None, False), (self.DICTIONARY, False), (self.DICTIONARY, True)):
            manager = self.manager(dictionary, strict)
            order = manager.get_tag_dictionary_group_order()
            classify = manager.get_sort_category_classifier()
            sorted_tags = TagSorter.sort_caption_tags(
                tags, fixed_count=0, group_order=order,
                custom_dict=manager.get_tag_dictionary_custom_dict(),
                legacy_group_map=manager.get_tag_dictionary_legacy_group_map(),
                strict_mode=manager.sort_strict_mode,
            )
            positions = [order.index(classify(tag)) for tag in sorted_tags]
            self.assertEqual(positions, sorted(positions), (dictionary is not None, strict, sorted_tags))
