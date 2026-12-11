"""タグセット作成の「喜怒哀楽で並べ替え」: AI を使うかを選び、分類する（v0.15）。"""

import logging
from typing import List, Optional, Sequence, Tuple

from PySide6.QtWidgets import QWidget

from core.emotion_sort import Classification, ai_request_count, classify_by_words, classify_with_ai
from core.i18n import tr
from core.tag_set import TagSetEntry
from ui.dialogs import SORT_CHOICE_AI, SORT_CHOICE_CANCEL, ask_emotion_sort
from ui.widgets.translation_ui import get_ai_service, run_with_progress

logger = logging.getLogger(__name__)


def _ai_provider():
    """(AI の接続先, サービス)。AI が使える設定でなければ (None, None)。"""
    from core.ai_assist.llm import LLMError, create_provider

    service = get_ai_service()
    if service is None:
        return None, None
    try:
        return create_provider(service.settings), service
    except LLMError:
        return None, None


def classify_expressions(parent: QWidget, entries: Sequence[TagSetEntry]
                         ) -> Optional[Tuple[List[Classification], str]]:
    """(各行の分類, 画面に出す結果の文)。やめたら None。

    AI の設定があれば、送る前に聞く。設定がないとき、AI を使わないとき、AI が失敗したときは、言葉で分類する。
    """
    by_words = [classify_by_words(entry) for entry in entries]
    provider, service = _ai_provider()
    if provider is None:
        return by_words, tr("AI の設定がないため、タグと名前から分類して並べ替えました。")
    used = int(service.tracker.today().get("requests", 0))
    choice = ask_emotion_sort(parent, len(entries), service.settings.model_name,
                              ai_request_count(len(entries)), used, service.settings.rpd_limit)
    if choice == SORT_CHOICE_CANCEL:
        return None
    if choice != SORT_CHOICE_AI:
        return by_words, tr("タグと名前から分類して並べ替えました。")

    def work(cancelled, progress):
        return classify_with_ai(entries, provider, service.tracker, cancelled, progress)

    try:
        classes = run_with_progress(parent, tr("AI で表情を分類しています…"), len(entries), work,
                                    title=tr("喜怒哀楽で並べ替え"))
    except Exception as error:  # noqa: BLE001 - 通信・上限などで失敗しても、言葉の分類で並べ替える
        logger.warning("AI で表情を分類できませんでした: %s", error)
        return by_words, tr("AI で分類できなかったため、タグと名前から分類して並べ替えました: {error}", error=str(error))
    if classes is None:
        return None
    return classes, tr("AI で分類して並べ替えました。")


__all__ = ["classify_expressions"]
