"""タグクレンジング「🤖 AIタグ補完」サブタブ.

自然文から不足している Danbooru タグを AI に提案させ、チェックしたタグを画像のタグに追加する。
- AI の操作は追加のみ（既存タグは変更しない）。追加したタグは未保存の変更になり、
  タグソート・保存（Ctrl+S）でバックアップ後に txt へ保存、Ctrl+Z で元に戻せる。
- 画像はユーザーが送信ごとに指示したときだけ縮小して送る。

画面の部品（画像一覧・会話・候補とタグ）は ui/views/ai_assist_panels.py にある（Issue #4）。
このクラスは、AI への問い合わせ、タグの追加と削除、会話の状態の管理を受け持つ。
"""
from __future__ import annotations

from pathlib import Path
from functools import partial
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QListWidgetItem, QSplitter, QToolButton, QVBoxLayout, QWidget

from core.ai_assist import (
    AIAssistService, Answer, AssistRequest, AssistResult, ChatEntry, ImageSession, Question,
    SessionStore, added_booru_tags, booru_tags, common_keys, detect_style, prepare_image, to_booru, to_caption,
)
from core.dataset import DatasetModel, ImageItem
from core.tag_edit_service import add_tags, remove_tags
from ui.thumbnails import ThumbnailIconCache
from ui.views.ai_assist_panels import (
    ROLE_PATH, ROLE_TAG, ChatPanel, ImageListPanel, TagsPanel, status_text, summarize,
)
from ui.workers import FunctionWorker, finished_thread_is_current, start_worker
from core.i18n import tr


