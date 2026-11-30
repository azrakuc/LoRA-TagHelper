#!/usr/bin/env python3
"""アプリの更新の入れ替え（v0.14.5）。アプリが、更新をダウンロードしたあとに別のプロセスとして起動する。

手順（``docs`` の計画と ``core/updater.py`` を参照）:

1. アプリ（--wait-pid）が終わるのを待つ。
2. 展開した新しい版（--new-root）のファイルで、アプリのフォルダ（--app-dir）を入れ替える。
   上書き・削除の前のファイルは ``update_backups/v<今の版>/`` に残す。途中で失敗したら元に戻す。
3. ``setup.bat`` と同じく、必要なライブラリを入れ直す（``pip install -r requirements.txt``）。
4. 成功したらアプリを起動し直す（--no-restart で起動しない）。作業用フォルダ（--work-dir）は消す。

経過は、窓と ``update.log``（アプリのフォルダ）に書く。失敗したら、窓を閉じる前に Enter を待つ。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from core.i18n import resolve_language, set_language, tr  # noqa: E402
from core.updater import LOG_NAME, UpdateError, apply_update  # noqa: E402

WAIT_FOR_APP_SECONDS = 120


class _Log:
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


def install_requirements(app_dir: Path, log: _Log) -> bool:
    """setup.bat と同じく、requirements.txt のライブラリを入れる。成功したら True。"""
    command = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "-r", str(app_dir / "requirements.txt")]
    log(tr("必要なライブラリを入れています…"))
    try:
        result = subprocess.run(command, cwd=app_dir)
    except OSError as error:
        log(tr("ライブラリを入れられませんでした: {error}", error=error))
        return False
    return result.returncode == 0


def trim_unused_qt(app_dir: Path, log: _Log) -> None:
    """setup.bat と同じく、使わない Qt のファイルを消す（#42）。入れ替えたあとの新しい版のスクリプトを使う。

    消せなくてもアプリは動くので、失敗しても更新は止めない。
    """
    script = app_dir / "tools" / "trim_qt.py"
    if not script.is_file():
        return
    try:
        result = subprocess.run([sys.executable, str(script)], cwd=app_dir, capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        log(str(error))
        return
    for line in (result.stdout or "").splitlines():
        if line.strip():
            log(line.strip())


def restart_app(app_dir: Path) -> None:
    if os.name == "nt":
        subprocess.Popen(["cmd", "/c", "start", "", str(app_dir / "start.bat")], cwd=app_dir)
    else:
        subprocess.Popen([sys.executable, str(app_dir / "lora-taghelper.py")], cwd=app_dir)


def use_app_language(app_dir: Path) -> None:
    """アプリの設定（表示言語）と同じ言語で表示する。読めなければ OS の言語に合わせる。"""
    import json
    import locale
    try:   # 設定ファイルは読むだけにする（ConfigManager は、ないと作るので使わない）
        settings = json.loads((app_dir / "config.json").read_text(encoding="utf-8")).get("ui_settings")
        setting = str(settings.get("language") or "auto") if isinstance(settings, dict) else "auto"
    except (OSError, ValueError, AttributeError):
        setting = "auto"
    system_locale = (locale.getlocale()[0] or "") if hasattr(locale, "getlocale") else ""
    set_language(resolve_language(setting, system_locale))


def run(args: argparse.Namespace) -> int:
    app_dir = Path(args.app_dir).resolve()
    use_app_language(app_dir)
    log = _Log(app_dir / LOG_NAME)
    log(tr("LoRA-TagHelper を v{old} から v{new} に更新します。", old=args.old_version, new=args.new_version))
    if not wait_for_process(args.wait_pid):
        log(tr("アプリが終わらないので、更新をやめました。アプリを閉じてから、もう一度更新してください。"))
        return 1
    try:
        result = apply_update(Path(args.new_root), app_dir, args.old_version, args.new_version, log=log)
    except UpdateError as error:
        log(str(error))
        return 1
    log(tr("ファイルを入れ替えました（{count} 個）。元のファイルは {backup} にあります。",
           count=len(result.written), backup=result.backup_dir))
    if args.work_dir:
        shutil.rmtree(args.work_dir, ignore_errors=True)
    if not install_requirements(app_dir, log):
        log(tr("ライブラリを入れられませんでした。インターネットの接続を確かめて、setup.bat を実行してください。"))
        return 1
    trim_unused_qt(app_dir, log)
    log(tr("更新が終わりました。"))
    if not args.no_restart:
        restart_app(app_dir)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--app-dir", required=True)
    parser.add_argument("--new-root", required=True, help="展開した新しい版のフォルダ")
    parser.add_argument("--old-version", required=True)
    parser.add_argument("--new-version", required=True)
    parser.add_argument("--wait-pid", type=int, default=0, help="終わるのを待つアプリのプロセス")
    parser.add_argument("--work-dir", default="", help="終わったら消す作業用フォルダ")
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--no-pause", action="store_true", help="失敗しても Enter を待たない（テスト用）")
    args = parser.parse_args(argv)
    try:
        code = run(args)
    except Exception as error:   # 予期しない失敗も、窓を閉じる前に読めるようにする
        print(tr("更新の途中で失敗しました: {error}", error=error), flush=True)
        code = 1
    if code and not args.no_pause:
        try:
            input(tr("Enter キーで閉じます。"))
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
