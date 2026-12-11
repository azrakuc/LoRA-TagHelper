"""タグの訳を表に出す・手で直す・自動翻訳（AI / Google翻訳）で補うための共通部品。

訳の検索器（core.tag_translation.TagTranslator）と AIタグ補完のサービスはメインウィンドウが作り、
set_translator / set_ai_service で登録する。表や辞書エディタは get_translator() で取り出す
（登録されていなければ訳の列は空になる）。
"""

import logging
import threading

from PySide6.QtCore import QEventLoop, QObject, Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QMessageBox, QProgressDialog, QPushButton, QTableWidgetItem

from core.i18n import N_, tr
from core.tag_dictionary import normalize_tag
from core.tag_translation import (
    SERVICE_AI, SOURCE_CSV, SOURCE_DICTIONARY, SOURCE_MACHINE, DictionaryTranslations, TranslationBatch,
    TranslationError, ai_usage_status, get_google_api_key,
)
from ui.widgets.dictionary_warning import warn_unreadable_dictionary
from ui.workers import FunctionWorker, start_worker

logger = logging.getLogger(__name__)

_translator = None
_ai_service = None
_active_runs = []  # 実行中の自動翻訳（スレッドが終わるまで残す。終了時の待機が見る）

SOURCE_LABELS = {
    SOURCE_DICTIONARY: N_("JSON辞書"),
    SOURCE_CSV: N_("Danbooru タグ CSV"),
    SOURCE_MACHINE: N_("自動翻訳"),
}
TRANSLATION_ROLE = Qt.UserRole + 10  # 訳のセル: 正規化したタグ
# 自動翻訳の訳の文字色（暗い背景で読める琥珀色）。手で直すと通常の色に戻る
MACHINE_TRANSLATION_COLOR = "#fbbf24"


def set_translator(translator) -> None:
    global _translator
    _translator = translator


def get_translator():
    return _translator


def set_ai_service(service) -> None:
    global _ai_service
    _ai_service = service


def get_ai_service():
    return _ai_service


# ---------------------------------------------------------------- 表のセル
def translation_tooltip(text: str, source: str) -> str:
    """訳のツールチップ（訳と出どころ）。訳がなければ、ないことを伝える。"""
    if not source:
        return tr("訳はありません")
    return text + "\n" + tr("訳の出どころ: {source}", source=tr(SOURCE_LABELS[source]))


def translation_item(tag: str, tables=None, editable: bool = True) -> QTableWidgetItem:
    """訳のセル。出どころはツールチップに出し、自動翻訳の訳は色を変えて斜体にする（まだ確かめていない訳）。

    tables は dictionary_translations() の戻り値（多数の行を作るときに1回だけ読んで渡す）。
    """
    translator = get_translator()
    text, source = translator.lookup(tag, tables) if translator else ("", "")
    item = QTableWidgetItem(text)
    item.setData(TRANSLATION_ROLE, normalize_tag(tag))
    flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
    if editable:
        flags |= Qt.ItemIsEditable
    item.setFlags(flags)
    tip = translation_tooltip(text, source)
    if source == SOURCE_MACHINE:
        tip += "\n" + tr("この色の訳は自動翻訳です。直すと確かめた訳として保存し、通常の色になります。")
    if editable:
        tip += "\n" + tr("ダブルクリックで編集すると、JSON辞書に保存します（空にすると辞書の訳を消します）")
    item.setToolTip(tip)
    if source == SOURCE_MACHINE:
        font = QFont(item.font())
        font.setItalic(True)
        item.setFont(font)
        item.setForeground(QBrush(QColor(MACHINE_TRANSLATION_COLOR)))
    return item


def dictionary_translations():
    """多数の行を作る前に1回だけ辞書の訳を読む（translation_item に渡す）。"""
    translator = get_translator()
    return translator.dictionary_translations() if translator else DictionaryTranslations()


def save_translation(parent, tag: str, text: str) -> bool:
    """手で直した訳を JSON辞書に保存する。保存できたら True。"""
    translator = get_translator()
    if translator is None or warn_unreadable_dictionary(parent, translator.config_mgr):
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


# ---------------------------------------------------------------- 自動翻訳ボタン
def make_translate_button(parent=None) -> QPushButton:
    button = QPushButton(tr("🌐 未翻訳を自動翻訳"), parent)
    update_translate_button(button)
    return button


def _service_name(settings) -> str:
    if settings.service == SERVICE_AI:
        service = get_ai_service()
        model = service.settings.model_name if service is not None else ""
        return tr("AI（{model}）", model=model) if model else tr("AI")
    return tr("Google翻訳")