def _request_assistant(report_progress, assistant, request):
    """ワーカースレッドで LLM に問い合わせる."""
    return assistant.request(request)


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
        # 画面の部品を組み立て、よく使う要素はこのクラスからも同じ名前で参照できるようにする
        # 左: 画像一覧
        self.image_panel = ImageListPanel()
        self.image_list = self.image_panel.image_list
        self.image_list.itemSelectionChanged.connect(self._on_selection)

        # 中央: プレビュー・会話・入力
        self.chat_panel = ChatPanel()
        chat = self.chat_panel
        self.target_label, self.preview, self.log = chat.target_label, chat.preview, chat.log
        self.questions_box, self.questions_layout = chat.questions_box, chat.questions_layout
        self.focus_group, self.focus_layout = chat.focus_group, chat.focus_layout
        self.input, self.image_toggle, self.send_btn = chat.input, chat.image_toggle, chat.send_btn
        self.status_label = chat.status_label
        self.input.returnPressed.connect(self.send)
        self.send_btn.clicked.connect(self.send)

        # 右: 候補・既存タグ・追加したタグ
        self.tags_panel = TagsPanel()
        tags = self.tags_panel
        self.candidates, self.add_btn = tags.candidates, tags.add_btn
        self.existing_label, self.added_list, self.save_btn = tags.existing_label, tags.added_list, tags.save_btn
        self.add_btn.clicked.connect(self.add_checked)
        tags.remove_btn.clicked.connect(self.remove_added)
        self.save_btn.clicked.connect(self.save_requested.emit)

        main = QSplitter()
        main.addWidget(self.image_panel)
        main.addWidget(self.chat_panel)
        main.addWidget(self.tags_panel)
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
        shortcut("Alt+Right", self._navigate_next)
        shortcut("Alt+Left", self._navigate_previous)
        for i in range(1, 10):
            # partial が持つのは candidates（子の部品）だけで、self は持たない
            shortcut(f"Alt+{i}", partial(self.candidates.toggle_index, i - 1))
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
        if finished_thread_is_current(self, self._dictionary_thread):  # 前の読み込みの後片付けなら消さない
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
            entry.setText(tr("● {filename}（+{added}）", filename=item.filename, added=added) if added else item.filename)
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

    _keys = staticmethod(booru_tags)  # Danbooru 形式にそろえ、重複を除く

    @staticmethod
    def _added_tags(item: ImageItem) -> list[str]:
        """未保存で追加されたタグ（元のタグにないもの）を Danbooru 形式で返す."""
        return added_booru_tags(item)

    def common_current(self) -> list[str]:
        return common_keys([booru_tags(item.current_tags) for item in self.targets()])

    def common_original(self) -> list[str]:
        return common_keys([booru_tags(item.original_tags) for item in self.targets()])

    def common_added(self) -> list[str]:
        return common_keys([added_booru_tags(item) for item in self.targets()])

    def _on_selection(self) -> None:
        if self.is_batch():
            key = self.target_key()
            if key != self.batch_key:
                self.batch_key = key
                self.batch_session = ImageSession()
        self._sync_focus_buttons()
        self._refresh_panels()

    def _navigate_next(self) -> None:
        self.navigate(1)

    def _navigate_previous(self) -> None:
        self.navigate(-1)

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
            self.target_label.setText(tr("画像を選択してください（データセットを読み込むと一覧に表示されます）"))
            self.preview.set_image(None)
        elif batch:
            names = ", ".join(item.filename for item in targets[:6]) + (" …" if len(targets) > 6 else "")
            self.target_label.setText(tr("【まとめて追加】{targets_count}枚選択中: {names}", targets_count=len(targets), names=names))
            self.preview.set_image(targets[0].image_path)
        else:
            self.target_label.setText(targets[0].filename)
            self.preview.set_image(targets[0].image_path)
        self.add_btn.setText(tr("チェックしたタグを選択中の{targets_count}枚に追加 (Ctrl+Enter)", targets_count=len(targets)) if batch
                             else tr("チェックしたタグを追加 (Ctrl+Enter)"))
        self.focus_group.setTitle(tr("対象カテゴリ（複数選択時・保存されます）") if batch
                                  else tr("対象カテゴリ（1枚ずつ・保存されます）"))
        can_image = len(targets) == 1 and self.service.settings.supports_image
        self.image_toggle.setEnabled(can_image)
        if not can_image:
            self.image_toggle.setChecked(False)
        self._render_log()
        self._render_result()
        self._render_tags()
        self._update_status()

    def _render_log(self) -> None:
        self.chat_panel.render_log(self.session())

    def _render_result(self) -> None:
        result = self.results.get(self.target_key()) if self.targets() else None
        if result:
            self.candidates.set_candidates(result.candidates)
        else:
            self.candidates.clear_candidates()
        self._render_questions(result.questions if result else [])

    def _render_questions(self, questions: list[Question]) -> None:
        self.chat_panel.render_questions(questions, self.answer_question)

    def _render_tags(self) -> None:
        targets = self.targets()
        original = [to_caption(key, self._style) for key in self.common_original()]
        prefix = tr("（全員に共通）") if len(targets) > 1 else ""
        self.existing_label.setText(prefix + (", ".join(original) if original else tr("（なし）")))
        self.added_list.clear()
        dictionary = self.service.dictionary
        for key in self.common_added():
            translation = dictionary.translation(key) if dictionary else ""
            entry = QListWidgetItem(f"{to_caption(key, self._style)}  {translation}".rstrip())
            entry.setData(ROLE_TAG, key)
            self.added_list.addItem(entry)
        total = self.dataset.total_modified
        self.save_btn.setText(tr("💾 txtに保存（バックアップ後）　未保存の変更: {total}枚", total=total))
        self.save_btn.setEnabled(total > 0)

    def _update_status(self) -> None:
        self.status_label.setText(status_text(
            self.service.settings, self.service.tracker.today(),
            self._dictionary_loading, self._dictionary_error, self.service.dictionary,
        ))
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
                session.log.append(ChatEntry(role="info", text=tr("⚠ 画像を読み込めませんでした: {error}", error=error)))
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
        session.log.append(ChatEntry(role="user", text=text + (tr("　📷画像添付") if image else "")))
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
            session.log.append(ChatEntry(role="info", text=f"⚠ {error or tr('応答がありません')}"))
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
        # 応答の直後に次を送ると、前の問い合わせの後片付けが新しい問い合わせの開始後に届く。
        # そのときに新しい参照を消すと、新しい応答が画面に届かず「問い合わせ中…」のまま止まる
        if finished_thread_is_current(self, self._request_thread):
            self._request_worker = self._request_thread = None

    @staticmethod
    def _summary(result: AssistResult) -> str:
        return summarize(result)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.send_btn.setText(tr("問い合わせ中…") if busy else tr("送信"))
        self._update_status()

    # ================================================================ タグの追加・削除
    def _append_tags(self, keys: list[str]) -> int:
        """選択中の画像に、まだ付いていないタグを追加する（既存タグは変更しない）."""
        # 判定は Danbooru 形式で行い、追加する表記はデータセットに合わせる
        tags = [to_caption(key, self._style) for key in keys]
        with self.undo_stack.record(self.dataset):
            added = add_tags(self.targets(), tags, match=to_booru)
        return sum(len(additions) for _, additions in added)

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
        session.log.append(ChatEntry(role="info", text=tr("追加: {checked}（{count}件）", checked=', '.join(checked) or tr('（なし）'), count=count)))
        self._after_edit(count)
        self.input.setFocus()

    def answer_question(self, question: Question, answer: str) -> None:
        session = self.session()
        result = self.results.get(self.target_key())
        if session is None:
            return
        label = {"yes": tr("はい"), "no": tr("いいえ"), "skip": tr("不明")}[answer]
        tags = question.yes_tags if answer == "yes" else question.no_tags if answer == "no" else []
        count = self._append_tags(tags)
        session.answered.append(Answer(question=question.question, answer=label))
        if result:
            result.questions = [q for q in result.questions if q.id != question.id]
        session.log.append(ChatEntry(role="info", text=f"Q. {question.question} → {label}"
                                     + (tr("（追加: {tags}）", tags=', '.join(tags)) if count else "")))
        self._after_edit(count)

    def remove_added(self) -> None:
        """この画面などで追加した未保存のタグを外す（元のタグは外さない）."""
        keys = {entry.data(ROLE_TAG) for entry in self.added_list.selectedItems()}
        session = self.session()
        if not keys or session is None:
            return
        # 元のキャプションにあったタグは外さない（AI は既存タグを変えない）
        with self.undo_stack.record(self.dataset):
            changed_items = remove_tags(self.targets(), keys, match=to_booru, keep_original=True)
        if not changed_items:
            return
        for key in keys:
            session.add_rejected(key)
        session.log.append(ChatEntry(role="info", text=tr("外した: {keys}", keys=', '.join(sorted(keys)))))
        self._after_edit(len(changed_items))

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
