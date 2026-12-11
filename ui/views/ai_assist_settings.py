"""設定画面「🤖 AIタグ補完」タブ（LLM の接続先・APIキー・上限・節約設定）."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from core.ai_assist import AISettings, get_api_key, set_api_key
from ui.style import LABEL_HINT, set_label_role
from ui.widgets.translation_ui import run_with_progress
from core.i18n import tr


def _spin(value: int, low: int, high: int) -> QSpinBox:
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    return box


class _ModelCombo(QComboBox):
    """モデル名の欄: 手で入力もでき、取得した一覧から選べる（入力すると、その文字を含む候補を出す）。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        completer = QCompleter(self.model(), self)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        self.setCompleter(completer)

    def wheelEvent(self, event):
        event.ignore()      # 設定画面のスクロール中に、モデルが変わらないように

    def text(self) -> str:
        return self.currentText().strip()

    def set_text(self, text: str) -> None:
        self.setCurrentIndex(self.findText(text))
        self.setEditText(text)

    def set_models(self, names) -> None:
        """一覧を入れ替える。入力欄の名前は変えない（空のときは、空のまま）。"""
        current = self.currentText()
        self.clear()
        self.addItems(names)
        self.set_text(current)


class AIAssistSettingsWidget(QScrollArea):
    """load() で表示を設定値に合わせ、apply() で設定値とAPIキーを反映する（保存は呼び出し側）."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)

        intro = QLabel(
            tr("タグクレンジングの「🤖 AIタグ補完」で使うLLMの設定です。AIには既存タグ・入力文・回答済みの質問だけを送り、"
            "画像は［📷 画像を添付］をオンにして送信したときだけ縮小して送ります。"
            "Danbooruタグ辞書は「オートコンプリート辞書」のCSVを使います。")
        )
        intro.setWordWrap(True)
        set_label_role(intro, LABEL_HINT)
        layout.addWidget(intro)

        form = QFormLayout()
        self.provider = QComboBox()
        self.provider.addItem(tr("Gemini（無料枠）"), "gemini")
        self.provider.addItem(tr("OpenAI互換（OpenAI / OpenRouter / LM Studio / Ollama / vLLM 等）"), "openai")
        form.addRow(tr("プロバイダ"), self.provider)
        layout.addLayout(form)

        gemini = QGroupBox("Gemini")
        gemini_form = QFormLayout(gemini)
        self.gemini_model = _ModelCombo()
        self.btn_gemini_models = QPushButton(tr("🔄 一覧を取得"))
        self.btn_gemini_models.clicked.connect(self.fetch_gemini_models)
        self.gemini_thinking = QComboBox()
        self.gemini_thinking.addItems(["minimal", "low", "medium", "high", ""])
        self.gemini_key = QLineEdit()
        self.gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key.setPlaceholderText(tr("Google AI Studio のAPIキー（環境変数 GEMINI_API_KEY でも可）"))
        gemini_form.addRow(tr("モデル"), self._model_row(self.gemini_model, self.btn_gemini_models))
        gemini_form.addRow(tr("思考レベル（空=指定しない）"), self.gemini_thinking)
        gemini_form.addRow(tr("APIキー"), self.gemini_key)
        layout.addWidget(gemini)

        openai = QGroupBox(tr("OpenAI互換"))
        openai_form = QFormLayout(openai)
        self.openai_url = QLineEdit()
        self.openai_url.setPlaceholderText(tr("例: http://localhost:11434/v1 または https://api.openai.com/v1"))
        self.openai_model = _ModelCombo()
        self.btn_openai_models = QPushButton(tr("🔄 一覧を取得"))
        self.btn_openai_models.clicked.connect(self.fetch_openai_models)
        self.openai_key = QLineEdit()
        self.openai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai_key.setPlaceholderText(tr("ローカルLLMは空欄でOK（環境変数 OPENAI_API_KEY でも可）"))
        self.openai_json = QCheckBox(tr("JSONモードを指定（非対応サーバーは自動で無効化）"))
        self.openai_vision = QCheckBox(tr("画像入力に対応したモデル"))
        openai_form.addRow(tr("Base URL（…/v1）"), self.openai_url)
        openai_form.addRow(tr("モデル"), self._model_row(self.openai_model, self.btn_openai_models))
        openai_form.addRow(tr("APIキー"), self.openai_key)
        openai_form.addRow(self.openai_json)
        openai_form.addRow(self.openai_vision)
        # 接続先は自由に設定できるため、APIキーの送り先になることを明記する（レビュー #13 L4）
        self.openai_url_note = QLabel(
            tr("※ APIキーは、上の Base URL の接続先にそのまま送られます。"
            "信頼できる接続先（OpenAI の公式 URL や自分の PC で動かしているサーバーなど）だけを設定してください。")
        )
        self.openai_url_note.setWordWrap(True)
        set_label_role(self.openai_url_note, LABEL_HINT)
        openai_form.addRow(self.openai_url_note)
        layout.addWidget(openai)

        self.lbl_models = QLabel(tr("「一覧を取得」は、入力中の APIキーで接続先に問い合わせます。"))
        self.lbl_models.setWordWrap(True)
        set_label_role(self.lbl_models, LABEL_HINT)
        layout.addWidget(self.lbl_models)

        key_note = QLabel(tr("APIキーは設定ファイルには保存せず、Windowsの資格情報マネージャーに保存します。"
                             "この PC の中だけに保存するので、配布するアプリには含まれません（使う人がそれぞれ入力します）。"))
        key_note.setWordWrap(True)
        set_label_role(key_note, LABEL_HINT)
        layout.addWidget(key_note)

        limits = QGroupBox(tr("上限・トークン節約"))
        limits_form = QFormLayout(limits)
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0, 2)
        self.temperature.setSingleStep(0.1)
        self.timeout = _spin(90, 5, 600)
        self.rpm = _spin(0, 0, 10000)
        self.rpd = _spin(0, 0, 1000000)
        self.max_out = _spin(AISettings().max_output_tokens, 100, 65536)
        self.retry_max_out = _spin(AISettings().retry_max_output_tokens, 0, 65536)
        self.retry_max_out.setToolTip(
            tr("Gemini で、出力上限に達して応答が空だったときに、この上限で1回だけ再試行します。\n"
            "0、または最大出力トークン以下にすると再試行しません。再試行も1分・1日の回数に数えます。")
        )
        self.max_existing = _spin(60, 0, 500)
        self.max_hints = _spin(15, 0, 100)
        self.max_s = _spin(8, 1, 30)
        self.max_p = _spin(8, 0, 30)
        self.max_q = _spin(2, 0, 5)
        self.image_side = _spin(512, 128, 2048)
        self.cache = QCheckBox(tr("同じ内容の送信は前回の応答を再利用（APIを呼ばない）"))
        limits_form.addRow("temperature", self.temperature)
        limits_form.addRow(tr("応答待ちの上限（秒）"), self.timeout)
        limits_form.addRow(tr("1分あたりの上限（0=無制限）"), self.rpm)
        limits_form.addRow(tr("1日あたりの上限（0=無制限）"), self.rpd)
        quota_note = QLabel(tr("※ 無料枠の実際の上限は Google AI Studio のレート制限ページで確認してください"))
        set_label_role(quota_note, LABEL_HINT)
        limits_form.addRow(quota_note)
        limits_form.addRow(tr("最大出力トークン"), self.max_out)
        limits_form.addRow(tr("再試行時の最大出力トークン（0=再試行しない）"), self.retry_max_out)
        token_note = QLabel(tr("※ Gemini では、思考に使うトークンも最大出力トークンに含まれます"))
        set_label_role(token_note, LABEL_HINT)
        limits_form.addRow(token_note)
        limits_form.addRow(tr("送信する既存タグ数の上限"), self.max_existing)
        limits_form.addRow(tr("辞書ヒント数"), self.max_hints)
        limits_form.addRow(tr("確定候補の最大数"), self.max_s)
        limits_form.addRow(tr("推測候補の最大数"), self.max_p)
        limits_form.addRow(tr("質問の最大数"), self.max_q)
        limits_form.addRow(tr("送信画像の長辺(px)"), self.image_side)
        limits_form.addRow(self.cache)
        layout.addWidget(limits)
        layout.addStretch(1)
        self.setWidget(body)

    def _model_row(self, combo: _ModelCombo, button: QPushButton) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(combo, stretch=1)
        layout.addWidget(button)
        return row

    def fetch_gemini_models(self) -> None:
        self._fetch_models(self.gemini_model, "gemini", self.gemini_key.text().strip(), "")

    def fetch_openai_models(self) -> None:
        self._fetch_models(self.openai_model, "openai", self.openai_key.text().strip(),
                           self.openai_url.text().strip().rstrip("/"))

    def _fetch_models(self, combo: _ModelCombo, provider: str, api_key: str, base_url: str) -> None:
        """入力中の接続先とキーでモデルの一覧を取り、combo の候補にする（別スレッドで通信する）。"""
        from core.ai_assist.llm import LLMError, list_models

        timeout = self.timeout.value()

        def work(cancelled, _progress):
            names = list_models(provider, api_key, base_url, timeout)
            return None if cancelled() else names

        try:
            names = run_with_progress(self, tr("モデルの一覧を取得しています…"), 1, work, title=tr("モデルの一覧"))
        except LLMError as error:
            self.lbl_models.setText(str(error))
            return
        if names is None:
            return
        if not names:
            self.lbl_models.setText(tr("使えるモデルがありませんでした。"))
            return
        combo.set_models(names)
        self.lbl_models.setText(tr("{count} 件のモデルを取得しました。欄の右の▼から選べます。", count=len(names)))

    def load(self, settings: AISettings) -> None:
        self._settings = settings
        self.provider.setCurrentIndex(0 if settings.provider == "gemini" else 1)
        self.gemini_model.set_text(settings.gemini_model)
        self.gemini_thinking.setCurrentText(settings.gemini_thinking_level)
        self.gemini_key.setText(get_api_key("gemini"))
        self.openai_url.setText(settings.openai_base_url)
        self.openai_model.set_text(settings.openai_model)
        self.openai_key.setText(get_api_key("openai"))
        self.openai_json.setChecked(settings.openai_json_mode)
        self.openai_vision.setChecked(settings.openai_vision)
        self.temperature.setValue(settings.temperature)
        self.timeout.setValue(settings.request_timeout)
        self.rpm.setValue(settings.rpm_limit)
        self.rpd.setValue(settings.rpd_limit)
        self.max_out.setValue(settings.max_output_tokens)
        self.retry_max_out.setValue(settings.retry_max_output_tokens)
        self.max_existing.setValue(settings.max_existing_in_prompt)
        self.max_hints.setValue(settings.max_hints)
        self.max_s.setValue(settings.max_s)
        self.max_p.setValue(settings.max_p)
        self.max_q.setValue(settings.max_q)
        self.image_side.setValue(settings.image_max_side)
        self.cache.setChecked(settings.cache_enabled)

    def settings(self) -> AISettings:
        """画面の値から設定を作る（対象カテゴリの選択など画面にない値は引き継ぐ）."""
        base = getattr(self, "_settings", AISettings())
        return base.model_copy(update=dict(
            provider=self.provider.currentData(),
            gemini_model=self.gemini_model.text() or AISettings().gemini_model,
            gemini_thinking_level=self.gemini_thinking.currentText(),
            openai_base_url=self.openai_url.text().strip().rstrip("/"),
            openai_model=self.openai_model.text(),
            openai_json_mode=self.openai_json.isChecked(),
            openai_vision=self.openai_vision.isChecked(),
            temperature=self.temperature.value(),
            request_timeout=self.timeout.value(),
            rpm_limit=self.rpm.value(),
            rpd_limit=self.rpd.value(),
            max_output_tokens=self.max_out.value(),
            retry_max_output_tokens=self.retry_max_out.value(),
            max_existing_in_prompt=self.max_existing.value(),
            max_hints=self.max_hints.value(),
            max_s=self.max_s.value(),
            max_p=self.max_p.value(),
            max_q=self.max_q.value(),
            image_max_side=self.image_side.value(),
            cache_enabled=self.cache.isChecked(),
        ))

    def save_api_keys(self) -> str:
        """変更されたAPIキーを資格情報マネージャーへ保存する。失敗時はエラーメッセージを返す."""
        try:
            for provider, edit in (("gemini", self.gemini_key), ("openai", self.openai_key)):
                if edit.text().strip() != get_api_key(provider):
                    set_api_key(provider, edit.text().strip())
        except Exception as error:  # noqa: BLE001
            return (tr("APIキーを保存できませんでした: {error}\n環境変数 GEMINI_API_KEY / OPENAI_API_KEY でも指定できます。", error=error))
        return ""


__all__ = ["AIAssistSettingsWidget"]
