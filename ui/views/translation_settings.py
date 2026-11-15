"""タブ7「🌐 タグの訳」: Google翻訳（Cloud Translation API）を使う人のための設定。

訳は JSON辞書 → Danbooru タグ CSV → Google翻訳の結果 の順に使う。JSON辞書と CSV は設定なしで使える。
Google翻訳は、ここでオンにして APIキーを登録した人だけが使う（最初はオフ）。
今月の使用文字数（このアプリから送った分）と無料枠に対する割合を表示し、アラートの割合以上なら目立たせる。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from core.i18n import tr
from core.tag_translation import (
    GoogleTranslateSettings, TranslationError, get_google_api_key,
    google_translate, set_google_api_key,
)
from ui.widgets.translation_ui import get_translator


class TranslationSettingsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        about = QLabel(tr(
            "タブ2の表と辞書編集の「訳」は、次の順に探します。\n"
            "1. JSON辞書（表の「訳」をダブルクリックして直した訳）\n"
            "2. Danbooru タグ CSV（「🔤 オートコンプリート辞書」で設定したもの）\n"
            "3. Google翻訳の結果（下で設定した人だけ。ボタンを押したときだけ送ります）"
        ))
        about.setWordWrap(True)
        layout.addWidget(about)

        google = QGroupBox(tr("Google翻訳（Cloud Translation API）"))
        form = QFormLayout(google)
        self.enabled = QCheckBox(tr("Google翻訳を使う"))
        form.addRow(self.enabled)
        key_row = QHBoxLayout()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText(tr("APIキー（Windows の資格情報マネージャーに保存します）"))
        key_row.addWidget(self.api_key, 1)
        self.test_button = QPushButton(tr("接続テスト"))
        self.test_button.clicked.connect(self._test_connection)
        key_row.addWidget(self.test_button)
        form.addRow(tr("APIキー:"), key_row)
        self.free_chars = QSpinBox()
        self.free_chars.setRange(1_000, 100_000_000)
        self.free_chars.setSingleStep(100_000)
        self.free_chars.setGroupSeparatorShown(True)
        self.free_chars.setSuffix(tr(" 文字 / 月"))
        form.addRow(tr("無料枠:"), self.free_chars)
        self.alert_percent = QSpinBox()
        self.alert_percent.setRange(1, 100)
        self.alert_percent.setSuffix(" %")
        form.addRow(tr("アラートを出す割合:"), self.alert_percent)
        self.usage_bar = QProgressBar()
        self.usage_bar.setRange(0, 1000)
        self.usage_bar.setTextVisible(False)
        self.usage_label = QLabel()
        form.addRow(tr("今月の使用量:"), self.usage_bar)
        form.addRow("", self.usage_label)
        note = QLabel(tr(
            "・Google Cloud でプロジェクトを作り、Cloud Translation API を有効にして APIキーを発行してください。\n"
            "・送るのはタグの文字だけです（画像は送りません）。訳はキャッシュに保存し、同じタグは再送しません。\n"
            "・使用量は、このアプリから送った文字数だけを数えています。同じ請求先アカウントのほかの利用は含みません。"
            "Google Cloud の「予算とアラート」も設定しておくと安心です。"
        ))
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        form.addRow(note)
        layout.addWidget(google)
        layout.addStretch()
        self.free_chars.valueChanged.connect(self.update_usage)
        self.alert_percent.valueChanged.connect(self.update_usage)

    # ---------------------------------------------------------------- 読み込み・保存
    def load(self, config: dict) -> None:
        settings = GoogleTranslateSettings.from_config(config)
        self.enabled.setChecked(settings.enabled)
        self.free_chars.setValue(settings.free_chars)
        self.alert_percent.setValue(settings.alert_percent)
        self.api_key.setText(get_google_api_key())
        self.update_usage()

    def settings(self) -> GoogleTranslateSettings:
        return GoogleTranslateSettings(self.enabled.isChecked(), self.free_chars.value(), self.alert_percent.value())

    def apply(self, config: dict) -> str:
        """設定を config に書き、APIキーを資格情報マネージャーに保存する。失敗したらメッセージを返す。"""
        self.settings().to_config(config)
        key = self.api_key.text().strip()
        try:
            if key != get_google_api_key():
                set_google_api_key(key)
        except Exception as error:  # noqa: BLE001 - keyring のバックエンドが無い環境
            return tr("Google翻訳の APIキーを保存できませんでした: {error}\n環境変数 GOOGLE_TRANSLATE_API_KEY でも指定できます。",
                      error=error)
        return ""

    def update_usage(self) -> None:
        translator = get_translator()
        used = translator.store.month_usage() if translator else 0
        limit = self.free_chars.value()
        percent = 100.0 * used / limit if limit else 0.0
        self.usage_bar.setValue(min(1000, int(percent * 10)))
        alert = percent >= self.alert_percent.value()
        self.usage_label.setText(
            tr("{used} / {limit} 文字（{percent}%）", used=f"{used:,}", limit=f"{limit:,}", percent=f"{percent:.1f}")
            + ("　" + tr("⚠ アラートの割合を超えています") if alert else "")
        )
        self.usage_label.setStyleSheet("color: #f87171; font-weight: bold;" if alert else "")

    # ---------------------------------------------------------------- 接続テスト
    def _test_connection(self):
        """入力中のキーで「hello」を1件だけ訳してみる（5文字。成功したら使用量に足す）。"""
        key = self.api_key.text().strip()
        if not key:
            QMessageBox.information(self, tr("接続テスト"), tr("APIキーを入力してください。"))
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
            QMessageBox.critical(self, tr("接続テスト"), tr("接続できませんでした:\n{error}", error=error))
            return
        translator = get_translator()
        if translator is not None:
            translator.store.add_usage(len("hello"))
            translator.store.save()
        self.update_usage()
        QMessageBox.information(self, tr("接続テスト"), tr("接続できました（hello → {text}）。", text=result[0] if result else ""))


__all__ = ["TranslationSettingsWidget"]
