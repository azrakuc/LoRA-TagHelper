"""タグの訳（日本語）を引く・保存する・自動翻訳で補う。

訳は次の順に探す（先に見つかったものを使う）:

1. JSON辞書の ``translations``（{正規化したタグ: 訳}）。手で書いた・確かめた訳。
2. Danbooru タグ CSV（オートコンプリート辞書）の2列目。
3. JSON辞書の ``machine_translations``。自動翻訳の訳。訳したらすぐ辞書に書く（手で登録しなくても残る）。
   画面では色を変えて出し、手で直すと 1 へ移る（自動翻訳の印が消える）。
4. 自動翻訳のキャッシュファイル。JSON辞書がないときの置き場所。辞書を設定したら 3 へ写す。

自動翻訳は、設定でオンにした人だけが使う（最初はオフ）。さらに「自動で翻訳する」をオンにすると、データセットを
読み込んだあと、タブ2を最初に開いたときに、訳のないタグを自動で訳す（オフなら、ボタンを押したときだけ）。
翻訳サービスは2つから選ぶ:

- ``ai``（既定）: AIタグ補完の設定（Gemini / OpenAI互換）をそのまま使う。APIキーも同じ。
  使用回数は AIタグ補完と同じ記録（ai_usage.json）に数え、「1日あたりの上限」に対する割合でアラートを出す。
- ``google``: Google翻訳（Cloud Translation API v2）。請求先アカウントの登録が必要。
  月ごとの送信文字数を数え、無料枠（既定 50万文字/月）に対する割合でアラートを出す。

どちらも数えるのはこのアプリが送った分だけ（同じキー・請求先のほかの利用は含まない）。
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.error
import urllib.request
import uuid
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .dictionary_io import backup_dictionary_file, save_dictionary_atomic
from .file_safety import backup_corrupt_file
from .i18n import tr
from .tag_dictionary import load_tag_dictionary, normalize_tag

logger = logging.getLogger(__name__)

SOURCE_DICTIONARY = "dictionary"
SOURCE_CSV = "csv"
SOURCE_MACHINE = "machine"

SERVICE_AI = "ai"
SERVICE_GOOGLE = "google"
SERVICES = (SERVICE_AI, SERVICE_GOOGLE)

TRANSLATIONS_KEY = "translations"
MACHINE_TRANSLATIONS_KEY = "machine_translations"
CONFIG_KEY = "tag_translation"
LEGACY_CONFIG_KEY = "google_translate"  # 開発中の版の設定（Google翻訳のみ）
STORE_FILE_NAME = "tag_translation_cache.json"
KEYRING_PROVIDER = "google_translate"
API_URL = "https://translation.googleapis.com/language/translate/v2"
DEFAULT_FREE_CHARS = 500_000   # Cloud Translation の無料枠（1か月あたりの文字数）
DEFAULT_ALERT_PERCENT = 80
MAX_TEXTS_PER_REQUEST = 100    # Google翻訳: API は1回で128件まで。余裕を持たせる
AI_BATCH_SIZE = 30             # AI: 1回に送るタグの数（既定の最大出力トークン 1024 に収まる量）

AI_TRANSLATION_SCHEMA = {
    "type": "object",
    "properties": {"t": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}},
    "required": ["t"],
}
AI_SYSTEM_PROMPT = (
    "You translate Danbooru-style image tags into short, natural Japanese for a tag list.\n"
    "Input: a JSON array of tags.\n"
    'Output: JSON {"t": [[tag, japanese], ...]} with every input tag exactly as given, in the same order.\n'
    "- Use common Japanese wording (e.g. long hair → 長い髪, 1girl → 女の子1人, hair bow → 髪のリボン).\n"
    "- For character or series names, give the usual Japanese name in katakana or kanji.\n"
    "- If a tag is a meaningless code or note, transliterate it in katakana.\n"
    "- Keep each translation under 20 characters. No explanations."
)


@dataclass
class TranslationBatch:
    """通信で訳せた分（まだ保存していない）。fetch_* が集め、commit が保存する。

    別スレッドで通信し、保存は画面のスレッドで行うために分けてある（レビュー #20 M3）。
    """
    results: Dict[str, str] = field(default_factory=dict)   # 正規化したタグ → 訳
    chars_sent: int = 0                                      # Google翻訳: 送れた文字数（使用量に足す）


class TranslationError(Exception):
    """自動翻訳に失敗した（メッセージはそのまま画面に出す）。done は失敗までに訳せた件数。

    batch は、失敗までに訳せた分（保存はこれから）。画面側はこれを commit して、訳せた分を残す。
    """

    def __init__(self, message: str, done: int = 0, batch: Optional["TranslationBatch"] = None):
        super().__init__(message)
        self.done = done
        self.batch = batch


# ---------------------------------------------------------------- 設定
@dataclass
class TranslationSettings:
    enabled: bool = False
    service: str = SERVICE_AI
    free_chars: int = DEFAULT_FREE_CHARS    # Google翻訳の無料枠（文字/月）
    alert_percent: int = DEFAULT_ALERT_PERCENT
    # データセットを読み込んだあと、タブ2を最初に開いたときに、訳のないタグを自動で訳す。
    # enabled（AI翻訳・機械翻訳を使う）がオンのときだけ効く。後ろに足した項目なので、位置引数で作る今までの呼び出しを壊さない
    auto_translate: bool = False

    @property
    def runs_automatically(self) -> bool:
        """読み込んだあとに自動で訳すか（「AI翻訳・機械翻訳を使う」と「自動で翻訳する」の両方がオンのとき）。"""
        return self.enabled and self.auto_translate

    @classmethod
    def from_config(cls, config: dict) -> "TranslationSettings":
        data = config.get(CONFIG_KEY)
        if data is None and isinstance(config.get(LEGACY_CONFIG_KEY), dict):
            data = dict(config[LEGACY_CONFIG_KEY], service=SERVICE_GOOGLE)
        data = data or {}
        settings = cls()
        settings.enabled = bool(data.get("enabled", False))
        settings.auto_translate = bool(data.get("auto_translate", False))
        if data.get("service") in SERVICES:
            settings.service = data["service"]
        try:
            settings.free_chars = max(1, int(data.get("free_chars", DEFAULT_FREE_CHARS)))
            settings.alert_percent = min(100, max(1, int(data.get("alert_percent", DEFAULT_ALERT_PERCENT))))
        except (TypeError, ValueError):
            pass
        return settings

    def to_config(self, config: dict) -> None:
        config[CONFIG_KEY] = {"enabled": self.enabled, "service": self.service, "free_chars": self.free_chars,
                              "alert_percent": self.alert_percent, "auto_translate": self.auto_translate}
        config.pop(LEGACY_CONFIG_KEY, None)


def get_google_api_key() -> str:
    """資格情報マネージャー → 環境変数 GOOGLE_TRANSLATE_API_KEY の順に探す。"""
    from .ai_assist.settings import get_api_key
    return get_api_key(KEYRING_PROVIDER)


def set_google_api_key(key: str) -> None:
    from .ai_assist.settings import set_api_key
    set_api_key(KEYRING_PROVIDER, key)


# ---------------------------------------------------------------- キャッシュと Google の使用量
def _month(today: Optional[date] = None) -> str:
    return (today or date.today()).strftime("%Y-%m")


class TranslationStore:
    """自動翻訳の結果（キャッシュ）と、Google翻訳の月ごとの送信文字数を1つのファイルに保存する。

    AI の使用回数は AIタグ補完と同じ記録（UsageTracker）に数えるので、ここには持たない。
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.cache: Dict[str, str] = {}
        self.usage: Dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            cache = {str(k): str(v) for k, v in (data.get("cache") or {}).items()}
            usage = {str(k): int(v) for k, v in (data.get("usage") or {}).items()}
        except OSError as error:
            logger.warning("自動翻訳のキャッシュを読めませんでした（空で始めます）: %s", error)
        except (ValueError, TypeError, AttributeError) as error:
            # 壊れている: 初期値で始めて上書きすると、訳と Google 翻訳の今月の使用量が失われるので、退避して残す
            backup = backup_corrupt_file(self.path, "自動翻訳のキャッシュ")
            logger.warning("自動翻訳のキャッシュが壊れていたため、空で始めます（%s）。壊れたファイルは %s に退避しました",
                           error, backup)
        else:
            self.cache, self.usage = cache, usage

    def month_usage(self, today: Optional[date] = None) -> int:
        return self.usage.get(_month(today), 0)

    def add_usage(self, chars: int, today: Optional[date] = None) -> None:
        month = _month(today)
        self.usage[month] = self.usage.get(month, 0) + chars

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(json.dumps({"usage": self.usage, "cache": self.cache}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise


@dataclass
class UsageStatus:
    """使用量と上限（limit が 0 なら上限なし: 割合は 0、アラートは出さない）。"""
    used: int
    limit: int
    alert_percent: int

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.limit if self.limit else 0.0

    @property
    def alert(self) -> bool:
        return bool(self.limit) and self.percent >= self.alert_percent

    def after(self, amount: int) -> "UsageStatus":
        return UsageStatus(self.used + amount, self.limit, self.alert_percent)

    @property
    def over(self) -> bool:
        return bool(self.limit) and self.used > self.limit


# ---------------------------------------------------------------- Google翻訳 API
def google_translate(texts: List[str], api_key: str, *, source: str = "en", target: str = "ja",
                     timeout: float = 20.0) -> List[str]:
    """Cloud Translation API (v2) で texts を訳す。順番どおりの訳を返す。"""
    body = json.dumps({"q": texts, "source": source, "target": target, "format": "text"}).encode("utf-8")
    # API キーは URL に付けず、ヘッダーで送る（URL はアクセス記録などに残りやすい。レビュー #20 L2）
    request = urllib.request.Request(
        API_URL, data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "X-goog-api-key": api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            message = json.loads(error.read().decode("utf-8")).get("error", {}).get("message", "")
        except (ValueError, OSError, AttributeError):
            message = ""
        raise TranslationError(f"HTTP {error.code}: {message or error.reason}") from error
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise TranslationError(str(getattr(error, "reason", error))) from error
    translations = data.get("data", {}).get("translations", [])
    if len(translations) != len(texts):
        raise TranslationError(tr("応答の件数が送信した件数と一致しません"))
    return [html.unescape(str(item.get("translatedText", ""))) for item in translations]


# ---------------------------------------------------------------- AI（AIタグ補完の設定）
def parse_ai_translations(text: str, keys: Iterable[str]) -> Dict[str, str]:
    """AI の応答 {"t": [[tag, 訳], ...]} から、送ったタグの訳だけを取り出す（キーは正規化したタグ）。"""
    wanted = {normalize_tag(key) for key in keys}
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(cleaned)
    except ValueError:
        return {}
    pairs = data.get("t") if isinstance(data, dict) else data
    result = {}
    for pair in pairs if isinstance(pairs, list) else []:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            key, translated = normalize_tag(str(pair[0])), str(pair[1]).strip()
            if key in wanted and translated:
                result[key] = translated
    return result


def ai_usage_status(tracker, daily_limit: int, alert_percent: int) -> UsageStatus:
    """今日の AI の使用回数（AIタグ補完と合わせた回数）と、1日あたりの上限。"""
    used = int(tracker.today().get("requests", 0)) if tracker is not None else 0
    return UsageStatus(used, max(0, int(daily_limit or 0)), alert_percent)


# ---------------------------------------------------------------- 訳の検索・保存
class TagTranslator:
    """タグ → (訳, 出どころ)。辞書の訳は ConfigManager から毎回読む（ファイルが変われば読み直される）。"""

    def __init__(self, config_mgr, store: TranslationStore,
                 translate_func: Callable[[List[str], str], List[str]] = google_translate):
        self.config_mgr = config_mgr
        self.store = store
        self.translate_func = translate_func
        self.csv_translations: Dict[str, str] = {}
        self._backed_up: set = set()

    @property
    def settings(self) -> TranslationSettings:
        return TranslationSettings.from_config(self.config_mgr.config if self.config_mgr else {})

    # 出どころ
    def set_csv_entries(self, entries: Iterable) -> None:
        """TagSuggester.entries（tag, translation）から CSV の訳を作る。"""
        self.csv_translations = {}
        for entry in entries:
            text = str(getattr(entry, "translation", "") or "").strip()
            key = normalize_tag(getattr(entry, "tag", ""))
            if key and text and key not in self.csv_translations:
                self.csv_translations[key] = text

    def dictionary_translations(self) -> "DictionaryTranslations":
        """設定中の JSON辞書の訳（手で書いた訳と自動翻訳の訳）。辞書がない・読めないときは空。"""
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            return DictionaryTranslations()
        return DictionaryTranslations.from_dictionary(self.config_mgr.tag_dictionary_for_display())

    def lookup(self, tag: str, tables: Optional["DictionaryTranslations"] = None) -> Tuple[str, str]:
        """(訳, 出どころ)。見つからなければ ("", "")。多数を引くときは tables を渡すと速い。"""
        key = normalize_tag(tag)
        if not key:
            return "", ""
        tables = self.dictionary_translations() if tables is None else tables
        for source, table in ((SOURCE_DICTIONARY, tables.manual), (SOURCE_CSV, self.csv_translations),
                              (SOURCE_MACHINE, tables.machine), (SOURCE_MACHINE, self.store.cache)):
            text = table.get(key, "")
            if text:
                return text, source
        return "", ""

    def untranslated(self, tags: Iterable[str]) -> List[str]:
        """訳がないタグ（正規化したキー、重複なし、順序は保つ）。"""
        tables = self.dictionary_translations()
        result = []
        seen = set()     # list の in は、タグの種類が数万になると 2 乗で遅くなる（データセット全体を渡すため）
        for tag in tags:
            key = normalize_tag(tag)
            if key and key not in seen:
                seen.add(key)
                if not self.lookup(key, tables)[0]:
                    result.append(key)
        return result

    # 辞書への保存
    def _write_dictionary(self, update: Callable[[dict], bool]) -> bool:
        """設定中の JSON辞書を読み、update で書き換えて保存する。変わらなければ書かない。

        バックアップは辞書ファイルごとに起動中1回だけ作る。変わって保存したら True。
        """
        path = Path(self.config_mgr.tag_dictionary_path)
        dictionary = load_tag_dictionary(path)
        if not update(dictionary):
            return False
        if str(path) not in self._backed_up:
            backup_dictionary_file(path)
            self._backed_up.add(str(path))
        save_dictionary_atomic(path, dictionary)
        return True

    def set_dictionary_translation(self, tag: str, text: str) -> None:
        """手で直した訳を JSON辞書の translations に書く（自動翻訳の訳は消える）。

        空にしたときは、手の訳も自動翻訳の訳（辞書とキャッシュ）も消して「訳なし」に戻す。
        """
        if not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            raise ValueError(tr("JSON辞書が設定されていません"))
        self._write_dictionary(lambda dictionary: apply_translations(dictionary, {tag: text}))
        if not str(text or "").strip():
            self.forget_cached([tag])

    def forget_cached(self, tags: Iterable[str]) -> None:
        """キャッシュから自動翻訳の訳を消す（訳を空にしたタグが、キャッシュから戻ってこないように）。"""
        removed = [key for key in map(normalize_tag, tags) if self.store.cache.pop(key, None) is not None]
        if removed:
            self.store.save()

    def save_machine_translations(self) -> int:
        """キャッシュにある自動翻訳の訳を、設定中の JSON辞書の machine_translations に写す。

        手で書いた訳があるタグと、すでに同じ訳が入っているタグは書かない。辞書がない・書けないときは
        何もしない（訳はキャッシュに残り、次の機会に写す）。写した件数を返す。
        """
        if not self.store.cache or not self.config_mgr or not self.config_mgr.tag_dictionary_available:
            return 0
        added = []

        def update(dictionary):
            added[:] = add_machine_translations(dictionary, self.store.cache)
            return bool(added)
        try:
            self._write_dictionary(update)
        except (OSError, ValueError) as error:
            logger.warning("自動翻訳の訳を JSON辞書に保存できませんでした: %s", error)
            return 0
        return len(added)

    def commit(self, batch: TranslationBatch) -> int:
        """fetch_* で訳せた分と、Google翻訳で送った文字数を、キャッシュ・使用量・JSON辞書に保存する。件数を返す。

        別スレッドで通信したときは、終わってから画面のスレッドで呼ぶ（キャッシュと辞書のファイルを、
        別スレッドと画面が同時に触らないようにするため）。
        """
        for key, text in batch.results.items():
            self.store.cache[key] = text
        if batch.chars_sent:
            self.store.add_usage(batch.chars_sent)
        self.store.save()
        self.save_machine_translations()
        return len(batch.results)

    # Google翻訳
    def google_usage_status(self) -> UsageStatus:
        settings = self.settings
        return UsageStatus(self.store.month_usage(), settings.free_chars, settings.alert_percent)

    @staticmethod
    def count_chars(keys: Iterable[str]) -> int:
        return sum(len(key) for key in keys)

    def fetch_with_google(self, keys: List[str], api_key: str, batch: TranslationBatch,
                          cancelled: Optional[Callable[[], bool]] = None,
                          progress: Optional[Callable[[int, int], None]] = None) -> None:
        """keys（正規化したタグ）を Google翻訳で訳して batch に集める。何も保存しない（別スレッドで動かせる）。

        MAX_TEXTS_PER_REQUEST 件ずつ送り、1回送るごとに cancelled() を確かめる（中止できる）。
        送った文字数は、成功した分だけ batch.chars_sent に足す。失敗は TranslationError（batch を持つ）。
        """
        try:
            for start in range(0, len(keys), MAX_TEXTS_PER_REQUEST):
                if cancelled is not None and cancelled():
                    break
                chunk = keys[start:start + MAX_TEXTS_PER_REQUEST]
                results = self.translate_func(chunk, api_key)
                batch.chars_sent += self.count_chars(chunk)
                for key, text in zip(chunk, results):
                    if text.strip():
                        batch.results[key] = text.strip()
                if progress is not None:
                    progress(min(start + MAX_TEXTS_PER_REQUEST, len(keys)), len(keys))
        except TranslationError as error:
            raise TranslationError(str(error), len(batch.results), batch) from error
        except Exception as error:  # noqa: BLE001 - 想定外のエラーでも、訳せた分を残して画面に出す
            logger.exception("Google翻訳で想定外のエラーが起きました")
            raise TranslationError(str(error), len(batch.results), batch) from error

    def translate_with_google(self, keys: List[str], api_key: str,
                              cancelled: Optional[Callable[[], bool]] = None,
                              progress: Optional[Callable[[int, int], None]] = None) -> int:
        """keys を Google翻訳で訳して、その場で保存する（fetch_with_google + commit）。訳した件数を返す。"""
        batch = TranslationBatch()
        try:
            self.fetch_with_google(keys, api_key, batch, cancelled, progress)
        finally:
            self.commit(batch)
        return len(batch.results)

    # AI
    @staticmethod
    def ai_request_count(keys: List[str]) -> int:
        return (len(keys) + AI_BATCH_SIZE - 1) // AI_BATCH_SIZE

    def fetch_with_ai(self, keys: List[str], provider, batch: TranslationBatch, tracker=None,
                      cancelled: Optional[Callable[[], bool]] = None,
                      progress: Optional[Callable[[int, int], None]] = None) -> None:
        """keys を AI（AIタグ補完の設定）で訳して batch に集める。何も保存しない（別スレッドで動かせる）。

        AI_BATCH_SIZE 件ずつ送り、送る前に tracker.check()（1分・1日の上限）、送った後に tracker.record()
        で AIタグ補完と同じ記録に数える（tracker は排他制御してあるので、別スレッドから呼んでよい）。
        上限やエラーで止まったときは TranslationError（done と batch を持つ）。
        """
        from .ai_assist.llm.base import EmptyResponseError, LLMError, ServerBusyError
        from .ai_assist.llm.usage import QuotaError

        for start in range(0, len(keys), AI_BATCH_SIZE):
            if cancelled is not None and cancelled():
                break
            chunk = keys[start:start + AI_BATCH_SIZE]
            try:
                if tracker is not None:
                    tracker.check()
                result = provider.generate(AI_SYSTEM_PROMPT, json.dumps(chunk, ensure_ascii=False),
                                           schema=AI_TRANSLATION_SCHEMA)
            except (EmptyResponseError, ServerBusyError) as error:
                if tracker is not None:
                    tracker.record(error.usage, error.requests)
                raise TranslationError(str(error), len(batch.results), batch) from error
            except (LLMError, QuotaError) as error:
                raise TranslationError(str(error), len(batch.results), batch) from error
            except Exception as error:  # noqa: BLE001 - 想定外のエラーでも、訳せた分を残して画面に出す
                logger.exception("AI の翻訳で想定外のエラーが起きました")
                raise TranslationError(str(error), len(batch.results), batch) from error
            if tracker is not None:
                tracker.record(result.usage, result.requests)
            batch.results.update(parse_ai_translations(result.text, chunk))
            if progress is not None:
                progress(min(start + AI_BATCH_SIZE, len(keys)), len(keys))

    def translate_with_ai(self, keys: List[str], provider, tracker=None,
                          cancelled: Optional[Callable[[], bool]] = None,
                          progress: Optional[Callable[[int, int], None]] = None) -> int:
        """keys を AI で訳して、その場で保存する（fetch_with_ai + commit）。訳した件数を返す。"""
        batch = TranslationBatch()
        try:
            self.fetch_with_ai(keys, provider, batch, tracker, cancelled, progress)
        finally:
            self.commit(batch)
        return len(batch.results)


@dataclass
class DictionaryTranslations:
    """JSON辞書の訳（キーは正規化したタグ）。manual は手で書いた訳、machine は自動翻訳の訳。"""
    manual: Dict[str, str] = field(default_factory=dict)
    machine: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dictionary(cls, dictionary: Optional[dict]) -> "DictionaryTranslations":
        dictionary = dictionary or {}
        return cls(_read_table(dictionary, TRANSLATIONS_KEY), _read_table(dictionary, MACHINE_TRANSLATIONS_KEY))


def _read_table(dictionary: dict, name: str) -> Dict[str, str]:
    raw = dictionary.get(name)
    if not isinstance(raw, dict):
        return {}
    return {normalize_tag(k): str(v).strip() for k, v in raw.items() if normalize_tag(k) and str(v or "").strip()}


def _table(dictionary: dict, name: str) -> dict:
    table = dictionary.get(name)
    return dict(table) if isinstance(table, dict) else {}


def apply_translations(dictionary: dict, translations: Dict[str, str]) -> bool:
    """手で直した訳で辞書データの translations を更新する（空の訳は削除）。変わったら True。

    手で直したタグは、自動翻訳の訳（machine_translations）からは消す（確かめた訳になったため）。
    """
    table = _table(dictionary, TRANSLATIONS_KEY)
    machine = _table(dictionary, MACHINE_TRANSLATIONS_KEY)
    changed = machine_changed = False
    for tag, text in translations.items():
        key = normalize_tag(tag)
        text = str(text or "").strip()
        if not key:
            continue
        if text and table.get(key) != text:
            table[key] = text
            changed = True
        elif not text and key in table:
            del table[key]
            changed = True
        if machine.pop(key, None) is not None:
            machine_changed = True
    if changed or TRANSLATIONS_KEY in dictionary:
        dictionary[TRANSLATIONS_KEY] = dict(sorted(table.items()))
    if machine_changed:
        dictionary[MACHINE_TRANSLATIONS_KEY] = dict(sorted(machine.items()))
    return changed or machine_changed


def add_machine_translations(dictionary: dict, translations: Dict[str, str]) -> List[str]:
    """自動翻訳の訳を辞書データの machine_translations に入れる。入れたタグ（正規化したキー）を返す。

    手で書いた訳があるタグは入れない（手の訳を優先する）。空の訳も入れない。
    """
    manual = _read_table(dictionary, TRANSLATIONS_KEY)
    machine = _table(dictionary, MACHINE_TRANSLATIONS_KEY)
    added = []
    for tag, text in translations.items():
        key = normalize_tag(tag)
        text = str(text or "").strip()
        if key and text and key not in manual and machine.get(key) != text:
            machine[key] = text
            added.append(key)
    if added:
        dictionary[MACHINE_TRANSLATIONS_KEY] = dict(sorted(machine.items()))
    return added


__all__ = [
    "AI_BATCH_SIZE", "AI_SYSTEM_PROMPT", "AI_TRANSLATION_SCHEMA", "API_URL", "DEFAULT_ALERT_PERCENT", "DictionaryTranslations",
    "MACHINE_TRANSLATIONS_KEY", "add_machine_translations",
    "DEFAULT_FREE_CHARS", "SERVICES", "SERVICE_AI", "SERVICE_GOOGLE", "SOURCE_CSV", "SOURCE_DICTIONARY",
    "SOURCE_MACHINE", "STORE_FILE_NAME", "TRANSLATIONS_KEY", "TagTranslator", "TranslationBatch", "TranslationError",
    "TranslationSettings", "TranslationStore", "UsageStatus", "ai_usage_status", "apply_translations",
    "get_google_api_key", "google_translate", "parse_ai_translations", "set_google_api_key",
]
