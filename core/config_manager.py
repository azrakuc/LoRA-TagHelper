import json
import os
from pathlib import Path
from typing import List, Dict, Any, Tuple

from .default_tag_dict import DEFAULT_GROUP_ORDER

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

DEFAULT_CONFIG = {
    "always_delete_tags": [
        "masterpiece",
        "best quality",
        "high quality",
        "ultra-detailed",
        "absurdres"
    ],
    "check_before_delete_tags": [
        "1girl",
        "solo",
        "looking at viewer",
        "smile",
        "standing",
        "sitting",
        "simple background",
        "white background"
    ],
    "recent_folders": [],
    "ui_settings": {
        "thumbnail_size": 160,
        "theme": "dark",
        "auto_clean_on_load": True
    },
    "fixed_tag_count": 1,
    "tag_group_order": DEFAULT_GROUP_ORDER,
    "custom_tag_groups": {}
}



class ConfigManager:
    def __init__(self, config_path: Path = None):
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self.config: Dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.config = {**DEFAULT_CONFIG, **data}
            except Exception as e:
                print(f"設定読み込みエラー: {e}。デフォルト値を使用します。")
                self.config = DEFAULT_CONFIG.copy()
        else:
            self.config = DEFAULT_CONFIG.copy()
            self.save()

    def save(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"設定保存エラー: {e}")

    @property
    def always_delete_tags(self) -> List[str]:
        return self.config.get("always_delete_tags", [])

    @always_delete_tags.setter
    def always_delete_tags(self, tags: List[str]) -> None:
        self.config["always_delete_tags"] = [t.strip() for t in tags if t.strip()]

    @property
    def check_before_delete_tags(self) -> List[str]:
        return self.config.get("check_before_delete_tags", [])

    @check_before_delete_tags.setter
    def check_before_delete_tags(self, tags: List[str]) -> None:
        self.config["check_before_delete_tags"] = [t.strip() for t in tags if t.strip()]

    @property
    def recent_folders(self) -> List[str]:
        return self.config.get("recent_folders", [])

    def add_recent_folder(self, folder_path: str) -> None:
        folder_str = str(Path(folder_path).resolve())
        folders = [f for f in self.recent_folders if f != folder_str]
        folders.insert(0, folder_str)
        self.config["recent_folders"] = folders[:10]
        self.save()

    @property
    def ui_settings(self) -> Dict[str, Any]:
        return self.config.get("ui_settings", {})

    @property
    def fixed_tag_count(self) -> int:
        return self.config.get("fixed_tag_count", 1)

    @fixed_tag_count.setter
    def fixed_tag_count(self, count: int) -> None:
        self.config["fixed_tag_count"] = max(0, int(count))

    @property
    def tag_group_order(self) -> List[str]:
        return self.config.get("tag_group_order", DEFAULT_GROUP_ORDER)

    @tag_group_order.setter
    def tag_group_order(self, order: List[str]) -> None:
        self.config["tag_group_order"] = list(order)

    @property
    def custom_tag_groups(self) -> Dict[str, List[str]]:
        return self.config.get("custom_tag_groups", {})

    @custom_tag_groups.setter
    def custom_tag_groups(self, groups: Dict[str, List[str]]) -> None:
        self.config["custom_tag_groups"] = groups

    def get_custom_tag_dict(self) -> Dict[str, str]:
        """カスタム辞書を { tag: group_id } の辞書形式で展開"""
        result = {}
        for group_id, tag_list in self.custom_tag_groups.items():
            for t in tag_list:
                cleaned = t.strip()
                if cleaned:
                    result[cleaned] = group_id
        return result

    def get_duplicate_tags(self) -> List[str]:
        """両方のリストに重複登録されているタグ一覧を返す"""
        always_set = set(self.always_delete_tags)
        check_set = set(self.check_before_delete_tags)
        return sorted(list(always_set & check_set))

    def import_tags_from_text(self, text: str) -> List[str]:
        """カンマ区切りまたは改行区切りのテキストからタグリストを生成"""
        lines = text.replace(",", "\n").splitlines()
        tags = []
        for line in lines:
            tag = line.strip()
            if tag and tag not in tags:
                tags.append(tag)
        return tags

