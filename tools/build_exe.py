#!/usr/bin/env python3
"""アプリをフォルダ形式の exe にまとめる（Dev #1）。Windows 用。

使い方（ビルド用の仮想環境で実行する）::

    py -3.13 -m venv .venv-build
    .venv-build\\Scripts\\python.exe -m pip install -r requirements-build.txt
    .venv-build\\Scripts\\python.exe tools\\build_exe.py nuitka

できるもの: ``build/<方式>/LoRA-TagHelper/LoRA-TagHelper.exe``。

- 配る方式は ``nuitka``。``pyinstaller`` は、比べるために残してある。
- 同梱するファイルは ``core/app_paths.py`` の ``BUNDLED_FILES``。
- exe は設定・履歴を自分のフォルダに保存する。出力先にそれがあるときは、消さないように中止する。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.app_paths import BUNDLED_FILES  # noqa: E402

APP_NAME = "LoRA-TagHelper"
ENTRY_SCRIPT = ROOT_DIR / "lora-taghelper.py"
BUILD_DIR = ROOT_DIR / "build"
# Nuitka で、C に変換せずにバイトコードのまま入れるもの。AI のライブラリは大きく（変換するファイルの大半）、
# C にするとコンパイルに時間がかかり、google.genai.types ではコンパイラのメモリが足りなくなる。
# 通信が中心なので、C にしても速くならない
BYTECODE_PACKAGES = ("google.genai", "openai")
# 出力先にこれがあれば、そこで動かした利用者のファイルなので、作り直さない
USER_FILES = ("config.json", "history.json", "output")


def nuitka_command(entry: Path, work_dir: Path) -> List[str]:
    import PySide6

    qt_translations = Path(PySide6.__file__).resolve().parent / "translations"
    command = [
        sys.executable, "-m", "nuitka",
        "--mode=standalone",
        "--enable-plugin=pyside6",
        # 標準のボタンやダイアログの日本語に、Qt の翻訳が要る（Nuitka は自動では入れない）
        f"--include-data-files={qt_translations / 'qtbase_*.qm'}=PySide6/translations/",
        "--windows-console-mode=disable",
        # keyring は、使える保存先を実行のときに探して読み込む
        "--include-package=keyring.backends",
        "--include-distribution-metadata=keyring",
        "--assume-yes-for-downloads",
        f"--output-dir={work_dir}",
        f"--output-filename={APP_NAME}.exe",
        f"--report={work_dir / 'report.xml'}",
    ]
    command += [f"--noinclude-custom-mode={name}:bytecode" for name in BYTECODE_PACKAGES]
    command += [f"--include-data-files={ROOT_DIR / name}={name}" for name in BUNDLED_FILES]
    return command + [str(entry)]


def pyinstaller_command(entry: Path, work_dir: Path) -> List[str]:
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--windowed",
        f"--name={APP_NAME}",
        f"--paths={ROOT_DIR}",
        f"--distpath={work_dir / 'dist'}",
        f"--workpath={work_dir / 'temp'}",
        f"--specpath={work_dir}",
        "--collect-submodules=keyring.backends",
        "--copy-metadata=keyring",
    ]
    command += [f"--add-data={ROOT_DIR / name};{Path(name).parent.as_posix()}" for name in BUNDLED_FILES]
    return command + [str(entry)]


def remove_unused_translations(folder: Path) -> None:
    """Qt の翻訳は ``qtbase_*.qm`` だけ残す（``tools/trim_qt.py`` と同じ考え）。"""
    for path in folder.rglob("*.qm"):
        if path.parent.name == "translations" and not path.name.startswith("qtbase_"):
            path.unlink()


def build(method: str, entry: Path = ENTRY_SCRIPT, target: Optional[Path] = None) -> Path:
    """``entry`` をまとめて、できたフォルダを返す。"""
    target = target or BUILD_DIR / method / APP_NAME
    used = [name for name in USER_FILES if (target / name).exists()]
    if used:
        raise SystemExit(f"{target} has user files ({', '.join(used)}). Move them away before building.")
    work_dir = BUILD_DIR / method / "work" / target.name
    if method == "nuitka":
        command, made = nuitka_command(entry, work_dir), work_dir / f"{entry.stem}.dist"
    else:
        command, made = pyinstaller_command(entry, work_dir), work_dir / "dist" / APP_NAME
    work_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, cwd=ROOT_DIR, check=True)
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(made), str(target))
    remove_unused_translations(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the folder-style exe of LoRA-TagHelper.")
    parser.add_argument("method", choices=("nuitka", "pyinstaller"))
    folder = build(parser.parse_args().method)
    print(f"Built: {folder / (APP_NAME + '.exe')}")


if __name__ == "__main__":
    main()
