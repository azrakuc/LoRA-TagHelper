import logging
import copy
import json
import os
import uuid
from pathlib import Path
from typing import Callable, List, Dict, Any, Optional

from .dataset import clamp_scan_depth
from .emotion_dictionary import EmotionRule
from .default_tag_dict import DEFAULT_GROUP_ORDER
from .tag_cleaner import exclude_always_delete_tags
from .tag_sorter import TagSorter
from .tag_dictionary import (
    load_tag_dictionary,
    build_custom_tag_dict,
    build_group_order,
    build_legacy_group_map,
    build_tag_dict_index,
    build_category_labels,
    normalize_tag,
)
from core.app_paths import data_dir
from core.file_safety import backup_corrupt_file
from core.i18n import tr

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = data_dir() / "config.json"
# タグセット作成の「よく使うセット名」の、はじめの例（v0.15）
DEFAULT_TAG_SET_NAMES = ["トリガー (Trigger)", "私服 (casual)"]
# タブ4「タグマネージャー」の画面（最初のものが、初めて開いたときの画面。v0.15）
TAG_MANAGER_PAGES = ("copy", "edit")
# タグを 1 行に 1 つずつ並べる一覧の文字の大きさ（px。設定の「全般」で変える。#8）。標準は、これまでの全体の大きさと同じ
TAG_LIST_FONT_SIZE_MIN = 10
TAG_LIST_FONT_SIZE_DEFAULT = 13
TAG_LIST_FONT_SIZE_MAX = 24

DEFAULT_CONFIG = {
    "always_delete_tags": [
        "bow",
        "bowtie",
        "dress",
        "bra",
        "breasts",
        "clothes lift",
        "clothes pull",
        "dakimakura",
        "frills",
        "gradient",
        "hair ornament",
        "heart",
        "lace",
        "lace trim",
        "lingerie",
        "medium",
        "no humans",
        "greyscale",
        "monochrome",
        "open clothes",
        "panties",
        "plaid",
        "ribbon",
        "shirt",
        "skirt",
        "sky",
        "star",
        "symbol",
        "striped",
        "underwear",
        "solo",
        "white background",
        "transparent background",
        "bangs",
        "jewelry",
        "uniform",
        "cuffs",
        "o-ring",
        "clothes",
        "polka dot",
        "hikarizaka private high school uniform",
        "alternate costume",
        "alternate hairstyle",
        "tachi-e",
        "shiny"
    ],
    "check_before_delete_tags": [
        "apron",
        "bikini",
        "buruma",
        "chibi",
        "flower",
        "hair bow",
        "hair ribbon",
        "hairband",
        "holding",
        "jacket",
        "lowleg",
        "object hug",
        "orgasm",
        "faceless",
        "pants",
        "pantyhose",
        "shoes",
        "sleeveless",
        "socks",
        "tiles",
        "untied",
        "wet clothes",
        "cardigan",
        "thighhighs",
        "hat",
        "choker",
        "sweater",
        "necktie",
        "collar",
        "gloves",
        "kimono",
        "turtleneck",
        "vest",
        "coat",
        "neckerchief",
        "hood",
        "capelet",
        "belt",
        "headband",
        "sash",
        "scarf",
        "hoodie",
        "see-through",
        "cape",
        "hakama",
        "shorts",
        "halterneck",
        "strapless",
        "camisole",
        "ascot",
        "leotard",
        "gem",
        "wristband",
        "armband",
        "bracelet",
        "headdress",
        "corset",
        "t-shirt",
        "sundress",
        "veil",
        "bloomers",
        "raincoat",
        "bodysuit",
        "sailor collar",
        "puffy sleeves",
        "sweater vest",
        "one-piece swimsuit",
        "animal hood",
        "animal ears",
        "animal",
        "twintails",
        "ponytail",
        "weapon",
        "fruit",
        "buckle",
        "suspenders"
    ],
    "recent_folders": [],
    "ui_settings": {
        "thumbnail_size": 160,
        "theme": "dark",
        "auto_clean_on_load": True,
        # 読み込み時に、タグの重み記号（(tag:1.2)、smile:1.2 など）を取り除くか。設定画面で変えられる
        "strip_weights_on_load": True,
        # データセットを読み込む階層。0 はフォルダ直下だけ、最大 5（Issue #26）
        "dataset_scan_depth": 0,
        "external_editor_path": "",
        # 表示言語（auto / ja / en …）。次回の起動から反映（Issue #15）
        "language": "auto",
        # タブ4「タグマネージャー」で最後に開いていた画面（copy: タグコピペ / edit: タグ編集。v0.15）
        "tag_manager_page": "copy",
        # 起動時に、GitHub に新しい版があるかを確かめる（v0.14.5）。設定画面でオフにできる
        "check_updates_on_startup": True,
        # 起動時の確認で「この版は知らせない」を選んだ版（例: 0.14.6）
        "skipped_update_version": "",
        # タグを 1 行に 1 つずつ並べる一覧の文字の大きさ（px、10〜24）。設定の「全般」で変える（#8）
        "tag_list_font_size": TAG_LIST_FONT_SIZE_DEFAULT,
    },
    "fixed_tag_count": 1,
    "tag_group_order": list(DEFAULT_GROUP_ORDER),
    "custom_tag_groups": {},
    "tag_dictionary_path": "",
    "autocomplete_csv_path": "",
    "tag_dictionary_mode": "legacy",
    "tag_dictionary_group_order": [],
    "other_position": "keep",
    "fixed_tag_positions": {},
    # 重み除去の誤削除から除外するタグ。読み込み時の重み記号の除去で、誤って削除・変更されないタグ。
    # 問答無用の削除タグより優先する。
    # 初期値は、重み指定や強調の括弧と取り違えやすい Danbooru タグ（顔文字・時刻）
    "protected_tags": [
        ":3",
        "0:00",
        "7:08",
        "7:24",
        "(o)_(o)",
        "(+)_(+)",
    ],
}


