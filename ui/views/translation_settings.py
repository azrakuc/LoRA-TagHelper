"""タブ7「🌐 タグの訳」: 自動翻訳（AI / Google翻訳）を使う人のための設定。

訳は JSON辞書 → Danbooru タグ CSV → 自動翻訳の結果 の順に使う。JSON辞書と CSV は設定なしで使える。
自動翻訳は、ここでオンにした人だけが使う（最初はオフ）。翻訳サービスは次の2つから選ぶ。

- AI（既定）: AIタグ補完の設定（Gemini / OpenAI互換）と APIキーをそのまま使う。使用回数は AIタグ補完と
  合わせて数え、AIタグ補完の「1日あたりの上限」に対する割合を表示する。
- Google翻訳: Cloud Translation API。APIキーと請求先アカウントの登録が必要。今月の文字数と無料枠を表示する。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from core.i18n import tr
from core.tag_translation import (
    SERVICE_AI, SERVICE_GOOGLE, TranslationError, TranslationSettings, UsageStatus, ai_usage_status,
    get_google_api_key, google_translate, set_google_api_key,
)
from ui.widgets.translation_ui import get_ai_service, get_translator, run_translation


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("QLabel { color: #a1a1aa; font-size: 11px; }")
    return label


class TranslationSettingsWidget(QWidget):
    # 自動翻訳のオン/オフ・サービス・割合・無料枠を変えた（設定画面がすぐ保存する。APIキーは［設定を保存］で保存）
    settings_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        layout = QVBoxLayout(self)

        about = QLabel(tr(
            "タブ2の表と辞書編集の「訳」は、次の順に探します。\n"
            "1. JSON辞書（表の「訳」をダブルクリックして直した訳）\n"
            "2. Danbooru タグ CSV（「🔤 オートコンプリート辞書」で設定したもの）\n"
            "3. 自動翻訳の結果（下で設定した人だけ。ボタンを押したとき、または「自動で翻訳する」をオンにしたときだけ送ります）"
        ))
        about.setWordWrap(True)
        layout.addWidget(about)

        common = QGroupBox(tr("自動翻訳"))
        common_form = QFormLayout(common)
        self.enabled = QCheckBox(tr("AI翻訳・機械翻訳を使う"))
        common_form.addRow(self.enabled)
        self.auto_translate = QCheckBox(tr("自動で翻訳する"))
        self.auto_translate.setToolTip(tr(
            "データセットを読み込んだあと、タブ2を最初に開いたときに、訳のないタグを自動で訳します（ボタンは押さなくてよくなります）。"
            "送る前の確認は出しません。ただし、上限を超えそうなときだけ確認します"))
        self.enabled.toggled.connect(self.auto_translate.setEnabled)   # 「AI翻訳・機械翻訳を使う」がオフの間は押せない
        common_form.addRow(self.auto_translate)
        common_form.addRow(_note(tr("この枠の設定は、変えるとすぐに保存されます（［💾 設定を保存］を押さなくても反映されます）。")))
        self.service = QComboBox()
        self.service.addItem(tr("AI（AIタグ補完の設定と APIキーを使う）"), SERVICE_AI)
        self.service.addItem(tr("Google翻訳（Cloud Translation API）"), SERVICE_GOOGLE)
        common_form.addRow(tr("翻訳サービス:"), self.service)
        self.alert_percent = QSpinBox()
        self.alert_percent.setRange(1, 100)
        self.alert_percent.setSuffix(" %")
        common_form.addRow(tr("アラートを出す割合:"), self.alert_percent)
        self.usage_bar = QProgressBar()
        self.usage_bar.setRange(0, 1000)
        self.usage_bar.setTextVisible(False)
        self.usage_title = QLabel()
        common_form.addRow(self.usage_title, self.usage_bar)
        self.usage_label = QLabel()
        self.usage_label.setWordWrap(True)
        common_form.addRow("", self.usage_label)
        layout.addWidget(common)

        # AI
        self.ai_group = QGroupBox(tr("AI（AIタグ補完の設定）"))
        ai_layout = QVBoxLayout(self.ai_group)
        ai_row = QHBoxLayout()
        self.ai_model_label = QLabel()
        ai_row.addWidget(self.ai_model_label)
        self.ai_test_button = QPushButton(tr("API接続テスト"))
        self.ai_test_button.clicked.connect(self._test_ai)
        ai_row.addWidget(self.ai_test_button)
        ai_row.addStretch()     # ボタンは、モデル名のすぐ右に置く（画面を広げても離れない）
        ai_layout.addLayout(ai_row)
        ai_layout.addWidget(_note(tr(
            "・接続先・モデル・APIキー・「1日あたりの上限」は、タブ「🤖 AIタグ補完」の設定を使います"
            "（Gemini の APIキーは Google AI Studio で、請求先の登録なしで発行できます）。\n"
            "・使用回数は AIタグ補完と合わせて数えます。上限に達すると、その日は AIタグ補完も使えなくなります。\n"
            "・「1日あたりの上限」を設定していないと、使用量の割合とアラートは出せません。"
            "無料枠の実際の値は AI Studio で確認して設定してください。\n"
            "・送るのはタグの文字だけです（画像は送りません）。訳は JSON辞書に自動翻訳の訳として保存し（画面では色を変えて表示）、同じタグは再送しません。"
            "Gemini の無料枠では、送った内容が Google のサービス改善に使われることがあります。"
        )))
        layout.addWidget(self.ai_group)

        # Google翻訳
        self.google_group = QGroupBox(tr("Google翻訳（Cloud Translation API）"))
        form = QFormLayout(self.google_group)
        key_row = QHBoxLayout()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText(tr("APIキー（Windows の資格情報マネージャーに保存します）"))
        key_row.addWidget(self.api_key, 1)
        self.test_button = QPushButton(tr("API接続テスト"))
        self.test_button.clicked.connect(self._test_google)
        key_row.addWidget(self.test_button)
        form.addRow(tr("APIキー:"), key_row)
        self.free_chars = QSpinBox()
        self.free_chars.setRange(1_000, 100_000_000)
        self.free_chars.setSingleStep(100_000)
        self.free_chars.setGroupSeparatorShown(True)
        self.free_chars.setSuffix(tr(" 文字 / 月"))
        form.addRow(tr("無料枠:"), self.free_chars)
        form.addRow(_note(tr(
            "・Google Cloud でプロジェクトを作り、請求先アカウントを登録して、Cloud Translation API を有効にしてから"
            " APIキーを発行してください（無料枠の範囲でも請求先の登録が必要です）。\n"
            "・使用量は、このアプリから送った文字数だけを数えています。Google Cloud の「予算とアラート」も設定しておくと安心です。"
        )))
        layout.addWidget(self.google_group)
        layout.addStretch()

        self.service.currentIndexChanged.connect(self._on_service_changed)
        self.free_chars.valueChanged.connect(self.update_usage)
        self.alert_percent.valueChanged.connect(self.update_usage)
        for signal in (self.enabled.toggled, self.auto_translate.toggled, self.service.currentIndexChanged,
                       self.free_chars.valueChanged, self.alert_percent.valueChanged):
            signal.connect(self._emit_changed)

    def _emit_changed(self, *_args):
        if not self._loading:
            self.settings_changed.emit()

    # ---------------------------------------------------------------- 読み込み・保存
    def load(self, config: dict) -> None:
        settings = TranslationSettings.from_config(config)
        self._loading = True  # 読み込みでは「変えた」として保存しない
        try:
            self.enabled.setChecked(settings.enabled)
            self.auto_translate.setChecked(settings.auto_translate)
            self.auto_translate.setEnabled(settings.enabled)
            self.service.setCurrentIndex(max(0, self.service.findData(settings.service)))
            self.free_chars.setValue(settings.free_chars)
            self.alert_percent.setValue(settings.alert_percent)
            self.api_key.setText(get_google_api_key())
        finally:
            self._loading = False
        self._on_service_changed()

    def settings(self) -> TranslationSettings:
        return TranslationSettings(self.enabled.isChecked(), self.service.currentData(), self.free_chars.value(),
                                   self.alert_percent.value(), auto_translate=self.auto_translate.isChecked())

    def apply(self, config: dict) -> str:
        """設定を config に書き、Google翻訳の APIキーを資格情報マネージャーに保存する。失敗したらメッセージを返す。"""
        self.settings().to_config(config)
        key = self.api_key.text().strip()
        try:
            if key != get_google_api_key():
                set_google_api_key(key)
        except Exception as error:  # noqa: BLE001 - keyring のバックエンドが無い環境
            return tr("Google翻訳の APIキーを保存できませんでした: {error}\n環境変数 GOOGLE_TRANSLATE_API_KEY でも指定できます。",
                      error=error)
        return ""

    def _on_service_changed(self, *_args):
        ai = self.service.currentData() == SERVICE_AI
        self.ai_group.setVisible(ai)
        self.google_group.setVisible(not ai)
        service = get_ai_service()
        if service is not None:
            self.ai_model_label.setText(tr("使用するモデル: {model}", model=service.settings.model_name))
        self.update_usage()

    def update_usage(self, *_args) -> None:
        ai = self.service.currentData() == SERVICE_AI
        alert_percent = self.alert_percent.value()
        if ai:
            service = get_ai_service()
            status = ai_usage_status(service.tracker if service else None,
                                     service.settings.rpd_limit if service else 0, alert_percent)
            self.usage_title.setText(tr("今日の使用回数:"))
            if status.limit:
                text = tr("{used} / {limit} 回（{percent}%）　AIタグ補完と合わせた回数", used=f"{status.used:,}",
                          limit=f"{status.limit:,}", percent=f"{status.percent:.1f}")
            else:
                text = tr("{used} 回　（タブ「🤖 AIタグ補完」の「1日あたりの上限」が未設定のため、割合は出せません）",
                          used=f"{status.used:,}")
        else:
            translator = get_translator()
            used = translator.store.month_usage() if translator else 0
            status = UsageStatus(used, self.free_chars.value(), alert_percent)
            self.usage_title.setText(tr("今月の使用量:"))
            text = tr("{used} / {limit} 文字（{percent}%）", used=f"{status.used:,}", limit=f"{status.limit:,}",
                      percent=f"{status.percent:.1f}")
        self.usage_bar.setValue(min(1000, int(status.percent * 10)))
        if status.alert:
            text += "　" + tr("⚠ アラートの割合を超えています")
        self.usage_label.setText(text)
        self.usage_label.setStyleSheet("QLabel { color: #f87171; font-weight: bold; }" if status.alert else "")

    def showEvent(self, event):
        # AIタグ補完の設定（モデル・1日あたりの上限）を変えた後に開いても、最新の値で表示する
        super().showEvent(event)
        self._on_service_changed()

    # ---------------------------------------------------------------- 接続テスト
    def _test_ai(self):
        """AIタグ補完の設定で「smile」を1件だけ訳してみる（1回のリクエストに数える）。"""
        from core.ai_assist.llm import LLMError, create_provider
        service, translator = get_ai_service(), get_translator()
        if service is None or translator is None:
            return
        try:
            provider = create_provider(service.settings)
        except LLMError as error:
            QMessageBox.critical(self, tr("API接続テスト"), tr("接続できませんでした:\n{error}", error=error))
            return
        translator.store.cache.pop("smile", None)

        def fetch(batch, cancelled, progress):
            translator.fetch_with_ai(["smile"], provider, batch, service.tracker)
        _done, error = run_translation(self, tr("接続を確かめています…"), 1, translator, fetch)
        self.update_usage()
        if error is not None:
            QMessageBox.critical(self, tr("API接続テスト"), tr("接続できませんでした:\n{error}", error=error))
            return
        QMessageBox.information(self, tr("API接続テスト"),
                                tr("接続できました（smile → {result}）。", result=translator.store.cache.get("smile", "")))
        self._offer_to_enable()

    def _offer_to_enable(self):
        """接続を確かめても自動翻訳がオフのままだとボタンが押せないので、有効にするか聞く。"""
        if self.enabled.isChecked():
            return
        if QMessageBox.question(self, tr("自動翻訳"), tr("自動翻訳はまだオフです。有効にしますか？")) == QMessageBox.Yes:
            self.enabled.setChecked(True)  # すぐに保存される

    def _test_google(self):
        """入力中のキーで「hello」を1件だけ訳してみる（5文字。成功したら使用量に足す）。"""
        key = self.api_key.text().strip()
        if not key:
            QMessageBox.information(self, tr("API接続テスト"), tr("APIキーを入力してください。"))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = google_translate(["hello"], key)
            error = None
        except TranslationError as exc:
            result, error = [], exc
        finally:
            QApplication.restoreOverrideCursor()
        if error is not None:
            QMessageBox.critical(self, tr("API接続テスト"), tr("接続できませんでした:\n{error}", error=error))
            return
        translator = get_translator()
        if translator is not None:
            translator.store.add_usage(len("hello"))
            translator.store.save()
        self.update_usage()
        QMessageBox.information(self, tr("API接続テスト"), tr("接続できました（hello → {result}）。", result=result[0] if result else ""))
        self._offer_to_enable()


__all__ = ["TranslationSettingsWidget"]
