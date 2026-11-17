"""AI Danbooruタグ補完（旧 ai-assist を統合）.

自然文から不足している Danbooru タグを LLM に提案させる。AI は追記のみを行い、既存タグは変更しない。
トークンとリクエスト数を抑えるため、会話の全文は送らず状態だけを短い形式で送る。
"""
from .assistant import Assistant, AssistRequest, prepare_image
from .categories import CategoryMap
from .models import Answer, AssistResult, ChatEntry, ImageSession, Question, TagCandidate
from .service import AIAssistService
from .session_store import SessionStore
from .settings import AISettings, get_api_key, migrate_legacy_settings, prepare_keyring, set_api_key
from .tag_format import (
    CaptionStyle, added_booru_tags, booru_tags, common_keys, detect_style, to_booru, to_caption,
)

__all__ = [
    "AIAssistService",
    "AISettings",
    "Answer",
    "AssistRequest",
    "AssistResult",
    "Assistant",
    "CaptionStyle",
    "CategoryMap",
    "ChatEntry",
    "ImageSession",
    "Question",
    "SessionStore",
    "TagCandidate",
    "added_booru_tags",
    "booru_tags",
    "common_keys",
    "detect_style",
    "get_api_key",
    "migrate_legacy_settings",
    "prepare_image",
    "prepare_keyring",
    "set_api_key",
    "to_booru",
    "to_caption",
]
