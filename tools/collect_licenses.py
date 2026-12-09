"""exe にまとめた版に、同梱するライブラリのライセンス文書を入れる（Dev #1）。``tools/build_exe.py`` が呼ぶ。

``<アプリのフォルダ>/licenses/`` に、次を置く。

- 実際にまとめたライブラリ（Nuitka の記録 ``report.xml`` のモジュールから求める）の、ライセンス・著作権の文書
- Python 本体の文書（一緒に入る OpenSSL・libffi・Microsoft のランタイムなどの条件を含む）
- Qt / PySide6 の LGPL-3.0 と GPL-3.0 の本文（``tools/licenses/``。PySide6 のパッケージには入っていない）
- 一覧と、Qt のソースの入手先などの案内（``THIRD_PARTY_NOTICES.txt``）

文書のないライブラリがあれば止める（入れ忘れたまま配らないため）。
"""

from __future__ import annotations

import re
import shutil
import sys
import xml.etree.ElementTree as ET
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Iterable, List, Optional, Set

LICENSES_DIR_NAME = "licenses"
NOTICE_NAME = "THIRD_PARTY_NOTICES.txt"
GNU_TEXTS_DIR = Path(__file__).resolve().parent / "licenses"
GNU_TEXTS = ("LGPL-3.0.txt", "GPL-3.0.txt")
# LGPL-3.0 で使う Qt の部品（名前は、小文字で - と _ をそろえたもの）。本文は GNU_TEXTS を入れる
QT_DISTRIBUTIONS = ("pyside6_essentials", "shiboken6")
_HOME_LABELS = ("homepage", "home", "home-page", "source", "source code", "repository", "code", "github")
_LICENSE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)", re.IGNORECASE)

_NOTICE_HEAD = """\
LoRA-TagHelper に同梱している、ほかの作者のソフトウェア
Third-party software included in LoRA-TagHelper

各ソフトウェアの著作権はそれぞれの作者にあり、それぞれのライセンスに従います。本文は、このフォルダの中にあります。
Each component belongs to its authors and is under its own license. The texts are in this folder.

Qt / PySide6
  このアプリは、Qt と Qt for Python（PySide6、shiboken6）を LGPL-3.0 で使っています。DLL は別のファイルなので、
  差し替えられます。本文は Qt/LGPL-3.0.txt と Qt/GPL-3.0.txt です。
  This application uses Qt and Qt for Python (PySide6, shiboken6) under the LGPL-3.0. Their libraries are
  separate files, so you may replace them. See Qt/LGPL-3.0.txt and Qt/GPL-3.0.txt.
  Source / ソース: https://download.qt.io/official_releases/qt/
                   https://download.qt.io/official_releases/QtForPython/
  Qt が使うソフトウェア / third-party code in Qt: https://doc.qt.io/qt-6/licenses-used-in-qt.html

certifi（MPL-2.0）のソース / source: https://github.com/certifi/python-certifi
"""


def report_module_names(report: Path) -> Set[str]:
    """Nuitka の記録にある、まとめたモジュールの一番上の名前。"""
    return {module.get("name", "").split(".")[0] for module in ET.parse(report).getroot().iter("module")} - {""}


def distributions_of(module_names: Iterable[str]) -> List[metadata.Distribution]:
    """モジュールを持つパッケージ（標準ライブラリとアプリのモジュールは、パッケージではないので含まれない）。"""
    packages = metadata.packages_distributions()
    names = sorted({name for module in module_names for name in packages.get(module, [])}, key=str.lower)
    return [metadata.distribution(name) for name in names]


def license_files(distribution) -> List[PurePosixPath]:
    """パッケージの情報のフォルダにある、ライセンス・著作権の文書。"""
    files = [PurePosixPath(str(file)) for file in distribution.files or []]
    return [file for file in files if file.parts[0].endswith(".dist-info") and _LICENSE_FILE.search(str(file))]


def license_name(distribution) -> str:
    information = distribution.metadata
    name = information.get("License-Expression")
    if not name:
        name = "; ".join(item.split("::")[-1].strip() for item in information.get_all("Classifier") or []
                         if item.startswith("License"))
    return name or (information.get("License") or "").strip().split("\n")[0] or "?"


def _home_page(distribution) -> str:
    """配布元のページ。Project-URL は寄付や変更履歴のこともあるので、名前で選ぶ。"""
    information = distribution.metadata
    urls = {}
    for entry in information.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        urls.setdefault(label.strip().lower(), url.strip())
    for label in _HOME_LABELS:
        if label in urls:
            return urls[label]
    return information.get("Home-page") or next(iter(urls.values()), "")


def collect(folder: Path, distributions: Iterable, python_license: Optional[Path] = None,
            python_version: Optional[str] = None) -> Path:
    """folder の下に ``licenses/`` を作って、そのパスを返す。"""
    python_license = python_license or Path(sys.base_prefix) / "LICENSE.txt"
    python_version = python_version or ".".join(str(part) for part in sys.version_info[:3])
    target = Path(folder) / LICENSES_DIR_NAME
    if target.exists():
        shutil.rmtree(target)
    lines = [_NOTICE_HEAD, f"Python {python_version} — PSF-2.0 — https://www.python.org/"]
    _copy(python_license, target / "Python" / "LICENSE.txt")
    for name in GNU_TEXTS:
        _copy(GNU_TEXTS_DIR / name, target / "Qt" / name)
    missing = []
    for distribution in distributions:
        name, version = distribution.metadata["Name"], distribution.version
        lines.append(f"{name} {version} — {license_name(distribution)} — {_home_page(distribution)}")
        if name.lower().replace("-", "_") in QT_DISTRIBUTIONS:
            continue
        files = license_files(distribution)
        if not files:
            missing.append(name)
        for file in files:      # フォルダ名に版を付けない（更新のたびに、空のフォルダが残らないように）
            parts = [part for part in file.parts[1:] if part != "licenses"]
            _copy(Path(distribution.locate_file(str(file))), target.joinpath(name, *parts))
    if missing:
        raise SystemExit(f"No license text for: {', '.join(missing)}. Add it before distributing.")
    (target / NOTICE_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
