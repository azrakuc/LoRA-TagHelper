"""アプリが使うフォルダを決める（Dev #2・#3）。利用者のファイルと同梱ファイルの場所は、ここだけで決める。

ソースから動かすときは、どちらもアプリのフォルダ。exe にまとめたときは次のようになる。

- PyInstaller のフォルダ形式: 利用者のファイルは exe のフォルダ、同梱ファイルは ``sys._MEIPASS``（``_internal/``）
- Nuitka のフォルダ形式: モジュールの場所が exe のフォルダの中になるので、ソースと同じ求め方で exe のフォルダになる
"""

import logging
import sys
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

_SOURCE_ROOT = Path(__file__).resolve().parent.parent

# exe にまとめるときに同梱するファイル（アプリは書き換えない）。増やしたら、ここに足す
BUNDLED_FILES = (
    "LICENSE",
    "locales/en.json",
    "locales/ja.json",
    "ui/icons/app.ico",
    "ui/icons/check.svg",
    "ui/icons/partial.svg",
)


def is_packaged() -> bool:
    """exe にまとめた版で動いているか（Nuitka は ``__compiled__``、PyInstaller は ``sys.frozen``）。"""
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def data_dir() -> Path:
    """利用者のファイル（設定・履歴・``output/`` など）を置くフォルダ。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _SOURCE_ROOT


def resource_dir() -> Path:
    """同梱ファイルを読むフォルダ。"""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else _SOURCE_ROOT


def log_missing_resources() -> List[str]:
    """同梱ファイルのうち見つからないものをログに出し、その一覧を返す（まとめるときの入れ忘れに気づくため）。"""
    folder = resource_dir()
    missing = [name for name in BUNDLED_FILES if not (folder / name).is_file()]
    for name in missing:
        logger.warning("同梱ファイルが見つかりません: %s", folder / name)
    return missing
