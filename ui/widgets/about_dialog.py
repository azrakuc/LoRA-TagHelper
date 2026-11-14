"""「ヘルプ → LoRA-TagHelper について」の画面。著作権表示とライセンス、使っているライブラリを表示する。"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout,
)

from ui.style import LABEL_HINT, LABEL_SECTION_TITLE, set_label_role

APP_NAME = "LoRA-TagHelper"
APP_DESCRIPTION = "LoRA 学習用画像のキャプション（.txt）のタグを整理・クレンジングするツール"
COPYRIGHT = "Copyright (c) 2026 azrakuc"
LICENSE_NAME = "MIT License"
REPOSITORY_URL = "https://github.com/azrakuc/LoRA-TagHelper"
LICENSE_PATH = Path(__file__).resolve().parent.parent.parent / "LICENSE"

# (名前, ライセンス, 用途)。requirements.txt と合わせる
THIRD_PARTY = [
    ("PySide6 (Qt for Python)", "LGPL-3.0", "画面"),
    ("Pillow", "MIT-CMU", "AIタグ補完で送る画像の縮小"),
    ("google-genai", "Apache-2.0", "AIタグ補完（Gemini）"),
    ("openai", "Apache-2.0", "AIタグ補完（OpenAI 互換）"),
    ("pydantic", "MIT", "AIタグ補完の設定と応答の検証"),
    ("rapidfuzz", "MIT", "AIタグ補完で辞書から近いタグを探す"),
    ("keyring", "MIT", "APIキーの保存"),
]


def license_text() -> str:
    """リポジトリ直下の LICENSE の本文。読めなければ、著作権表示とライセンス名だけを返す。"""
    try:
        return LICENSE_PATH.read_text(encoding="utf-8")
    except OSError:
        return f"{LICENSE_NAME}\n\n{COPYRIGHT}\n\n全文: {REPOSITORY_URL}/blob/main/LICENSE\n"


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} について")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        title = QLabel(APP_NAME)
        set_label_role(title, LABEL_SECTION_TITLE)
        layout.addWidget(title)

        description = QLabel(APP_DESCRIPTION)
        description.setWordWrap(True)
        layout.addWidget(description)

        self.copyright_label = QLabel(f"{COPYRIGHT}<br>{LICENSE_NAME} で公開しています。")
        layout.addWidget(self.copyright_label)

        link = QLabel(f'<a href="{REPOSITORY_URL}">{REPOSITORY_URL}</a>')
        link.setTextFormat(Qt.RichText)
        link.setOpenExternalLinks(True)
        layout.addWidget(link)

        tabs = QTabWidget()
        self.license_view = QPlainTextEdit(license_text())
        self.license_view.setReadOnly(True)
        tabs.addTab(self.license_view, "ライセンス")

        rows = "\n".join(f"{name}  —  {lic}（{use}）" for name, lic, use in THIRD_PARTY)
        self.third_party_view = QPlainTextEdit(
            "このアプリは次のライブラリを使っています。各ライブラリの著作権は、それぞれの作者にあります。\n\n" + rows
        )
        self.third_party_view.setReadOnly(True)
        tabs.addTab(self.third_party_view, "使用ライブラリ")
        layout.addWidget(tabs, 1)

        note = QLabel("Qt のライセンスは「ヘルプ → Qt について」で確認できます。")
        set_label_role(note, LABEL_HINT)
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


__all__ = ["AboutDialog", "APP_NAME", "COPYRIGHT", "LICENSE_NAME", "REPOSITORY_URL", "license_text"]
