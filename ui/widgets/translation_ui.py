"""タグの訳を表に出す・手で直す・Google翻訳で補うための共通部品。

訳の検索器（core.tag_translation.TagTranslator）はメインウィンドウが1つ作り、set_translator で登録する。
表や辞書エディタは get_translator() で取り出す（登録されていなければ訳の列は空になる）。
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QTableWidgetItem

from core.i18n import N_, tr
from core.tag_dictionary import normalize_tag
from core.tag_translation import (
    SOURCE_CSV, SOURCE_DICTIONARY, SOURCE_GOOGLE, GoogleTranslateSettings, TranslationError,
    get_google_api_key,
)

_translator = None

SOURCE_LABELS = {
    SOURCE_DICTIONARY: N_("JSON辞書"),
    SOURCE_CSV: N_("Danbooru タグ CSV"),
    SOURCE_GOOGLE: N_("Google翻訳"),
}
TRANSLATION_ROLE = Qt.UserRole + 10  # 訳のセル: 正規化したタグ


def set_translator(translator) -> None:
    global _translator
    _translator = translator


def get_translator():
    return _translator


def translation_item(tag: str, dictionary=None, editable: bool = True) -> QTableWidgetItem:
    """訳のセル。出どころはツールチップに出し、Google翻訳の訳は斜体にする（未確定の訳）。"""
    translator = get_translator()
    text, source = translator.lookup(tag, dictionary) if translator else ("", "")
    item = QTableWidgetItem(text)
    item.setData(TRANSLATION_ROLE, normalize_tag(tag))
    flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
    if editable:
        flags |= Qt.ItemIsEditable
    item.setFlags(flags)
    tip = (text + "\n" + tr("訳の出どころ: {source}", source=tr(SOURCE_LABELS[source]))) if source else tr("訳はありません")
    if editable:
        tip += "\n" + tr("ダブルクリックで編集すると、JSON辞書に保存します（空にすると辞書の訳を消します）")
    item.setToolTip(tip)
    if source == SOURCE_GOOGLE:
        font = QFont(item.font())
        font.setItalic(True)
        item.setFont(font)
    return item


def dictionary_translations():
    """多数の行を作る前に1回だけ辞書の訳を読む（translation_item に渡す）。"""
    translator = get_translator()
    return translator.dictionary_translations() if translator else {}


def save_translation(parent, tag: str, text: str) -> bool:
    """手で直した訳を JSON辞書に保存する。保存できたら True。"""
    translator = get_translator()
    if translator is None:
        return False
    try:
        translator.set_dictionary_translation(tag, text)
    except ValueError:
        QMessageBox.information(parent, tr("JSON辞書が利用できません"),
                                tr("訳を保存するには、設定画面でJSON辞書を作成または選択してください。"))
        return False
    except OSError as error:
        QMessageBox.critical(parent, tr("辞書保存エラー"), tr("辞書を保存できませんでした:\n{error}", error=error))
        return False
    return True


def make_google_button(parent=None) -> QPushButton:
    button = QPushButton(tr("🌐 未翻訳を Google翻訳"), parent)
    update_google_button(button)
    return button


def update_google_button(button: QPushButton) -> None:
    """Google翻訳を設定していない人には、押せないボタンとして見せる（設定のしかたをツールチップで案内）。"""
    translator = get_translator()
    enabled = bool(translator and GoogleTranslateSettings.from_config(translator.config_mgr.config).enabled)
    button.setEnabled(enabled)
    button.setToolTip(tr("訳のないタグだけを Google翻訳に送ります（タグの文字だけを送ります）")
                      if enabled else tr("Google翻訳は、タブ7「🌐 タグの訳」で有効にすると使えます"))


def translate_missing_with_google(parent, tags) -> bool:
    """訳のないタグを Google翻訳で訳す。送る前に件数・文字数・今月の使用量を見せて確認する。

    無料枠を超えそうなときは警告して［いいえ］を既定にし、送った後に使用量がアラートの割合
    （既定 80%）以上ならアラートを出す。訳が増えたら True。
    """
    translator = get_translator()
    if translator is None:
        return False
    settings = GoogleTranslateSettings.from_config(translator.config_mgr.config)
    if not settings.enabled:
        QMessageBox.information(parent, tr("Google翻訳"), tr("Google翻訳は、タブ7「🌐 タグの訳」で有効にすると使えます"))
        return False
    api_key = get_google_api_key()
    if not api_key:
        QMessageBox.information(parent, tr("Google翻訳"), tr("APIキーが登録されていません。タブ7「🌐 タグの訳」で登録してください。"))
        return False
    keys = translator.untranslated(tags)
    if not keys:
        QMessageBox.information(parent, tr("Google翻訳"), tr("訳のないタグはありません。"))
        return False
    chars = translator.count_chars(keys)
    status = translator.usage_status()
    after = status.after(chars)
    message = tr("訳のない {count} 個のタグ（{chars} 文字）を Google翻訳に送ります。\n"
                 "今月の使用量: {used} / {limit} 文字（{percent}%）→ 送信後 {after_percent}%",
                 count=len(keys), chars=f"{chars:,}", used=f"{status.used:,}", limit=f"{status.limit:,}",
                 percent=f"{status.percent:.1f}", after_percent=f"{after.percent:.1f}")
    over = after.used > after.limit
    if over:
        message += "\n\n" + tr("⚠ 無料枠を超えます。超えた分は料金がかかります。")
    box = QMessageBox(QMessageBox.Warning if over else QMessageBox.Question, tr("Google翻訳"), message,
                      QMessageBox.Yes | QMessageBox.No, parent)
    box.setDefaultButton(QMessageBox.No if over else QMessageBox.Yes)
    if box.exec() != QMessageBox.Yes:
        return False

    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        done = translator.translate_with_google(keys, api_key)
        error = None
    except TranslationError as exc:
        done, error = 0, exc
    finally:
        QApplication.restoreOverrideCursor()
    if error is not None:
        QMessageBox.critical(parent, tr("Google翻訳"), tr("翻訳できませんでした:\n{error}", error=error))
    warn_if_usage_high(parent)
    return bool(done)


def warn_if_usage_high(parent) -> None:
    translator = get_translator()
    if translator is None:
        return
    status = translator.usage_status()
    if status.alert:
        QMessageBox.warning(
            parent, tr("Google翻訳の使用量"),
            tr("今月の Google翻訳の使用量が、無料枠の {percent}% に達しました（{used} / {limit} 文字）。\n"
               "このアプリから送った分だけを数えています。Google Cloud の「予算とアラート」でも確認してください。",
               percent=f"{status.percent:.1f}", used=f"{status.used:,}", limit=f"{status.limit:,}"),
        )


__all__ = [
    "SOURCE_LABELS", "TRANSLATION_ROLE", "dictionary_translations", "get_translator", "make_google_button",
    "save_translation", "set_translator", "translate_missing_with_google", "translation_item",
    "update_google_button", "warn_if_usage_high",
]
