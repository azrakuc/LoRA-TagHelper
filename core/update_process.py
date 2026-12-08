"""アプリを閉じたあとの入れ替えで使うもの（ソース版の ``tools/apply_update.py`` と、exe の版の ``ui/update_apply.py``）。

標準ライブラリだけを使い、Qt に依存しない。
"""

from __future__ import annotations

import json
import locale
import os
import time
from datetime import datetime
from pathlib import Path

from .i18n import resolve_language, set_language

WAIT_FOR_APP_SECONDS = 120


class UpdateLog:
    """窓と update.log の両方に書く。"""

    def __init__(self, path: Path):
        self.path = path

    def __call__(self, message: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
        print(message, flush=True)
        try:
            with open(self.path, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError:
            pass   # ログを書けなくても、更新は続ける（窓には出ている）


def wait_for_process(pid: int, timeout: float = WAIT_FOR_APP_SECONDS) -> bool:
    """pid のプロセスが終わるのを待つ。終わったら True（時間切れは False）。"""
    if pid <= 0:
        return True
    if os.name == "nt":
        import ctypes
        synchronize, wait_timeout = 0x00100000, 0x00000102
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return True     # 開けない = もう終わっている
        try:
            return kernel32.WaitForSingleObject(handle, int(timeout * 1000)) != wait_timeout
        finally:
            kernel32.CloseHandle(handle)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def use_app_language(app_dir: Path) -> None:
    """アプリの設定（表示言語）と同じ言語で表示する。読めなければ OS の言語に合わせる。"""
    try:   # 設定ファイルは読むだけにする（ConfigManager は、ないと作るので使わない）
        settings = json.loads((app_dir / "config.json").read_text(encoding="utf-8")).get("ui_settings")
        setting = str(settings.get("language") or "auto") if isinstance(settings, dict) else "auto"
    except (OSError, ValueError, AttributeError):
        setting = "auto"
    system_locale = (locale.getlocale()[0] or "") if hasattr(locale, "getlocale") else ""
    set_language(resolve_language(setting, system_locale))


__all__ = ["UpdateLog", "WAIT_FOR_APP_SECONDS", "use_app_language", "wait_for_process"]
