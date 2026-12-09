"""「ヘルプ → LoRA-TagHelper について」の画面。バージョン、著作権表示とライセンス、使っているライブラリを表示する。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout,
)

from core.app_paths import is_packaged, resource_dir
from core.i18n import N_, tr
from core.version import __version__
from ui.style import LABEL_HINT, LABEL_SECTION_TITLE, set_label_role

APP_NAME = "LoRA-TagHelper"
APP_DESCRIPTION = N_("LoRA 学習用画像のキャプション（.txt）のタグを整理・クレンジングするツール")
COPYRIGHT = "Copyright (c) 2026 azrakuc"
LICENSE_NAME = "MIT License"
REPOSITORY_URL = "https://github.com/azrakuc/LoRA-TagHelper"
LICENSE_PATH = resource_dir() / "LICENSE"

# (名前, ライセンス, 用途)。requirements.txt と合わせる
THIRD_PARTY = [
    ("PySide6-Essentials (Qt for Python)", "LGPL-3.0", N_("画面")),
    ("Pillow", "MIT-CMU", N_("AIタグ補完で送る画像の縮小")),
    ("google-genai", "Apache-2.0", N_("AIタグ補完（Gemini）")),
    ("openai", "Apache-2.0", N_("AIタグ補完（OpenAI 互換）")),
    ("pydantic", "MIT", N_("AIタグ補完の設定と応答の検証")),
    ("rapidfuzz", "MIT", N_("AIタグ補完で辞書から近いタグを探す")),
    ("keyring", "MIT", N_("APIキーの保存")),
]


def license_text() -> str:
    """同梱の LICENSE の本文。読めなければ、著作権表示とライセンス名だけを返す。"""
    try:
        return LICENSE_PATH.read_text(encoding="utf-8")
    except OSError:
        return (f"{LICENSE_NAME}\n\n{COPYRIGHT}\n\n"
                + tr("全文: {url}", url=f"{REPOSITORY_URL}/blob/main/LICENSE") + "\n")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("{app} について", app=APP_NAME))
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        title = QLabel(APP_NAME)
        set_label_role(title, LABEL_SECTION_TITLE)
        layout.addWidget(title)

        self.version_label = QLabel(tr("バージョン {version}", version=__version__))
        layout.addWidget(self.version_label)

        description = QLabel(tr(APP_DESCRIPTION))
        description.setWordWrap(True)
        layout.addWidget(description)

        self.copyright_label = QLabel(f"{COPYRIGHT}<br>" + tr("{license} で公開しています。", license=LICENSE_NAME))
        layout.addWidget(self.copyright_label)

        link = QLabel(f'<a href="{REPOSITORY_URL}">{REPOSITORY_URL}</a>')
        link.setTextFormat(Qt.RichText)
        link.setOpenExternalLinks(True)
        layout.addWidget(link)

        tabs = QTabWidget()
        self.license_view = QPlainTextEdit(license_text())
        self.license_view.setReadOnly(True)
        tabs.addTab(self.license_view, tr("ライセンス"))

        rows = "\n".join(
            tr("{name}  —  {license}（{use}）", name=name, license=lic, use=tr(use))
            for name, lic, use in THIRD_PARTY
        )
        text = (tr("このアプリは次のライブラリを使っています。各ライブラリの著作権は、それぞれの作者にあります。")
                + "\n\n" + rows)
        if is_packaged():   # exe の版はライブラリを同梱するので、文書の場所を知らせる
            text += "\n\n" + tr("同梱しているソフトウェアのライセンス文書は、アプリのフォルダの {folder} にあります。",
                               folder="licenses")
        self.third_party_view = QPlainTextEdit(text)
        self.third_party_view.setReadOnly(True)
        tabs.addTab(self.third_party_view, tr("使用ライブラリ"))
        layout.addWidget(tabs, 1)

        note = QLabel(tr("Qt のライセンスは「ヘルプ → Qt について」で確認できます。"))
        set_label_role(note, LABEL_HINT)
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


__all__ = ["AboutDialog", "APP_NAME", "COPYRIGHT", "LICENSE_NAME", "REPOSITORY_URL", "license_text"]
