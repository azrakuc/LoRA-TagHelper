#!/usr/bin/env python3
"""``.venv`` の PySide6 から、このアプリが使わない Qt のファイルを消して軽くする（Issue #42、v0.14.6）。

``setup.bat`` とアプリ内の更新（``tools/apply_update.py``）が、``pip install`` のあとに実行する。

- 消すものは ``TRIM_PATTERNS`` に明示する（「残すもの」は決めない）。一覧にないファイルは消さないので、
  PySide6 の版が上がって知らないファイルが増えても、必要なファイルを消すおそれが小さい。
- 何度実行しても同じ結果になる（もう消えているものは飛ばす）。
- 消したときの PySide6-Essentials の版と、消す一覧の版（``TRIM_LIST_VERSION``）を ``.venv`` の中の
  ``lora_taghelper_trim.json`` に記録する。どちらも同じなら、何もしないですぐ終わる。PySide6 を入れ直す
  （版を上げる）と元のファイルが戻るので、版が変わったら消し直す。
- 失敗しても、セットアップや更新は止めない（消さなくてもアプリは動く）。終了コードはいつも 0。
- 表示は英語（``setup.bat`` のほかの表示と同じ。``tr`` は通さない）。

段階 1（このファイル）: 使わないことが確実なもの。Qt Quick・QML、Designer、開発用のツールとデータ、
``qtbase_*.qm`` 以外の翻訳。QML でしか使わない部品（Lottie、QML のデバッガのプラグイン）も含める。
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.metadata
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# 消す一覧を変えたら上げる（記録と違えば、消し直す）
TRIM_LIST_VERSION = 1
RECORD_NAME = "lora_taghelper_trim.json"
DISTRIBUTION = "PySide6-Essentials"

# PySide6 のフォルダからの相対パス（/ 区切り、大文字・小文字は区別しない）。
# 末尾が / のものはフォルダごと消す。それ以外は、そのフォルダの直下のファイルの名前に合わせる（* が使える）。
TRIM_PATTERNS: Tuple[str, ...] = (
    # Qt Quick・QML（このアプリは Qt Widgets だけを使う）
    "Qt6Qml*.dll", "Qt6Quick*.dll", "Qt6Labs*.dll", "Qt6Lottie*.dll",
    "QtQml*.pyd", "QtQuick*.pyd", "QtLabs*.pyd",
    "pyside6qml.abi3.dll", "pyside6qml.abi3.lib",
    "qml/", "qml*.exe", "svgtoqml.exe",
    "plugins/qmltooling/",                                  # QML のデバッガ（Qt6Qml を使う）
    "plugins/vectorimageformats/qlottievectorimage.dll",    # Lottie（Qt6Quick を使う）
    # Designer
    "Qt6Designer*.dll", "QtDesigner.pyd", "designer.exe", "plugins/designer/",
    # 開発用のツール
    "assistant.exe", "linguist.exe", "lupdate.exe", "lrelease.exe", "uic.exe", "rcc.exe",
    # 開発用のデータ
    "metatypes/", "include/", "typesystems/", "glue/",
    # 翻訳: qtbase_*.qm（標準のボタンなどの訳。ui/i18n_setup.py が読む）以外
    "translations/!qtbase_*.qm",
)

# 消してはいけないもの（一覧の書き間違いをテストで見つけるため）。アプリと、テストで使う部品
REQUIRED_FILES: Tuple[str, ...] = (
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Svg.dll", "Qt6Network.dll", "Qt6Test.dll",
    "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtSvg.pyd", "QtTest.pyd",
    "pyside6.abi3.dll", "__init__.py", "_config.py",
    "plugins/platforms/qwindows.dll", "plugins/platforms/qoffscreen.dll",
    "plugins/imageformats/qjpeg.dll", "plugins/imageformats/qwebp.dll", "plugins/imageformats/qgif.dll",
    "plugins/imageformats/qsvg.dll", "plugins/iconengines/qsvgicon.dll", "plugins/styles/qmodernwindowsstyle.dll",
    "translations/qtbase_ja.qm", "translations/qtbase_en.qm",
    "QtCore.pyi", "QtQml.pyi",                              # 型補完の .pyi は残す
)


def matches(relative: str, pattern: str) -> bool:
    """relative（PySide6 のフォルダからのパス、/ 区切り）が pattern で消すものか。"""
    relative, pattern = relative.lower(), pattern.lower()
    if pattern.endswith("/"):
        return relative == pattern[:-1] or relative.startswith(pattern)
    folder, _, name = pattern.rpartition("/")
    rel_folder, _, rel_name = relative.rpartition("/")
    if folder != rel_folder:
        return False
    if name.startswith("!"):           # 「この形以外」（翻訳のフォルダの、qtbase 以外）
        return not fnmatch.fnmatchcase(rel_name, name[1:])
    return fnmatch.fnmatchcase(rel_name, name)


def is_trimmed(relative: str, patterns: Iterable[str] = TRIM_PATTERNS) -> bool:
    return any(matches(relative, pattern) for pattern in patterns)


def find_targets(package_dir: Path, patterns: Iterable[str] = TRIM_PATTERNS) -> List[Path]:
    """消すファイルとフォルダ（フォルダの中身は数えない）を返す。"""
    package_dir = Path(package_dir)
    patterns = tuple(patterns)
    targets: List[Path] = []
    for root, dirs, files in os.walk(package_dir):
        root_path = Path(root)
        for name in list(dirs):
            relative = (root_path / name).relative_to(package_dir).as_posix().lower()
            # フォルダは、/ で終わる形（フォルダごと消す）とだけ比べる（ファイルの形と比べると、
            # 「qtbase 以外」の形で translations のフォルダそのものが消える）
            if any(pattern.endswith("/") and relative == pattern[:-1].lower() for pattern in patterns):
                targets.append(root_path / name)
                dirs.remove(name)               # 中は見ない（フォルダごと消す）
        for name in files:
            relative = (root_path / name).relative_to(package_dir).as_posix()
            if is_trimmed(relative, patterns):
                targets.append(root_path / name)
    return sorted(targets)


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def trim(package_dir: Path, patterns: Iterable[str] = TRIM_PATTERNS) -> Tuple[int, int, List[str]]:
    """消す。(消した数, 消した量（バイト）, 消せなかったものと理由) を返す。"""
    removed, freed, errors = 0, 0, []
    for target in find_targets(package_dir, patterns):
        try:
            size = _size(target)
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as error:
            errors.append(f"{target.name}: {error}")
            continue
        removed += 1
        freed += size
    return removed, freed, errors


# ================================================================ 記録
def read_record(path: Path) -> Optional[Dict[str, object]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_record(path: Path, pyside_version: str) -> None:
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"pyside6_essentials": pyside_version, "trim_list_version": TRIM_LIST_VERSION},
                                    indent=1), encoding="utf-8")
    temporary.replace(path)


def already_trimmed(record_path: Path, pyside_version: str) -> bool:
    """前回、同じ PySide6 の版と同じ一覧で消したか（それなら何もしない）。"""
    record = read_record(record_path)
    return bool(record) and record.get("pyside6_essentials") == pyside_version \
        and record.get("trim_list_version") == TRIM_LIST_VERSION


def run(package_dir: Path, record_path: Path, pyside_version: str, force: bool = False) -> str:
    """記録を見て、必要なら消す。表示する一行を返す。"""
    if not force and already_trimmed(record_path, pyside_version):
        return "Unused Qt files were already removed."
    removed, freed, errors = trim(package_dir)
    if errors:   # 消せなかったものがあれば、記録しない（次に消し直す）
        return (f"Removed {removed} unused Qt files ({freed / 1_000_000:.1f} MB). "
                f"Could not remove {len(errors)} (the app still works): " + "; ".join(errors[:3]))
    write_record(record_path, pyside_version)
    return f"Removed {removed} unused Qt files ({freed / 1_000_000:.1f} MB)."


def locate() -> Tuple[Optional[Path], Optional[str]]:
    """今の Python（.venv）の PySide6 のフォルダと、PySide6-Essentials の版（Qt は読み込まない）。"""
    spec = importlib.util.find_spec("PySide6")
    if spec is None or not spec.origin:
        return None, None
    try:
        version = importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return Path(spec.origin).parent, None
    return Path(spec.origin).parent, version


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="記録があっても、消し直す")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # setup.bat は UTF-8（chcp 65001）で表示する
    except (AttributeError, ValueError):
        pass
    try:
        package_dir, version = locate()
        if package_dir is None or version is None:
            print(f"{DISTRIBUTION} is not installed, so no Qt files were removed.")
            return 0
        print(run(package_dir, Path(sys.prefix) / RECORD_NAME, version, force=args.force))
    except Exception as error:   # 消せなくてもアプリは動くので、セットアップは止めない
        print(f"Could not remove unused Qt files (the app still works): {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