def update_translate_button(button: QPushButton) -> None:
    """自動翻訳を設定していない人には、押せないボタンとして見せる（設定のしかたをツールチップで案内）。"""
    translator = get_translator()
    settings = translator.settings if translator else None
    enabled = bool(settings and settings.enabled)
    button.setEnabled(enabled)
    button.setToolTip(tr("訳のないタグだけを {service} に送ります（タグの文字だけを送ります）", service=_service_name(settings))
                      if enabled else tr("自動翻訳は、タブ7「🌐 タグの訳」で有効にすると使えます"))


# ---------------------------------------------------------------- 使用量
def usage_status(settings=None):
    """今の翻訳サービスの使用量。AI は今日のリクエスト回数、Google翻訳は今月の文字数。"""
    translator = get_translator()
    if translator is None:
        return None
    settings = settings or translator.settings
    if settings.service == SERVICE_AI:
        service = get_ai_service()
        if service is None:
            return None
        return ai_usage_status(service.tracker, service.settings.rpd_limit, settings.alert_percent)
    return translator.google_usage_status()


def warn_if_usage_high(parent) -> None:
    translator = get_translator()
    if translator is None:
        return
    settings = translator.settings
    status = usage_status(settings)
    if status is None or not status.alert:
        return
    if settings.service == SERVICE_AI:
        text = tr("今日の AI の使用回数が、1日あたりの上限の {percent}% に達しました（{used} / {limit} 回）。\n"
                  "AIタグ補完と合わせた回数です。上限は AI Studio で確認して、タブ7「🤖 AIタグ補完」で設定してください。",
                  percent=f"{status.percent:.1f}", used=f"{status.used:,}", limit=f"{status.limit:,}")
    else:
        text = tr("今月の Google翻訳の使用量が、無料枠の {percent}% に達しました（{used} / {limit} 文字）。\n"
                  "このアプリから送った分だけを数えています。Google Cloud の「予算とアラート」でも確認してください。",
                  percent=f"{status.percent:.1f}", used=f"{status.used:,}", limit=f"{status.limit:,}")
    QMessageBox.warning(parent, tr("自動翻訳の使用量"), text)


# ---------------------------------------------------------------- 実行
def translation_running() -> bool:
    """自動翻訳の通信が動いているか。アプリを終えるときに、終わるのを待つかどうかの判断に使う。"""
    return bool(_active_runs)


def request_cancel() -> None:
    """動いている自動翻訳を、次のリクエストの前で止める（［中止］と同じ）。アプリを終えるときにも使う。"""
    for run in list(_active_runs):
        run.cancel.set()


class _Run(QObject):
    """別スレッドで動かす1回分の処理。結果と進み具合は、画面のスレッドで受け取る。

    start_worker の決まり（コールバックは QObject のメソッドにする）に合わせて、受け取る側を QObject にしてある。
    """

    def __init__(self, dialog, work, loop):
        super().__init__()
        self.cancel = threading.Event()
        self.dialog = dialog
        self.work = work
        self.loop = loop
        self.outcome = None  # ("ok", 戻り値) または ("error", 例外)
        # start_worker の決まり: on_thread_finished が来るまで worker とスレッドへの参照を持ち続ける。
        # 持たないと、run_with_progress を抜けた時点で Python 側が worker を消し、スレッドの後片付けと
        # ぶつかってプロセスが落ちる（Segmentation fault。#21 の後に見つけた不具合）
        self.worker = None
        self.thread = None

    def call(self, _report_progress, *_args):  # 別スレッドで動く（FunctionWorker から呼ばれる）
        try:
            return ("ok", self.work(self.cancel.is_set, lambda done, total: _report_progress("", done, total)))
        except Exception as error:  # noqa: BLE001 - 画面のスレッドで投げ直す
            return ("error", error)

    def on_progress(self, _phase, done, _total):
        self.dialog.setValue(min(done, self.dialog.maximum()))

    def on_finished(self, outcome, _error):
        self.outcome = outcome
        self.loop.quit()

    def on_thread_finished(self):
        # スレッドの後片付けが終わってから参照を手放す（worker とスレッドは deleteLater で消える）
        self.worker = None
        self.thread = None
        if self in _active_runs:
            _active_runs.remove(self)


