"""アプリのアイコン。ウィンドウとタスクバーに付ける（exe のファイルのアイコンは ``tools/build_exe.py``）。"""

import ctypes
from pathlib import Path

from PySide6.QtGui import QIcon

from core.app_paths import is_packaged, resource_dir

ICON_NAME = "ui/icons/app.ico"
APP_USER_MODEL_ID = "azrakuc.LoRA-TagHelper"


def icon_path() -> Path:
    return resource_dir() / ICON_NAME


def apply_app_icon(app) -> None:
    """全部のウィンドウにアイコンを付ける。ウィンドウを作る前に呼ぶ。"""
    # ソースから動かすと、Windows のタスクバーは python の仲間としてまとめるので、別のアプリとして知らせる。
    # exe の版は exe がアイコンを持つので、要らない
    shell32 = getattr(getattr(ctypes, "windll", None), "shell32", None)    # Windows 以外にはない
    if shell32 is not None and not is_packaged():
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    app.setWindowIcon(QIcon(str(icon_path())))


__all__ = ["APP_USER_MODEL_ID", "ICON_NAME", "apply_app_icon", "icon_path"]
