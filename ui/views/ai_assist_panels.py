"""AIタグ補完の画面部品（Issue #4 で ai_assist_view から分離）.

画面の組み立てと描画だけを受け持ち、AI への問い合わせ・タグの追加と削除・会話の状態は
AITagAssistView（ui/views/ai_assist_view.py）が扱う。

- ImageListPanel: 左の画像一覧
- ChatPanel: 中央のプレビュー・会話・質問・対象カテゴリ・入力欄・状態表示
- TagsPanel: 右の候補・元のタグ・追加したタグ
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QSizePolicy, QSplitter, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from core.ai_assist import AssistResult, ImageSession, Question
from ui.style import LABEL_HINT, mark_tag_list, set_label_role
from ui.widgets.candidate_panel import CandidatePanel
from core.i18n import tr

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_TAG = Qt.ItemDataRole.UserRole + 1


class PreviewLabel(QLabel):
    """アスペクト比を保って縮小表示する画像ラベル."""

    def __init__(self) -> None:
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(200, 160)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._pixmap: Optional[QPixmap] = None

    def set_image(self, path: Optional[Path]) -> None:
        self._pixmap = QPixmap(str(path)) if path else None
        if self._pixmap is not None and self._pixmap.isNull():
            self._pixmap = None
            self.setText(tr("（画像を表示できません）"))
        elif self._pixmap is None:
            self.setText("")
        self._rescale()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap is None:
            self.setPixmap(QPixmap())
            return
        self.setPixmap(self._pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))


class ImageListPanel(QWidget):
    """左: 画像一覧（複数選択でまとめて追加）."""

    def __init__(self) -> None:
        super().__init__()
        self.image_list = QListWidget()
        self.image_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.image_list.setIconSize(QSize(56, 56))
        left_layout = QVBoxLayout(self)
        left_layout.setContentsMargins(0, 0, 0, 0)
        hint = QLabel(tr("画像（Ctrl/Shift+クリックで複数選択してまとめて追加）"))
        hint.setWordWrap(True)
        set_label_role(hint, LABEL_HINT)
        left_layout.addWidget(hint)
        left_layout.addWidget(self.image_list, 1)


class ChatPanel(QSplitter):
    """中央: 上にプレビュー、下に会話・質問・対象カテゴリ・入力欄・状態表示."""

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Vertical)
        self.target_label = QLabel()
        self.target_label.setWordWrap(True)
        bold = QFont()
        bold.setBold(True)
        self.target_label.setFont(bold)
        self.preview = PreviewLabel()
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.questions_box = QWidget()
        self.questions_layout = QVBoxLayout(self.questions_box)
        self.questions_layout.setContentsMargins(0, 0, 0, 0)
        self.focus_group = QGroupBox()
        self.focus_layout = QGridLayout(self.focus_group)
        self.focus_layout.setContentsMargins(6, 2, 6, 2)

        self.input = QLineEdit()
        self.input.setPlaceholderText(tr("追加したい要素を入力（例: キッチンで料理している）→ Enter"))
        self.image_toggle = QToolButton()
        self.image_toggle.setText(tr("📷 画像を添付"))
        self.image_toggle.setCheckable(True)
        self.image_toggle.setToolTip(tr("この送信1回だけ、表示中の画像を縮小して送ります（トークン増）。"
                                     "送信後は自動でオフに戻ります。"))
        self.send_btn = QPushButton(tr("送信"))
        self.send_btn.setObjectName("primaryBtn")
        input_row = QHBoxLayout()
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.image_toggle)
        input_row.addWidget(self.send_btn)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        set_label_role(self.status_label, LABEL_HINT)

        chat = QWidget()
        chat_layout = QVBoxLayout(chat)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.addWidget(self.log, 1)
        chat_layout.addWidget(self.questions_box)
        chat_layout.addWidget(self.focus_group)
        chat_layout.addLayout(input_row)
        chat_layout.addWidget(self.status_label)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(self.target_label)
        top_layout.addWidget(self.preview, 1)
        self.addWidget(top)
        self.addWidget(chat)
        self.setSizes([300, 420])

    def render_log(self, session: Optional[ImageSession]) -> None:
        parts: list[str] = []
        for entry in (session.log if session else []):
            text = html.escape(entry.text).replace("\n", "<br>")
            if entry.role == "user":
                parts.append(f"<p><b style='color:#60a5fa'>You:</b> {text}</p>")
            elif entry.role == "ai":
                parts.append(f"<p><b style='color:#34d399'>AI:</b> {text}</p>")
            else:
                parts.append(f"<p style='color:#a1a1aa'>{text}</p>")
        self.log.setHtml("".join(parts))
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def render_questions(self, questions: list[Question], on_answer: Callable[[Question, str], None]) -> None:
        while self.questions_layout.count():
            widget = self.questions_layout.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        for question in questions:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            label = QLabel(f"Q. {question.question}")
            label.setStyleSheet("QLabel { font-weight: bold; color: #c4b5fd; }")
            tip = (tr("はい → {yes_tags}\nいいえ → {no_tags}", yes_tags=', '.join(question.yes_tags) or tr('（なし）'), no_tags=', '.join(question.no_tags) or tr('（なし）')))
            label.setToolTip(tip)
            layout.addWidget(label, 1)
            for text, answer in ((tr("はい"), "yes"), (tr("いいえ"), "no"), (tr("スキップ"), "skip")):
                button = QPushButton(text)
                button.setToolTip(tip + tr("\n（APIは呼びません）"))
                button.clicked.connect(lambda _=False, q=question, a=answer: on_answer(q, a))
                layout.addWidget(button)
            self.questions_layout.addWidget(row)


class TagsPanel(QSplitter):
    """右: 上に候補、下に元のタグ・追加したタグ・保存ボタン."""

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Vertical)
        self.candidates = CandidatePanel()
        self.add_btn = QPushButton(tr("チェックしたタグを追加 (Ctrl+Enter)"))
        self.add_btn.setObjectName("successBtn")
        candidate_box = QWidget()
        candidate_layout = QVBoxLayout(candidate_box)
        candidate_layout.setContentsMargins(0, 0, 0, 0)
        candidate_layout.addWidget(QLabel(tr("候補（ダブルクリック / Alt+数字でチェック切り替え）")))
        candidate_layout.addWidget(self.candidates, 1)
        candidate_layout.addWidget(self.add_btn)

        self.existing_label = QLabel()
        self.existing_label.setWordWrap(True)
        self.existing_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_label_role(self.existing_label, LABEL_HINT)
        self.added_list = QListWidget()
        mark_tag_list(self.added_list)
        self.added_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.remove_btn = QPushButton(tr("選択したタグを外す (Delete)"))
        self.save_btn = QPushButton(tr("💾 txtに保存（バックアップ後）"))
        tags_box = QWidget()
        tags_layout = QVBoxLayout(tags_box)
        tags_layout.setContentsMargins(0, 0, 0, 0)
        tags_layout.addWidget(QLabel(tr("元のタグ（AIは変更しません）")))
        tags_layout.addWidget(self.existing_label)
        tags_layout.addWidget(QLabel(tr("追加したタグ（未保存）")))
        tags_layout.addWidget(self.added_list, 1)
        tags_layout.addWidget(self.remove_btn)
        tags_layout.addWidget(self.save_btn)
        self.addWidget(candidate_box)
        self.addWidget(tags_box)
        self.setSizes([420, 320])


def status_text(settings, today: dict, dictionary_loading: bool, dictionary_error: str, dictionary) -> str:
    """画面下部の状態表示（モデル・今日の使用量・タグ辞書の状態）."""
    if dictionary_loading:
        dictionary_state = tr("タグ辞書を読み込み中…")
    elif dictionary_error:
        dictionary_state = tr("⚠ タグ辞書: {error}", error=dictionary_error.splitlines()[0])
    elif dictionary is not None:
        dictionary_state = tr("タグ辞書 {dictionary_count:,}件", dictionary_count=len(dictionary))
    else:
        dictionary_state = tr("タグ辞書は未読み込み")
    limit = f"/{settings.rpd_limit}" if settings.rpd_limit else ""
    return (
        tr("{model_name}（{provider}）| 今日 {requests}{limit}回・入力 {input_tokens:,}・出力 {output_tokens:,} tok | {dictionary_state}", model_name=settings.model_name, provider='Gemini' if settings.provider == 'gemini' else tr('OpenAI互換'), requests=today['requests'], limit=limit, input_tokens=today['input_tokens'], output_tokens=today['output_tokens'], dictionary_state=dictionary_state)
    )


def summarize(result: AssistResult) -> str:
    """AI の応答を、会話欄に出す1〜2行の要約にする."""
    parts = [tr("候補 {candidates_count}件（確定 {suggested_tags_count} / 推測 {possible_tags_count}）", candidates_count=len(result.candidates), suggested_tags_count=len(result.suggested_tags), possible_tags_count=len(result.possible_tags))]
    if result.questions:
        parts.append(tr("質問 {questions_count}件", questions_count=len(result.questions)))
    if result.fallback_used:
        parts.append(tr("AIの候補が無効だったため辞書検索で補完"))
    if result.dropped:
        parts.append(tr("検証で除外 {dropped_count}件", dropped_count=len(result.dropped)))
    if result.from_cache:
        parts.append(tr("前回の応答を再利用（API未使用）"))
    elif result.usage:
        parts.append(f"{result.usage.input_tokens}+{result.usage.output_tokens} tok")
    text = tr(" ・").join(parts)
    if result.dropped:
        text += tr("\n除外: ") + ", ".join(result.dropped[:10])
    return text


__all__ = ["ChatPanel", "ImageListPanel", "PreviewLabel", "ROLE_PATH", "ROLE_TAG", "TagsPanel", "status_text",
           "summarize"]