def run_with_progress(parent, label: str, total: int, work, title: str = ""):
    """work(cancelled, progress) を QThread（start_worker）で動かし、終わるまで進み具合を表示する（画面は固めない）。

    cancelled() は［中止］が押されたら（または request_cancel() が呼ばれたら）True。
    progress(done, total) で進み具合を伝える。work の戻り値を返し、work の例外はそのまま投げ直す。
    待つのは、この関数の中だけで回すイベントループ（busy loop ではない）。
    """
    dialog = QProgressDialog(label, tr("中止"), 0, max(1, total), parent)
    dialog.setWindowTitle(title or tr("自動翻訳"))
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setMinimumDuration(0)
    dialog.setValue(0)
    loop = QEventLoop()
    run = _Run(dialog, work, loop)
    dialog.canceled.connect(run.cancel.set)
    _active_runs.append(run)
    run.worker = FunctionWorker(run.call)
    run.thread = start_worker(run, run.worker, on_finished=run.on_finished, on_progress=run.on_progress,
                              on_thread_finished=run.on_thread_finished)
    loop.exec()
    dialog.canceled.disconnect(run.cancel.set)  # 閉じるときの canceled で、終わった処理を中止扱いにしない
    dialog.close()
    kind, value = run.outcome
    # 例外を持ったまま投げ直すと「run → outcome → 例外 → トレースバック → この関数の実行状態 → run」の
    # 循環になり、run・ダイアログ・呼び出し元の部品が GC まで消えなくなる（#40）。投げる前に手放す
    run.outcome = None
    if kind == "error":
        try:
            raise value
        finally:
            value = None
    return value


def run_translation(parent, label: str, total: int, translator, fetch):
    """fetch(batch, cancelled, progress) を別スレッドで動かし、訳せた分を画面のスレッドで保存する。

    別スレッドでは通信だけを行い、キャッシュ・使用量・JSON辞書への書き込み（translator.commit）は、終わってから
    画面のスレッドで行う（別スレッドと画面が同じキャッシュとファイルを同時に触らないように。レビュー #20 M3）。
    途中で止まったとき（エラー・上限・中止）も、訳せた分は保存する。

    戻り値は (保存した件数, TranslationError または None)。保存に失敗したときはその理由を画面に出す。
    """
    batch = TranslationBatch()
    error = None

    def work(cancelled, progress):
        fetch(batch, cancelled, progress)

    try:
        run_with_progress(parent, label, total, work)
    except TranslationError as exc:
        # トレースバックを外して持つ（持ったままだと、この関数の実行状態との循環になる。#40）。
        # 想定外のエラーのトレースバックは、起きた場所でログに出している（core/tag_translation.py）
        error = exc.with_traceback(None)
    done = 0
    try:
        done = translator.commit(batch)
    except OSError as exc:
        logger.warning("自動翻訳の訳を保存できませんでした: %s", exc)
        QMessageBox.critical(parent, tr("自動翻訳"), tr("訳を保存できませんでした:\n{error}", error=exc))
    return done, error


def translate_automatically(parent, tags) -> bool:
    """「自動で翻訳する」: 読み込んだあとに、訳のないタグを、ボタンを押さずに訳す（#7）。

    「AI翻訳・機械翻訳を使う」と「自動で翻訳する」の両方がオンのときだけ動く（どちらかがオフなら、何も出さずに False）。
    ``translate_missing`` と同じ処理で、違いは次のとおり: 件数の確認は出さない（上限を超えそうなときだけ確認する）。
    訳すものがないときも、何も出さない。エラーは今までどおり画面に出す。訳が増えたら True。
    """
    translator = get_translator()
    if translator is None or not translator.settings.runs_automatically:
        return False
    # 辞書が読めないあいだは、辞書にある訳も「訳なし」に見えるので、確認なしでは送らない
    if translator.config_mgr and translator.config_mgr.tag_dictionary_error():
        return False
    return translate_missing(parent, tags, automatic=True)


