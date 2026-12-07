"""画面の文言の翻訳（Issue #15）。Qt に依存しないので core からも使える。

- コードでは今の日本語をそのまま「元の文」として ``tr("フォルダを開く...")`` と書く。
- 翻訳は ``locales/<言語>.json`` の ``messages``（元の文 → 訳）から引く。
- 訳がない文は元の日本語のまま返す（訳し漏れで画面が壊れないように）。
- 変数は ``tr("その他: {count} 件", count=n)`` のように名前付きで渡す（訳で語順を変えられる）。
- 言語は起動時に一度だけ ``set_language`` で決める（切り替えは次回の起動から反映）。
- モジュールの定数のように言語を決める前に評価される文は ``N_("...")`` で印を付け、表示時に ``tr(変数)`` で訳す。

``locales/ja.json`` は元の文の一覧で、``tools/update_locales.py`` がコードから作り直す。
新しい言語は、ja.json を写して ``messages`` の値を訳せば追加できる。
"""

import json
import logging
from pathlib import Path
from typing import Dict, List

from core.app_paths import resource_dir

logger = logging.getLogger(__name__)

LOCALES_DIR = resource_dir() / "locales"
SOURCE_LANGUAGE = "ja"
AUTO = "auto"
# OS の言語に対応する翻訳がないときに使う言語
FALLBACK_LANGUAGE = "en"

_language = SOURCE_LANGUAGE
_messages: Dict[str, str] = {}


def tr(text: str, **values) -> str:
    """text の訳を返す。values があれば ``str.format`` で埋め込む。"""
    translated = _messages.get(text) or text
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):
        # 訳の書き間違い（変数名の違いなど）で画面が止まらないよう、元の文で埋め込む
        logger.warning("翻訳の埋め込みに失敗しました (%s): %r", _language, translated)
        return text.format(**values)


def N_(text: str) -> str:
    """翻訳対象の印だけを付けて、そのまま返す。

    モジュールの定数など、言語を決める前に評価される文に使い、表示するときに ``tr(変数)`` で訳す。
    ``tools/update_locales.py`` は ``tr("...")`` と ``N_("...")`` の両方を集める。
    """
    return text


def locale_file(language: str) -> Path:
    return LOCALES_DIR / f"{language}.json"


def read_locale(language: str) -> Dict:
    """``locales/<language>.json`` を読む。形式が違えば ValueError。"""
    data = json.loads(locale_file(language).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("messages"), dict):
        raise ValueError(f"{language}.json に messages がありません")
    return data


def available_languages() -> List[str]:
    """翻訳ファイルがある言語。元の言語（ja）を先頭にする。"""
    found = sorted(path.stem for path in LOCALES_DIR.glob("*.json"))
    return sorted(set(found) | {SOURCE_LANGUAGE}, key=lambda lang: (lang != SOURCE_LANGUAGE, lang))


def language_name(language: str) -> str:
    """言語の表示名（その言語自身での呼び方。翻訳しない）。"""
    try:
        name = read_locale(language).get("name")
    except (OSError, ValueError):
        name = None
    return str(name) if name else language


def normalize_language(name: str) -> str:
    """``ja_JP`` / ``Japanese_Japan`` / ``en-US`` などを ``ja`` / ``en`` にする。"""
    value = (name or "").strip().lower().replace("-", "_")
    if value.startswith("japanese"):
        return "ja"
    if value.startswith("english"):
        return "en"
    return value.split("_", 1)[0].split(".", 1)[0]


def resolve_language(setting: str, system_locale: str = "") -> str:
    """設定値（auto / ja / en …）から、実際に使う言語を決める。"""
    languages = available_languages()
    if setting and setting != AUTO:
        chosen = normalize_language(setting)
        if chosen in languages:
            return chosen
    system = normalize_language(system_locale)
    if system in languages:
        return system
    return FALLBACK_LANGUAGE if FALLBACK_LANGUAGE in languages else SOURCE_LANGUAGE


def set_language(language: str) -> str:
    """使う言語を決めて翻訳を読み込む。読めなければ元の言語（日本語）のまま。実際の言語を返す。"""
    global _language, _messages
    if language == SOURCE_LANGUAGE:
        _language, _messages = SOURCE_LANGUAGE, {}
        return _language
    try:
        messages = read_locale(language)["messages"]
    except (OSError, ValueError) as error:
        logger.warning("翻訳ファイルを読み込めませんでした (%s): %s", language, error)
        _language, _messages = SOURCE_LANGUAGE, {}
        return _language
    _language = language
    _messages = {str(k): str(v) for k, v in messages.items() if isinstance(v, str) and v}
    return _language


def current_language() -> str:
    return _language


__all__ = [
    "AUTO", "N_", "SOURCE_LANGUAGE", "available_languages", "current_language", "language_name",
    "normalize_language", "read_locale", "resolve_language", "set_language", "tr",
]
