#!/usr/bin/env python3
"""アプリをフォルダ形式の exe にまとめる（Dev #1）。Windows 用。

使い方（ビルド用の仮想環境で実行する）::

    py -3.13 -m venv .venv-build
    .venv-build\\Scripts\\python.exe -m pip install -r requirements-build.txt
    .venv-build\\Scripts\\python.exe tools\\build_exe.py nuitka

できるもの: ``build/<方式>/LoRA-TagHelper/LoRA-TagHelper.exe``。

- 配る方式は ``nuitka``。``pyinstaller`` は、比べるために残してある。
- 同梱するファイルは ``core/app_paths.py`` の ``BUNDLED_FILES``。
- 配る方式（nuitka）では、同梱するライブラリのライセンス文書を ``licenses/`` に入れる（``tools/collect_licenses.py``）。
- ``--zip`` を付けると、リリースに添付する ``LoRA-TagHelper-v<版>-windows-x64.zip`` も作る。アプリ内の更新は、
  この名前の添付ファイルを使う（``core/updater.py`` の ``exe_asset_name``）。
- exe は設定・履歴を自分のフォルダに保存する。出力先にそれがあるときは、消さないように中止する。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.app_paths import BUNDLED_FILES  # noqa: E402
from core.updater import (  # noqa: E402
    APP_NAME, EXE_NAME, VERSION_FILE, exe_asset_name, is_protected, list_files, write_file_list,
)
from core.version import __version__  # noqa: E402
from tools import collect_licenses  # noqa: E402
from ui.app_icon import ICON_NAME  # noqa: E402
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
        f"--windows-icon-from-ico={ROOT_DIR / ICON_NAME}",
        # keyring は、使える保存先を実行のときに探して読み込む
        "--include-package=keyring.backends",
        "--include-distribution-metadata=keyring",
        "--assume-yes-for-downloads",
        f"--output-dir={work_dir}",
        f"--output-filename={EXE_NAME}",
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


def add_update_files(folder: Path, version: str = __version__) -> None:
    """アプリ内の更新が使うファイルを足す: 版（ZIP の確認）と、入れたファイルの一覧（次の更新で、なくなったものを消す）。"""
    (folder / VERSION_FILE).write_text(version + "\n", encoding="utf-8")
    write_file_list(folder, [name for name in list_files(folder) if not is_protected(name)], version)


def make_release_zip(folder: Path, destination: Path, version: str = __version__) -> Path:
    """folder を、リリースに添付する ZIP（一番上は APP_NAME のフォルダ）にして destination の下に作る。"""
    target = destination / exe_asset_name(version)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in list_files(folder):
            archive.write(folder / name, f"{APP_NAME}/{name}")
    return target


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
    if method == "nuitka":      # pyinstaller の版は、比べるためのもので配らない
        modules = collect_licenses.report_module_names(work_dir / "report.xml")
        collect_licenses.collect(target, collect_licenses.distributions_of(modules))
    add_update_files(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the folder-style exe of LoRA-TagHelper.")
    parser.add_argument("method", choices=("nuitka", "pyinstaller"))
    parser.add_argument("--zip", action="store_true", help="also make the zip to attach to a release")
    args = parser.parse_args()
    folder = build(args.method)
    print(f"Built: {folder / EXE_NAME}")
    if args.zip:
        print(f"Zip: {make_release_zip(folder, folder.parent)}")


if __name__ == "__main__":
    main()