def translate_missing(parent, tags, automatic: bool = False) -> bool:
    """訳のないタグを、設定した翻訳サービスで訳す。送る前に件数と使用量を見せて確認する。

    上限（AI は1日あたりの回数、Google翻訳は無料枠）を超えそうなときは警告して［いいえ］を既定にし、
    送った後に使用量がアラートの割合（既定 80%）以上ならアラートを出す。訳が増えたら True。

    automatic（translate_automatically から呼ぶ）のときは、上限を超えそうなとき以外は確認せずに送り、
    訳すものがないときは何も出さない。
    """
    translator = get_translator()
    if translator is None:
        return False
    settings = translator.settings
    if not settings.enabled:
        if not automatic:
            QMessageBox.information(parent, tr("自動翻訳"), tr("自動翻訳は、タブ7「🌐 タグの訳」で有効にすると使えます"))
        return False
    keys = translator.untranslated(tags)
    if not keys:
        if not automatic:
            QMessageBox.information(parent, tr("自動翻訳"), tr("訳のないタグはありません。"))
        return False
    if settings.service == SERVICE_AI:
        prepared = _prepare_ai(parent, translator, keys, settings)
    else:
        prepared = _prepare_google(parent, translator, keys)
    if prepared is None:
        return False
    message, over, fetch = prepared
    if over or not automatic:       # 自動のときは、上限を超えそうなときだけ確認する
        box = QMessageBox(QMessageBox.Warning if over else QMessageBox.Question, tr("自動翻訳"), message,
                          QMessageBox.Yes | QMessageBox.No, parent)
        box.setDefaultButton(QMessageBox.No if over else QMessageBox.Yes)
        if box.exec() != QMessageBox.Yes:
            return False

    done, error = run_translation(parent, tr("{count} 個のタグを翻訳しています…", count=len(keys)), len(keys),
                                  translator, fetch)
    if error is not None:
        text = tr("翻訳できませんでした:\n{error}", error=error)
        if done:
            text += "\n" + tr("（止まるまでに {count} 個のタグを訳しました）", count=done)
        QMessageBox.critical(parent, tr("自動翻訳"), text)
    warn_if_usage_high(parent)
    return bool(done)


def _prepare_ai(parent, translator, keys, settings):
    from core.ai_assist.llm import LLMError, create_provider

    service = get_ai_service()
    if service is None:
        return None
    try:
        provider = create_provider(service.settings)
    except LLMError as error:
        QMessageBox.information(parent, tr("自動翻訳"),
                                tr("AI に接続できません。タブ7「🤖 AIタグ補完」の設定を確認してください。\n{error}", error=error))
        return None
    requests = translator.ai_request_count(keys)
    status = ai_usage_status(service.tracker, service.settings.rpd_limit, settings.alert_percent)
    after = status.after(requests)
    message = tr("訳のない {count} 個のタグを AI（{model}）に送ります（リクエスト {requests} 回）。",
                 count=len(keys), model=service.settings.model_name, requests=requests)
    if status.limit:
        message += "\n" + tr("今日の使用回数: {used} / {limit} 回（{percent}%）→ 送信後 {after_percent}%",
                             used=f"{status.used:,}", limit=f"{status.limit:,}",
                             percent=f"{status.percent:.1f}", after_percent=f"{after.percent:.1f}")
    else:
        message += "\n" + tr("今日の使用回数: {used} 回（1日あたりの上限は未設定）", used=f"{status.used:,}")
    message += "\n" + tr("AIタグ補完と同じ回数に数えます。")
    if after.over:
        message += "\n\n" + tr("⚠ 1日あたりの上限を超えます。上限に達した時点で止まり、その日は AIタグ補完も使えなくなります。")

    def fetch(batch, cancelled, progress):
        translator.fetch_with_ai(keys, provider, batch, service.tracker, cancelled, progress)
    return message, after.over, fetch


def _prepare_google(parent, translator, keys):
    api_key = get_google_api_key()
    if not api_key:
        QMessageBox.information(parent, tr("自動翻訳"), tr("APIキーが登録されていません。タブ7「🌐 タグの訳」で登録してください。"))
        return None
    chars = translator.count_chars(keys)
    status = translator.google_usage_status()
    after = status.after(chars)
    message = tr("訳のない {count} 個のタグ（{chars} 文字）を Google翻訳に送ります。\n"
                 "今月の使用量: {used} / {limit} 文字（{percent}%）→ 送信後 {after_percent}%",
                 count=len(keys), chars=f"{chars:,}", used=f"{status.used:,}", limit=f"{status.limit:,}",
                 percent=f"{status.percent:.1f}", after_percent=f"{after.percent:.1f}")
    if after.over:
        message += "\n\n" + tr("⚠ 無料枠を超えます。超えた分は料金がかかります。")

    def fetch(batch, cancelled, progress):
        translator.fetch_with_google(keys, api_key, batch, cancelled, progress)
    return message, after.over, fetch


__all__ = [
    "MACHINE_TRANSLATION_COLOR", "SOURCE_LABELS", "TRANSLATION_ROLE", "dictionary_translations", "get_ai_service", "get_translator",
    "make_translate_button", "request_cancel", "run_translation", "run_with_progress", "save_translation",
    "set_ai_service", "set_translator", "translate_automatically", "translate_missing", "translation_item",
    "translation_running",
    "translation_tooltip",
    "update_translate_button", "usage_status", "warn_if_usage_high",
]
