"""タグクレンジング「🤖 AIタグ補完」サブタブ.

自然文から不足している Danbooru タグを AI に提案させ、チェックしたタグを画像のタグに追加する。
- AI の操作は追加のみ（既存タグは変更しない）。追加したタグは未保存の変更になり、
  タグソート・保存（Ctrl+S）でバックアップ後に txt へ保存、Ctrl+Z で元に戻せる。
- 画像はユーザーが送信ごとに指示したときだけ縮小して送る。
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSizePolicy, QSplitter, QTextBrowser, QToolButton,
    QVBoxLayout, QWidget,
)

from core.ai_assist import (
    AIAssistService, Answer, AssistRequest, AssistResult, ChatEntry, ImageSession, Question,
    SessionStore, detect_style, prepare_image, to_booru, to_caption,
)
from core.dataset import DatasetModel, ImageItem
from ui.style import LABEL_HINT, set_label_role
from ui.thumbnails import ThumbnailIconCache
from ui.widgets.candidate_panel import CandidatePanel
from ui.workers import FunctionWorker, start_worker

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_TAG = Qt.ItemDataRole.UserRole + 1


def _request_assistant(report_progress, assistant, request):
    """ワーカースレッドで LLM に問い合わせる."""
    return assistant.request(request)


class _PreviewLabel(QLabel):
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
            self.setText("（画像を表示できません）")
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


class AITagAssistView(QWidget):
    data_changed = Signal()
    save_requested = Signal()

    def __init__(self, dataset: DatasetModel, undo_stack, service: AIAssistService, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.undo_stack = undo_stack
        self.service = service
        self.store: Optional[SessionStore] = None
        self._folder: Optional[Path] = None
        self._paths: list[str] = []
        self._items_by_path: dict[str, ImageItem] = {}
        self._style = detect_style([])
        self._thumbnails = ThumbnailIconCache(box=56, limit=None, fit_to_box=True)
        self.batch_session = ImageSession()
        self.batch_key = ""
        self.results: dict[str, AssistResult] = {}  # 表示中の候補（メモリのみ）
        self.busy = False
        self._dictionary_loading = False
        self._dictionary_error = ""
        self._request_context = None
        self._request_worker = self._request_thread = None
        self._dictionary_worker = self._dictionary_thread = None
        self.focus_buttons: list[QToolButton] = []
        self._dirty = True
        self._build_ui()
        self._build_shortcuts()
        self.rebuild_focus_bar()
        self.refresh()

    # ================================================================ UI 構築
    def _build_ui(self) -> None:
        # 左: 画像一覧
        self.image_list = QListWidget()
        self.image_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.image_list.setIconSize(QSize(56, 56))
        self.image_list.itemSelectionChanged.connect(self._on_selection)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("画像（Ctrl/Shift+クリックで複数選択してまとめて追加）")
        hint.setWordWrap(True)
        set_label_role(hint, LABEL_HINT)
        left_layout.addWidget(hint)
        left_layout.addWidget(self.image_list, 1)

        # 中央: プレビュー・会話・入力
        self.target_label = QLabel()
        self.target_label.setWordWrap(True)
        bold = QFont()
        bold.setBold(True)
        self.target_label.setFont(bold)
        self.preview = _PreviewLabel()
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.questions_box = QWidget()
        self.questions_layout = QVBoxLayout(self.questions_box)
        self.questions_layout.setContentsMargins(0, 0, 0, 0)
        self.focus_group = QGroupBox()
        self.focus_layout = QGridLayout(self.focus_group)
        self.focus_layout.setContentsMargins(6, 2, 6, 2)

        self.input = QLineEdit()
        self.input.setPlaceholderText("追加したい要素を入力（例: キッチンで料理している）→ Enter")
        self.input.returnPressed.connect(self.send)
        self.image_toggle = QToolButton()
        self.image_toggle.setText("📷 画像を添付")
        self.image_toggle.setCheckable(True)
        self.image_toggle.setToolTip("この送信1回だけ、表示中の画像を縮小して送ります（トークン増）。"
                                     "送信後は自動でオフに戻ります。")
        self.send_btn = QPushButton("送信")
        self.send_btn.setObjectName("primaryBtn")
        self.send_btn.clicked.connect(self.send)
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
        center = QSplitter(Qt.Orientation.Vertical)
        center.addWidget(top)
        center.addWidget(chat)
        center.setSizes([300, 420])

        # 右: 候補・既存タグ・追加したタグ
        self.candidates = CandidatePanel()
        self.add_btn = QPushButton("チェックしたタグを追加 (Ctrl+Enter)")
        self.add_btn.setObjectName("successBtn")
        self.add_btn.clicked.connect(self.add_checked)
        candidate_box = QWidget()
        candidate_layout = QVBoxLayout(candidate_box)
        candidate_layout.setContentsMargins(0, 0, 0, 0)
        candidate_layout.addWidget(QLabel("候補（ダブルクリック / Alt+数字でチェック切り替え）"))
        candidate_layout.addWidget(self.candidates, 1)
        candidate_layout.addWidget(self.add_btn)

        self.existing_label = QLabel()
        self.existing_label.setWordWrap(True)
        self.existing_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_label_role(self.existing_label, LABEL_HINT)
        self.added_list = QListWidget()
        self.added_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        remove_btn = QPushButton("選択したタグを外す (Delete)")
        remove_btn.clicked.connect(self.remove_added)
        self.save_btn = QPushButton("💾 txtに保存（バックアップ後）")
        self.save_btn.clicked.connect(self.save_requested.emit)
        tags_box = QWidget()
        tags_layout = QVBoxLayout(tags_box)
        tags_layout.setContentsMargins(0, 0, 0, 0)
        tags_layout.addWidget(QLabel("元のタグ（AIは変更しません）"))
        tags_layout.addWidget(self.existing_label)
        tags_layout.addWidget(QLabel("追加したタグ（未保存）"))
        tags_layout.addWidget(self.added_list, 1)
        tags_layout.addWidget(remove_btn)
        tags_layout.addWidget(self.save_btn)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(candidate_box)
        right.addWidget(tags_box)
        right.setSizes([420, 320])

        main = QSplitter()
        main.addWidget(left)
        main.addWidget(center)
        main.addWidget(right)
        main.setSizes([230, 560, 430])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(main)

    def _build_shortcuts(self) -> None:
        def shortcut(key, slot, widget=None) -> None:
            sc = QShortcut(QKeySequence(key), widget or self, activated=slot)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

        shortcut("Ctrl+Return", self.add_checked)
        shortcut("Ctrl+Enter", self.add_checked)
        shortcut("Ctrl+I", self.image_toggle.toggle)
        shortcut("Ctrl+L", self.input.setFocus)
        shortcut("Alt+Right", lambda: self.navigate(1))
        shortcut("Alt+Left", lambda: self.navigate(-1))
        for i in range(1, 10):
            shortcut(f"Alt+{i}", lambda i=i: self.candidates.toggle_index(i - 1))
        shortcut(QKeySequence(Qt.Key.Key_Delete), self.remove_added, self.added_list)

    def rebuild_focus_bar(self) -> None:
        """対象カテゴリのボタンを、現在のカテゴリ設定から作り直す."""
        for button in self.focus_buttons:
            button.deleteLater()
        self.focus_buttons = []
        categories = self.service.categories()
        for i, category in enumerate(categories.all_categories()):
            button = QToolButton()
            button.setText(categories.label(category))
            button.setProperty("category", category)
            button.setCheckable(True)
            button.toggled.connect(self._on_focus_toggled)
            self.focus_layout.addWidget(button, i // 6, i % 6)
            self.focus_buttons.append(button)
        self._sync_focus_buttons()

    # ================================================================ データセット・辞書
    def activate(self) -> None:
        """サブタブが表示されたとき: 辞書を（未読み込みなら）裏で読み込み、表示を更新する."""
        self.ensure_dictionary()
        self.refresh(force=True)

    def ensure_dictionary(self) -> None:
        if self.service.dictionary_is_current() or self._dictionary_loading:
            return
        self._dictionary_loading = True
        self._dictionary_error = ""
        self._dictionary_worker = FunctionWorker(self.service.load_dictionary)
        self._dictionary_thread = start_worker(
            self, self._dictionary_worker,
            on_finished=self._on_dictionary_loaded,
            on_thread_finished=self._clear_dictionary_worker,
        )
        self._update_status()

    def _on_dictionary_loaded(self, count, error: str) -> None:
        self._dictionary_loading = False
        self._dictionary_error = error
        self._update_status()

    def _clear_dictionary_worker(self) -> None:
        self._dictionary_worker = self._dictionary_thread = None

    def settings_changed(self) -> None:
        """設定・タグ辞書の変更後: カテゴリを作り直し、必要なら辞書を読み直す."""
        self.service.refresh_categories()
        self.rebuild_focus_bar()
        if self.isVisible():
            self.ensure_dictionary()
        self._update_status()

    def refresh(self, force: bool = False) -> None:
        """データセットの変更（読み込み・タグ編集・Undo など）を表示に反映する.

        非表示のあいだは印だけ付けて、表示されたとき（activate）にまとめて更新する
        （全画像のサムネイル読み込みを、使わないときに行わないため）。
        """
        if not force and not self.isVisible():
            self._dirty = True
            return
        self._dirty = False
        folder = self.dataset.folder_path
        if folder != self._folder:
            if self.store:
                self.store.save()
            self._folder = folder
            self.store = SessionStore(folder) if folder else None
            if self.store:
                self.store.load()
            self.results.clear()
            self.batch_session, self.batch_key = ImageSession(), ""
        self._style = detect_style(tag for item in self.dataset.items for tag in item.current_tags)
        paths = [str(item.image_path) for item in self.dataset.items]
        self._items_by_path = {str(item.image_path): item for item in self.dataset.items}
        if paths != self._paths:
            self._rebuild_image_list(paths)
        else:
            self._update_list_marks()
        self._refresh_panels()

    def _rebuild_image_list(self, paths: list[str]) -> None:
        selected = {item.data(ROLE_PATH) for item in self.image_list.selectedItems()}
        self.image_list.blockSignals(True)
        self.image_list.clear()
        for path in paths:
            entry = QListWidgetItem(self._thumbnails.icon(path), Path(path).name)
            entry.setData(ROLE_PATH, path)
            self.image_list.addItem(entry)
            if path in selected:
                entry.setSelected(True)
        self.image_list.blockSignals(False)
        self._paths = paths
        self._update_list_marks()
        if paths and not self.image_list.selectedItems():
            self.image_list.setCurrentRow(0)

    def _update_list_marks(self) -> None:
        for row in range(self.image_list.count()):
            entry = self.image_list.item(row)
            item = self._items_by_path.get(entry.data(ROLE_PATH))
            if item is None:
                continue
            added = len(self._added_tags(item))
            entry.setText(f"● {item.filename}（+{added}）" if added else item.filename)
            font = entry.font()
            font.setBold(bool(added))
            entry.setFont(font)

    # ================================================================ 対象（1枚 / 複数）
    def targets(self) -> list[ImageItem]:
        selected = {entry.data(ROLE_PATH) for entry in self.image_list.selectedItems()}
        ordered = [p for p in self._paths if p in selected]
        return [self._items_by_path[p] for p in ordered if p in self._items_by_path]

    def is_batch(self) -> bool:
        return len(self.targets()) > 1

    def target_key(self) -> str:
        targets = self.targets()
        if len(targets) == 1:
            return targets[0].filename
        return "batch:" + "|".join(sorted(item.filename for item in targets))

    def session(self) -> Optional[ImageSession]:
        targets = self.targets()
        if not targets or self.store is None:
            return None
        return self.batch_session if len(targets) > 1 else self.store.session(targets[0].filename)

    @staticmethod
    def _keys(tags) -> list[str]:
        out: list[str] = []
        for tag in tags:
            key = to_booru(tag)
            if key and key not in out:
                out.append(key)
        return out

    def _added_tags(self, item: ImageItem) -> list[str]:
        """未保存で追加されたタグ（元のタグにないもの）を Danbooru 形式で返す."""
        original = set(self._keys(item.original_tags))
        return [key for key in self._keys(item.current_tags) if key not in original]

    def common_current(self) -> list[str]:
        targets = self.targets()
        if not targets:
            return []
        others = [set(self._keys(item.current_tags)) for item in targets[1:]]
        return [key for key in self._keys(targets[0].current_tags) if all(key in o for o in others)]

    def common_original(self) -> list[str]:
        targets = self.targets()
        if not targets:
            return []
        others = [set(self._keys(item.original_tags)) for item in targets[1:]]
        return [key for key in self._keys(targets[0].original_tags) if all(key in o for o in others)]

    def common_added(self) -> list[str]:
        targets = self.targets()
        if not targets:
            return []
        others = [set(self._added_tags(item)) for item in targets[1:]]
        return [key for key in self._added_tags(targets[0]) if all(key in o for o in others)]

    def _on_selection(self) -> None:
        if self.is_batch():
            key = self.target_key()
            if key != self.batch_key:
                self.batch_key = key
                self.batch_session = ImageSession()
        self._sync_focus_buttons()
        self._refresh_panels()

    def navigate(self, step: int) -> None:
        if not self._paths:
            return
        targets = self.targets()
        index = self._paths.index(str(targets[-1].image_path)) if targets else -1
        index = max(0, min(len(self._paths) - 1, index + step))
        self.image_list.clearSelection()
        self.image_list.setCurrentRow(index)

    # ================================================================ 表示更新
    def _refresh_panels(self) -> None:
        targets = self.targets()
        batch = len(targets) > 1
        if not targets:
            self.target_label.setText("画像を選択してください（データセットを読み込むと一覧に表示されます）")
            self.preview.set_image(None)
        elif batch:
            names = ", ".join(item.filename for item in targets[:6]) + (" …" if len(targets) > 6 else "")
            self.target_label.setText(f"【まとめて追加】{len(targets)}枚選択中: {names}")
            self.preview.set_image(targets[0].image_path)
        else:
            self.target_label.setText(targets[0].filename)
            self.preview.set_image(targets[0].image_path)
        self.add_btn.setText(f"チェックしたタグを選択中の{len(targets)}枚に追加 (Ctrl+Enter)" if batch
                             else "チェックしたタグを追加 (Ctrl+Enter)")
        self.focus_group.setTitle("対象カテゴリ（複数選択時・保存されます）" if batch
                                  else "対象カテゴリ（1枚ずつ・保存されます）")
        can_image = len(targets) == 1 and self.service.settings.supports_image
        self.image_toggle.setEnabled(can_image)
        if not can_image:
            self.image_toggle.setChecked(False)
        self._render_log()
        self._render_result()
        self._render_tags()
        self._update_status()

    def _render_log(self) -> None:
        session = self.session()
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

    def _render_result(self) -> None:
        result = self.results.get(self.target_key()) if self.targets() else None
        if result:
            self.candidates.set_candidates(result.candidates)
        else:
            self.candidates.clear_candidates()
        self._render_questions(result.questions if result else [])

    def _render_questions(self, questions: list[Question]) -> None:
        while self.questions_layout.count():
            widget = self.questions_layout.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        for question in questions:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            label = QLabel(f"Q. {question.question}")
            label.setStyleSheet("font-weight: bold; color: #c4b5fd;")
            tip = (f"はい → {', '.join(question.yes_tags) or '（なし）'}\n"
                   f"いいえ → {', '.join(question.no_tags) or '（なし）'}")
            label.setToolTip(tip)
            layout.addWidget(label, 1)
            for text, answer in (("はい", "yes"), ("いいえ", "no"), ("スキップ", "skip")):
                button = QPushButton(text)
                button.setToolTip(tip + "\n（APIは呼びません）")
                button.clicked.connect(lambda _=False, q=question, a=answer: self.answer_question(q, a))
                layout.addWidget(button)
            self.questions_layout.addWidget(row)

    def _render_tags(self) -> None:
        targets = self.targets()
        original = [to_caption(key, self._style) for key in self.common_original()]
        prefix = "（全員に共通）" if len(targets) > 1 else ""
        self.existing_label.setText(prefix + (", ".join(original) if original else "（なし）"))
        self.added_list.clear()
        dictionary = self.service.dictionary
        for key in self.common_added():
            translation = dictionary.translation(key) if dictionary else ""
            entry = QListWidgetItem(f"{to_caption(key, self._style)}  {translation}".rstrip())
            entry.setData(ROLE_TAG, key)
            self.added_list.addItem(entry)
        total = self.dataset.total_modified
        self.save_btn.setText(f"💾 txtに保存（バックアップ後）　未保存の変更: {total}枚")
        self.save_btn.setEnabled(total > 0)

    def _update_status(self) -> None:
        settings = self.service.settings
        if self._dictionary_loading:
            dictionary = "タグ辞書を読み込み中…"
        elif self._dictionary_error:
            dictionary = f"⚠ タグ辞書: {self._dictionary_error.splitlines()[0]}"
        elif self.service.dictionary is not None:
            dictionary = f"タグ辞書 {len(self.service.dictionary):,}件"
        else:
            dictionary = "タグ辞書は未読み込み"
        today = self.service.tracker.today()
        limit = f"/{settings.rpd_limit}" if settings.rpd_limit else ""
        self.status_label.setText(
            f"{settings.model_name}（{'Gemini' if settings.provider == 'gemini' else 'OpenAI互換'}）| "
            f"今日 {today['requests']}{limit}回・入力 {today['input_tokens']:,}・出力 {today['output_tokens']:,} tok | "
            f"{dictionary}"
        )
        self.send_btn.setEnabled(not self.busy and self.service.dictionary is not None and bool(self.targets()))

    # ================================================================ 対象カテゴリ
    def _focus_list(self) -> list[str]:
        settings = self.service.settings
        return settings.focus_batch if self.is_batch() else settings.focus_single

    def _sync_focus_buttons(self) -> None:
        focus = self._focus_list()
        for button in self.focus_buttons:
            button.blockSignals(True)
            button.setChecked(button.property("category") in focus)
            button.blockSignals(False)

    def _on_focus_toggled(self) -> None:
        selected = [b.property("category") for b in self.focus_buttons if b.isChecked()]
        settings = self.service.settings.model_copy()
        if self.is_batch():
            settings.focus_batch = selected
        else:
            settings.focus_single = selected
        self.service.save_settings(settings)

    # ================================================================ AI への問い合わせ
    def send(self) -> None:
        text = self.input.text().strip()
        session = self.session()
        targets = self.targets()
        if not text or session is None or self.busy:
            return
        try:
            assistant = self.service.assistant()
        except Exception as error:  # noqa: BLE001 - APIキー未設定・辞書未読み込みなど
            session.log.append(ChatEntry(role="info", text=f"⚠ {error}"))
            self._render_log()
            return
        image = None
        if self.image_toggle.isChecked() and len(targets) == 1:
            try:
                image = prepare_image(targets[0].image_path, self.service.settings.image_max_side)
            except Exception as error:  # noqa: BLE001
                session.log.append(ChatEntry(role="info", text=f"⚠ 画像を読み込めませんでした: {error}"))
                self._render_log()
                return
        self.image_toggle.setChecked(False)  # 送信ごとに必ずオフへ戻す

        request = AssistRequest(
            text=text,
            existing=self.common_current(),
            rejected=list(session.rejected),
            answered=list(session.answered),
            prior_inputs=list(session.inputs),
            focus=list(self._focus_list()),
            image=image,
        )
        self._request_context = (self.target_key(), session, text)
        session.inputs.append(text)
        session.log.append(ChatEntry(role="user", text=text + ("　📷画像添付" if image else "")))
        self.input.clear()
        self._set_busy(True)
        self._render_log()
        self._request_worker = FunctionWorker(_request_assistant, assistant, request)
        self._request_thread = start_worker(
            self, self._request_worker,
            on_finished=self._on_request_finished,
            on_thread_finished=self._clear_request_worker,
        )

    def _on_request_finished(self, result: Optional[AssistResult], error: str) -> None:
        key, session, text = self._request_context
        self._set_busy(False)
        if error or result is None:
            if session.inputs and session.inputs[-1] == text:
                session.inputs.pop()
            session.log.append(ChatEntry(role="info", text=f"⚠ {error or '応答がありません'}"))
            if key == self.target_key() and not self.input.text():
                self.input.setText(text)  # 再送しやすいよう入力を戻す
        else:
            self.results[key] = result
            session.log.append(ChatEntry(role="ai", text=self._summary(result)))
        self._save_store()
        if key == self.target_key():
            self._refresh_panels()
        else:
            self._update_status()

    def _clear_request_worker(self) -> None:
        self._request_worker = self._request_thread = None

    @staticmethod
    def _summary(result: AssistResult) -> str:
        parts = [f"候補 {len(result.candidates)}件（確定 {len(result.suggested_tags)} / 推測 {len(result.possible_tags)}）"]
        if result.questions:
            parts.append(f"質問 {len(result.questions)}件")
        if result.fallback_used:
            parts.append("AIの候補が無効だったため辞書検索で補完")
        if result.dropped:
            parts.append(f"検証で除外 {len(result.dropped)}件")
        if result.from_cache:
            parts.append("前回の応答を再利用（API未使用）")
        elif result.usage:
            parts.append(f"{result.usage.input_tokens}+{result.usage.output_tokens} tok")
        text = " ・".join(parts)
        if result.dropped:
            text += "\n除外: " + ", ".join(result.dropped[:10])
        return text

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.send_btn.setText("問い合わせ中…" if busy else "送信")
        self._update_status()

    # ================================================================ タグの追加・削除
    def _append_tags(self, keys: list[str]) -> int:
        """選択中の画像に、まだ付いていないタグを追加する（既存タグは変更しない）."""
        planned = []
        for item in self.targets():
            present = set(self._keys(item.current_tags))
            additions = [to_caption(key, self._style) for key in keys if key not in present]
            if additions:
                planned.append((item, additions))
        if not planned:
            return 0
        with self.undo_stack.record(self.dataset):
            for item, additions in planned:
                item.current_tags.extend(additions)
                item.has_txt = True
        return sum(len(additions) for _, additions in planned)

    def add_checked(self) -> None:
        session = self.session()
        result = self.results.get(self.target_key())
        if session is None or result is None or not self.candidates.has_candidates():
            return
        checked = self.candidates.checked_tags()
        for tag in self.candidates.unchecked_tags():
            session.add_rejected(tag)  # 次回以降の再提案を防ぐ
        for tag in checked:
            session.unreject(tag)
        count = self._append_tags(checked)
        result.suggested_tags = []
        result.possible_tags = []
        session.log.append(ChatEntry(role="info", text=f"追加: {', '.join(checked) or '（なし）'}（{count}件）"))
        self._after_edit(count)
        self.input.setFocus()

    def answer_question(self, question: Question, answer: str) -> None:
        session = self.session()
        result = self.results.get(self.target_key())
        if session is None:
            return
        label = {"yes": "はい", "no": "いいえ", "skip": "不明"}[answer]
        tags = question.yes_tags if answer == "yes" else question.no_tags if answer == "no" else []
        count = self._append_tags(tags)
        session.answered.append(Answer(question=question.question, answer=label))
        if result:
            result.questions = [q for q in result.questions if q.id != question.id]
        session.log.append(ChatEntry(role="info", text=f"Q. {question.question} → {label}"
                                     + (f"（追加: {', '.join(tags)}）" if count else "")))
        self._after_edit(count)

    def remove_added(self) -> None:
        """この画面などで追加した未保存のタグを外す（元のタグは外さない）."""
        keys = {entry.data(ROLE_TAG) for entry in self.added_list.selectedItems()}
        session = self.session()
        if not keys or session is None:
            return
        planned = []
        for item in self.targets():
            original = set(self._keys(item.original_tags))
            kept = [t for t in item.current_tags if to_booru(t) not in keys or to_booru(t) in original]
            if kept != item.current_tags:
                planned.append((item, kept))
        if not planned:
            return
        with self.undo_stack.record(self.dataset):
            for item, kept in planned:
                item.current_tags = kept
        for key in keys:
            session.add_rejected(key)
        session.log.append(ChatEntry(role="info", text=f"外した: {', '.join(sorted(keys))}"))
        self._after_edit(len(planned))

    def _after_edit(self, changed: int) -> None:
        self._save_store()
        self._update_list_marks()
        self._refresh_panels()
        if changed:
            self.data_changed.emit()

    def _save_store(self) -> None:
        if self.store:
            self.store.save()

    def has_running_work(self) -> bool:
        return self._dictionary_thread is not None or self._request_thread is not None

    def shutdown(self) -> None:
        self._save_store()


__all__ = ["AITagAssistView"]