def _file_signature(path: Path) -> tuple:
    """ファイルが変わったことを検知するためのキー（実体パス・更新時刻・サイズ）。"""
    stat = path.stat()
    return (str(path.resolve()), stat.st_mtime_ns, stat.st_size)


def _merge_with_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    """Overlay loaded config on independent copies of the defaults.

    ui_settings is merged one level deep so missing keys keep their defaults.
    """
    config = {**copy.deepcopy(DEFAULT_CONFIG), **data}
    loaded_ui_settings = data.get("ui_settings")
    if isinstance(loaded_ui_settings, dict):
        config["ui_settings"] = {**copy.deepcopy(DEFAULT_CONFIG["ui_settings"]), **loaded_ui_settings}
    return config


def _check_dictionary_shape(dictionary: Any) -> None:
    """読み込んだ JSON が、JSON辞書として扱える形でなければ ValueError。"""
    if not (isinstance(dictionary, dict)
            and isinstance(dictionary.get("categories") or {}, dict)
            and isinstance(dictionary.get("category_order") or [], list)):
        raise ValueError(tr("JSON辞書の形が正しくありません"))


class ConfigManager:
    def __init__(self, config_path: Path = None):
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self.config: Dict[str, Any] = {}
        # JSON辞書の読み込み結果と派生データのキャッシュ（ファイルの更新を検知して破棄）
        self._dictionary_cache_signature: Optional[tuple] = None
        self._dictionary_cache: Dict[str, Any] = {}
        # get_tag_group_classifier / get_sort_category_classifier の結果（判定に使う設定が同じ間は使い回す）
        self._group_classifier_cache: Optional[tuple] = None
        self._sort_category_cache: Optional[tuple] = None
        self.load()

    def load(self) -> None:
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.config = _merge_with_defaults(data)
            except Exception as e:
                backup_path = backup_corrupt_file(self.config_path, "設定ファイル")
                if backup_path is not None:
                    logger.warning(
                        "設定読み込みエラー: %s。デフォルト値を使用します。"
                        "壊れた設定を %s に退避しました。",
                        e, backup_path,
                    )
                else:
                    logger.warning("設定読み込みエラー: %s。デフォルト値を使用します。", e)
                self.config = copy.deepcopy(DEFAULT_CONFIG)
        else:
            self.config = copy.deepcopy(DEFAULT_CONFIG)
            self.save()

    def save(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.config_path.with_name(
                f".{self.config_path.name}.{uuid.uuid4().hex[:8]}.tmp"
            )
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(self.config, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, self.config_path)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
        except Exception as e:
            logger.error("設定保存エラー: %s", e)

    # ---- タグセット作成（v0.15）。どのデータセットでも使う ----
    @property
    def tag_set_names(self) -> List[str]:
        """よく使うセット名。まだ保存していなければ、はじめの例。"""
        names = self.config.get("tag_set_names", DEFAULT_TAG_SET_NAMES)
        return [str(name) for name in names] if isinstance(names, list) else []

    @tag_set_names.setter
    def tag_set_names(self, names: List[str]) -> None:
        self.config["tag_set_names"] = list(dict.fromkeys(n.strip() for n in names if n.strip()))

    @property
    def emotion_rules(self) -> List[EmotionRule]:
        """感情の辞書。形の違う項目（手で直したときなど）は飛ばす。"""
        rules = self.config.get("emotion_rules")
        if not isinstance(rules, list):
            return []
        return [EmotionRule(str(r["name"]), tuple(str(t) for t in r["tags"])) for r in rules
                if isinstance(r, dict) and r.get("name") and isinstance(r.get("tags"), list)]

    @emotion_rules.setter
    def emotion_rules(self, rules: List[EmotionRule]) -> None:
        self.config["emotion_rules"] = [{"name": r.name, "tags": list(r.tags)} for r in rules]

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
    def protected_tags(self) -> List[str]:
        return list(self.config.get("protected_tags", []))

    @protected_tags.setter
    def protected_tags(self, tags: List[str]) -> None:
        self.config["protected_tags"] = [t.strip() for t in tags if t.strip()]

    def effective_always_delete_tags(self) -> List[str]:
        """重み除去の誤削除から除外するタグを除いた、問答無用の削除タグ（両方にあれば除外が優先）。

        比べるときは正規化する（``Foo_Bar`` と ``foo bar`` を同じとみなす）。順序は維持。
        """
        protected = {normalize_tag(tag) for tag in self.protected_tags}
        return [tag for tag in self.always_delete_tags if normalize_tag(tag) not in protected]

    def effective_check_tags(self) -> List[str]:
        """問答無用の削除タグを除いた要チェックタグ（両方にあれば問答無用が優先, 要件5）"""
        return exclude_always_delete_tags(self.check_before_delete_tags, self.effective_always_delete_tags())

    @property
    def recent_folders(self) -> List[str]:
        return self.config.get("recent_folders", [])

    def add_recent_folder(self, folder_path: str) -> None:
        folder_str = str(Path(folder_path).resolve())
        folders = [f for f in self.recent_folders if f != folder_str]
        folders.insert(0, folder_str)
        self.config["recent_folders"] = folders[:10]
        self.save()

    def clear_recent_folders(self) -> None:
        self.config["recent_folders"] = []
        self.save()

    @property
    def ui_settings(self) -> Dict[str, Any]:
        """画面の設定。config.json の値が辞書でなければ（手で直したときなど）、空の辞書とみなす。"""
        settings = self.config.get("ui_settings")
        return settings if isinstance(settings, dict) else {}

    def _ui_value(self, key: str, default: Any = None) -> Any:
        return self.ui_settings.get(key, default)

    def _set_ui_value(self, key: str, value: Any) -> None:
        self.config["ui_settings"] = {**self.ui_settings, key: value}

    @property
    def strip_weights_on_load(self) -> bool:
        """読み込み時にタグの重み記号を取り除くか（初期値はオン。値がなければオンとみなす）。"""
        return bool(self._ui_value("strip_weights_on_load", True))

    @strip_weights_on_load.setter
    def strip_weights_on_load(self, enabled: bool) -> None:
        self._set_ui_value("strip_weights_on_load", bool(enabled))

    @property
    def dataset_scan_depth(self) -> int:
        """データセットを読み込む階層（0〜MAX_SCAN_DEPTH）。"""
        return clamp_scan_depth(self._ui_value("dataset_scan_depth", 0))

    @dataset_scan_depth.setter
    def dataset_scan_depth(self, depth: int) -> None:
        self._set_ui_value("dataset_scan_depth", clamp_scan_depth(depth))

    @property
    def external_editor_path(self) -> str:
        return str(self._ui_value("external_editor_path") or "")

    @external_editor_path.setter
    def external_editor_path(self, path: str) -> None:
        self._set_ui_value("external_editor_path", str(path or "").strip())

    @property
    def language(self) -> str:
        """表示言語の設定値（auto / ja / en …）。実際の言語は起動時に core.i18n で決める。"""
        return str(self._ui_value("language") or "auto")

    @language.setter
    def language(self, value: str) -> None:
        self._set_ui_value("language", str(value or "auto"))

    @property
    def tag_list_font_size(self) -> int:
        """タグの一覧の文字の大きさ（px）。範囲外・数でない値（壊れた config.json など）は標準に戻す。"""
        size = self._ui_value("tag_list_font_size")
        if isinstance(size, int) and not isinstance(size, bool) and TAG_LIST_FONT_SIZE_MIN <= size <= TAG_LIST_FONT_SIZE_MAX:
            return size
        return TAG_LIST_FONT_SIZE_DEFAULT

    @tag_list_font_size.setter
    def tag_list_font_size(self, size: int) -> None:
        if not (isinstance(size, int) and not isinstance(size, bool)
                and TAG_LIST_FONT_SIZE_MIN <= size <= TAG_LIST_FONT_SIZE_MAX):
            raise ValueError(f"tag_list_font_size must be an integer from {TAG_LIST_FONT_SIZE_MIN} to {TAG_LIST_FONT_SIZE_MAX}")
        self._set_ui_value("tag_list_font_size", size)

    @property
    def tag_manager_page(self) -> str:
        """タブ4で最後に開いていた画面（TAG_MANAGER_PAGES のどれか。知らない値なら最初のもの）。"""
        page = self._ui_value("tag_manager_page")
        return page if page in TAG_MANAGER_PAGES else TAG_MANAGER_PAGES[0]

    @tag_manager_page.setter
    def tag_manager_page(self, page: str) -> None:
        if page not in TAG_MANAGER_PAGES:
            raise ValueError(tr("不明な画面です: {page!r}", page=page))
        self._set_ui_value("tag_manager_page", page)

    @property
    def check_updates_on_startup(self) -> bool:
        """起動時に新しい版を確かめるか（初期値はオン。値がなければオンとみなす）。"""
        return bool(self._ui_value("check_updates_on_startup", True))

    @check_updates_on_startup.setter
    def check_updates_on_startup(self, enabled: bool) -> None:
        self._set_ui_value("check_updates_on_startup", bool(enabled))

    @property
    def skipped_update_version(self) -> str:
        """起動時の確認で知らせない版（なければ空）。"""
        return str(self._ui_value("skipped_update_version") or "")

    @skipped_update_version.setter
    def skipped_update_version(self, version: str) -> None:
        self._set_ui_value("skipped_update_version", str(version or ""))

    @property
    def fixed_tag_count(self) -> int:
        return self.config.get("fixed_tag_count", 1)

    @fixed_tag_count.setter
    def fixed_tag_count(self, count: int) -> None:
        self.config["fixed_tag_count"] = max(0, int(count))

    @property
    def fixed_tag_positions(self) -> Dict[str, int]:
        return self.config.get("fixed_tag_positions", {})

    @fixed_tag_positions.setter
    def fixed_tag_positions(self, positions: Dict[str, int]) -> None:
        self.config["fixed_tag_positions"] = dict(positions)

    def get_fixed_tag_positions(self) -> Dict[str, int]:
        """Return normalized fixed positions as zero-based indexes for TagSorter."""
        result: Dict[str, int] = {}
        for tag, position in self.fixed_tag_positions.items():
            normalized_tag = normalize_tag(tag)
            if not normalized_tag:
                continue
            numeric_position = int(position)
            if numeric_position < 1:
                raise ValueError(tr("タグ '{tag}' の固定位置は1以上で指定してください", tag=tag))
            result[normalized_tag] = numeric_position - 1
        return result

    @property
    def tag_group_order(self) -> List[str]:
        if self.tag_dictionary_path:
            return self.get_tag_dictionary_group_order()
        return list(self.config.get("tag_group_order", DEFAULT_GROUP_ORDER))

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

    @property
    def tag_dictionary_path(self) -> str:
        return self.config.get("tag_dictionary_path", "")

    @tag_dictionary_path.setter
    def tag_dictionary_path(self, path: str) -> None:
        self.config["tag_dictionary_path"] = str(path or "")

    @property
    def autocomplete_csv_path(self) -> str:
        return str(self.config.get("autocomplete_csv_path", "") or "")

    @autocomplete_csv_path.setter
    def autocomplete_csv_path(self, path: str) -> None:
        self.config["autocomplete_csv_path"] = str(path or "").strip()

    @property
    def tag_dictionary_available(self) -> bool:
        path = self.tag_dictionary_path
        return bool(path and Path(path).is_file())

    @property
    def tag_dictionary_mode(self) -> str:
        return self.config.get("tag_dictionary_mode", "legacy")

    @tag_dictionary_mode.setter
    def tag_dictionary_mode(self, mode: str) -> None:
        self.config["tag_dictionary_mode"] = str(mode or "legacy")

    @property
    def other_position(self) -> str:
        return self.config.get("other_position", "keep")

    @other_position.setter
    def other_position(self, value: str) -> None:
        self.config["other_position"] = str(value or "keep")

    def load_tag_dictionary_data(self) -> Dict[str, Any]:
        """設定中のJSON辞書を返す。

        読み込み結果はファイルのパス・更新時刻・サイズをキーにキャッシュし、
        ファイルが変わったときだけ読み直す。戻り値は共有オブジェクトなので
        呼び出し側で書き換えないこと（編集する場合は load_tag_dictionary で別途読む）。
        読めないときは例外を出す。表示や集計には tag_dictionary_for_display を使う。
        """
        path = self.tag_dictionary_path
        if not path or not Path(path).is_file():
            return {}
        try:
            # 読み込み前に署名を取る。読み込み中に更新されても次回は署名が変わり読み直される。
            signature = _file_signature(Path(path))
            if signature != self._dictionary_cache_signature:
                dictionary = load_tag_dictionary(Path(path))
                _check_dictionary_shape(dictionary)
                self._dictionary_cache = {"dictionary": dictionary}
                self._dictionary_cache_signature = signature
            return self._dictionary_cache["dictionary"]
        except FileNotFoundError:
            # The file may have been removed after the existence check.
            return {}

    def tag_dictionary_for_display(self) -> Dict[str, Any]:
        """表示や集計に使う JSON辞書。辞書がない・読めないときは空（組み込みの名前と順で表示する）。

        タグや辞書を書き換える処理には使わない（読めないことを、エラーとして知らせる）。
        """
        # 一部だけが使えない辞書（aliases の形が違うなど）も、画面ごとに分かれないよう、全体を使わない
        error = self.tag_dictionary_error()
        if error:
            logger.warning("JSON辞書を読めないため、組み込みの内容で表示します: %s", error)
            return {}
        return self.load_tag_dictionary_data()

    def tag_dictionary_error(self) -> str:
        """設定中の JSON辞書が使えない理由。辞書がない・使えるときは空文字。"""
        try:
            self.get_tag_dictionary_custom_dict()
            self.get_tag_dictionary_legacy_group_map()
            self.get_tag_dictionary_index()
        except Exception as error:  # noqa: BLE001 - 理由をそのまま画面に出す
            return str(error) or type(error).__name__
        return ""

    def _cached_dictionary_value(self, name: str, builder, dictionary: Dict[str, Any]):
        """load_tag_dictionary_data 直後に呼び、辞書から作る派生データをキャッシュする。"""
        cache = self._dictionary_cache
        if cache.get("dictionary") is not dictionary:
            return builder(dictionary)
        if name not in cache:
            cache[name] = builder(dictionary)
        return cache[name]

    def get_tag_dictionary_custom_dict(self) -> Dict[str, str]:
        """{正規化タグ: カテゴリID}。JSON辞書使用時の戻り値は共有キャッシュなので書き換えないこと。"""
        if not self.tag_dictionary_available:
            return self.get_custom_tag_dict()
        dictionary = self.load_tag_dictionary_data()
        if not dictionary:
            return self.get_custom_tag_dict()
        return self._cached_dictionary_value("custom_dict", build_custom_tag_dict, dictionary)

    def get_tag_dictionary_group_order(self) -> List[str]:
        dictionary = self.tag_dictionary_for_display()
        if not dictionary:
            return list(self.config.get("tag_group_order", DEFAULT_GROUP_ORDER))

        dictionary_order = build_group_order(dictionary)
        configured_order = self.config.get("tag_dictionary_group_order", [])
        if not isinstance(configured_order, list) or not configured_order:
            return dictionary_order

        available = set(dictionary_order)
        ordered = []
        for category in configured_order:
            if isinstance(category, str) and category in available and category not in ordered and category != "other":
                ordered.append(category)
        ordered.extend(category for category in dictionary_order if category not in ordered and category != "other")
        if "other" in available:
            ordered.append("other")
        return ordered

    @property
    def tag_dictionary_group_order(self) -> List[str]:
        return list(self.config.get("tag_dictionary_group_order", []))

    @tag_dictionary_group_order.setter
    def tag_dictionary_group_order(self, order: List[str]) -> None:
        self.config["tag_dictionary_group_order"] = list(order)

    def get_tag_dictionary_legacy_group_map(self) -> Dict[str, str]:
        if not self.tag_dictionary_available:
            return {}
        dictionary = self.load_tag_dictionary_data()
        if not dictionary:
            return {}
        return self._cached_dictionary_value("legacy_group_map", build_legacy_group_map, dictionary)

    @property
    def sort_strict_mode(self) -> bool:
        """JSON辞書設定時の厳密モード。

        True のとき、辞書に未登録のタグを組み込みDanbooru辞書やルールベース判定へ
        フォールバックさせず、強制的に 'other' へ送る（SPEC_v0_4.md §5, §8）。
        デフォルト False（既存設定ファイルにキーがない場合も False として扱う）。
        """
        return bool(self.tag_dictionary_available and self.config.get("sort_strict_mode", False))

    @sort_strict_mode.setter
    def sort_strict_mode(self, value: bool) -> None:
        self.config["sort_strict_mode"] = bool(value)

    def get_tag_dictionary_index(self) -> Optional[Dict[str, int]]:
        """JSON辞書設定時にタグ→辞書インデックスの辞書を返す。未設定時は None。

        バケット内ソートキーとして使用し、サブカテゴリ順の整列を実現する
        （SPEC_v0_4.md §4.4.1, §6.4, §8）。
        """
        if not self.tag_dictionary_available:
            return None
        dictionary = self.load_tag_dictionary_data()
        if not dictionary:
            return None
        return self._cached_dictionary_value("tag_dict_index", build_tag_dict_index, dictionary)

    def get_tag_group_classifier(self) -> Callable[[str], str]:
        """タグ → カテゴリID を返す判定関数。カテゴリを判定する画面と処理は、これを使う。

        TagSorter と同じ判定（JSON辞書 / カスタム辞書 → 組み込み辞書 → ルール推定、legacy_group_map と
        厳密モードを反映）。判定に使う設定が同じ間は、同じ関数を返す。JSON辞書が読めないときは、
        組み込みの分け方（組み込み辞書 → ルール推定）にする。
        """
        try:
            custom_dict = self.get_tag_dictionary_custom_dict()
            legacy_group_map = self.get_tag_dictionary_legacy_group_map()
            strict_mode = self.sort_strict_mode
        except Exception as error:  # noqa: BLE001 - 辞書が読めなくても組み込みの分け方で動かす
            logger.warning("JSON辞書を読めないため、組み込みの分け方を使います: %s", error)
            custom_dict, legacy_group_map, strict_mode = None, None, False
        # JSON辞書の派生データはキャッシュ済みの同一オブジェクトなので同一性で比較できる。
        # 組み込み分類のカスタム辞書は毎回作られるため、内容で比較する。
        cache = self._group_classifier_cache
        if (cache and (cache[0] is custom_dict or cache[0] == custom_dict)
                and (cache[1] is legacy_group_map or cache[1] == legacy_group_map)
                and cache[2] == strict_mode):
            return cache[3]

        classify = TagSorter.build_group_classifier(custom_dict, legacy_group_map, strict_mode)
        self._group_classifier_cache = (custom_dict, legacy_group_map, strict_mode, classify)
        return classify

    def get_sort_category_classifier(self) -> Callable[[str], str]:
        """タグ → タブ3の整列で入るカテゴリID を返す判定関数。

        get_tag_group_classifier の結果のうち、カテゴリ順にないカテゴリは、整列でも末尾（other）に
        並ぶため "other" を返す。
        """
        classify_group = self.get_tag_group_classifier()
        # tag_group_order と違い、JSON辞書を使わないときもカテゴリ順の設定を見る
        order = tuple(self.get_tag_dictionary_group_order())
        cache = self._sort_category_cache
        if cache and cache[0] is classify_group and cache[1] == order:
            return cache[2]

        known = frozenset(order)

        def classify(tag: str) -> str:
            group = classify_group(tag)
            return group if group in known else "other"

        self._sort_category_cache = (classify_group, order, classify)
        return classify

    def get_category_labels(self) -> Dict[str, str]:
        """カテゴリID→表示名。JSON辞書のラベルを優先し、なければ組み込みグループ名。"""
        return build_category_labels(self.tag_dictionary_for_display())

