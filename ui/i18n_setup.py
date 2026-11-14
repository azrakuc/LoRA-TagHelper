"""起動時に表示言語を決め、アプリの翻訳と Qt 自体の翻訳を読み込む（Issue #15）。"""

import logging

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

from core.i18n import resolve_language, set_language

logger = logging.getLogger(__name__)


def install_translations(app: QApplication, setting: str) -> str:
    """設定値（auto / ja / en …）から言語を決めて翻訳を読み込み、実際に使う言語を返す。

    ウィンドウを作る前に呼ぶこと（作ったあとの部品の文言は変わらない）。
    """
    language = set_language(resolve_language(setting, QLocale.system().name()))

    # 標準ボタン（保存・キャンセル・閉じる など）や標準ダイアログの文言は Qt 自体の翻訳で変わる
    translator = QTranslator(app)
    translations_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{language}", translations_dir):
        app.installTranslator(translator)
    else:
        logger.info("Qt の翻訳 qtbase_%s が見つかりませんでした (%s)", language, translations_dir)
    QLocale.setDefault(QLocale(language))
    return language


__all__ = ["install_translations"]
