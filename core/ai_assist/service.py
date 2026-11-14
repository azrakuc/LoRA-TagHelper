"""AIタグ補完の部品（設定・辞書・カテゴリ・LLM・使用量）をまとめて管理する."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from ..tag_suggester import TagSuggester
from .assistant import Assistant
from .booru_dictionary import DictConfig, TagDictionary
from .categories import CategoryMap
from .llm import create_provider
from .llm.usage import ResponseCache, UsageTracker
from .settings import AISettings
from core.i18n import tr

logger = logging.getLogger(__name__)

USAGE_FILE_NAME = "ai_usage.json"
CACHE_FILE_NAME = "ai_cache.json"


class AIAssistService:
    """GUI スレッドから使う。辞書の読み込み（load_dictionary）だけはワーカースレッドで実行してよい."""

    def __init__(self, config_mgr, data_dir: Optional[Path] = None) -> None:
        self.config_mgr = config_mgr
        data_dir = Path(data_dir) if data_dir else Path(config_mgr.config_path).parent
        self.settings = AISettings.from_config(config_mgr.config)
        self.tracker = UsageTracker(data_dir / USAGE_FILE_NAME, self.settings.rpm_limit, self.settings.rpd_limit)
        self.cache = ResponseCache(data_dir / CACHE_FILE_NAME)
        self.dictionary: TagDictionary | None = None
        self.loaded_dictionary_path: Path | None = None
        self._categories: CategoryMap | None = None
        self._assistant: Assistant | None = None

    # ---------------------------------------------------------------- 辞書
    def dictionary_path(self) -> Path:
        """オートコンプリートと同じ Danbooru タグ CSV を使う."""
        configured = self.config_mgr.autocomplete_csv_path
        return Path(configured) if configured else TagSuggester.default_csv_path()

    def dictionary_is_current(self) -> bool:
        return self.dictionary is not None and self.loaded_dictionary_path == self.dictionary_path()

    def load_dictionary(self, report_progress: Callable[[str, int, int], None] | None = None) -> int:
        """タグ辞書と逆引き索引を作る（重いので裏で実行する）。読み込んだ件数を返す."""
        path = self.dictionary_path()
        if not path.is_file():
            raise FileNotFoundError(
                tr("Danbooruタグ辞書CSVが見つかりません: {path}\n設定画面の「オートコンプリート辞書」で danbooru-machine-jp.csv などを指定してください。", path=path)
            )
        if report_progress:
            report_progress(tr("タグ辞書を読み込み中"), 0, 2)
        dictionary = TagDictionary.load(DictConfig(path=str(path)))
        if report_progress:
            report_progress(tr("逆引き索引を作成中"), 1, 2)
        dictionary.prepare_search()
        # 読み込みが終わってから差し替える（途中の状態を他から見せない）
        self.dictionary = dictionary
        self.loaded_dictionary_path = path
        self._assistant = None
        return len(dictionary)

    # ---------------------------------------------------------------- カテゴリ
    def categories(self) -> CategoryMap:
        if self._categories is None:
            self._categories = CategoryMap.from_config(self.config_mgr)
        return self._categories

    def refresh_categories(self) -> None:
        """タグ辞書・カテゴリ順・問答無用タグの変更後に呼ぶ."""
        self._categories = None
        self._assistant = None

    # ---------------------------------------------------------------- 設定
    def save_settings(self, settings: AISettings) -> None:
        self.settings = settings
        settings.to_config(self.config_mgr.config)
        self.config_mgr.save()
        self.apply_settings()

    def reload_settings(self) -> None:
        self.settings = AISettings.from_config(self.config_mgr.config)
        self.apply_settings()

    def apply_settings(self) -> None:
        self.tracker.rpm = self.settings.rpm_limit
        self.tracker.rpd = self.settings.rpd_limit
        self._assistant = None

    # ---------------------------------------------------------------- 問い合わせ
    def assistant(self) -> Assistant:
        """LLM への問い合わせ役。辞書未読み込み・APIキー未設定なら例外."""
        if self.dictionary is None:
            raise RuntimeError(tr("タグ辞書を読み込み中、または読み込めていません（設定のオートコンプリート辞書を確認）"))
        if self._assistant is None:
            provider = create_provider(self.settings)
            self._assistant = Assistant(
                self.settings, self.dictionary, self.categories(), provider, self.tracker, self.cache
            )
        return self._assistant
