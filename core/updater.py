"""アプリの更新（v0.14.5）: GitHub の最新のリリースを確かめ、ZIP を取ってきて、アプリのフォルダを入れ替える。

流れ（画面の側は ``ui/update_controller.py``、入れ替えは ``tools/apply_update.py``）:

1. ``fetch_latest_release``: GitHub に、正式なリリースの最新を問い合わせる（下書き・プレリリースは対象外）。
2. ``download``: リリースの ZIP を作業用フォルダへ取ってくる。ソースから動かす版はソースの ZIP、
   exe にまとめた版はリリースの添付ファイル（``exe_asset_name``）。
3. ``extract_release`` / ``extract_exe_release``: ZIP を確かめて展開する（必要なファイル・版・外へ出るパス）。
4. ``apply_update``: アプリを閉じたあと、上書きされるファイルをバックアップしてから、新しいファイルで
   上書きする。前回の更新で書いたファイルの一覧にあって、新しい版にないファイルは消す。

exe の版の入れ替えは、展開した新しい版の exe が行う（``ui/update_apply.py``）。Python がなくても動き、
動いているアプリの exe や DLL を、別の場所の exe から上書きできる（Dev #4）。

利用者のファイル（``config.json``・履歴・辞書・``output/``・``.venv/`` など）は、ZIP に入っていない
（Git で管理していない）ので上書きされない。念のため、``PROTECTED_PATHS`` は書き換えも削除もしない。
GitHub へ送るのは、アプリの名前と版（User-Agent）だけ。標準ライブラリだけを使い、Qt に依存しない。
"""

from __future__ import annotations

import filecmp
import json
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from .i18n import tr
from .version import __version__

REPOSITORY = "azrakuc/LoRA-TagHelper"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
USER_AGENT = f"LoRA-TagHelper/{__version__}"
REQUEST_TIMEOUT_SECONDS = 15
DOWNLOAD_CHUNK_BYTES = 64 * 1024

# 新しい版の ZIP に、必ずあるファイル（なければアプリの ZIP ではないとみなして止める）
REQUIRED_FILES = ("lora-taghelper.py", "core/version.py", "requirements.txt")
# exe にまとめた版: 実行ファイルの名前、ZIP の中の一番上のフォルダ、版を書いたファイル（tools/build_exe.py が作る）
APP_NAME = "LoRA-TagHelper"
EXE_NAME = f"{APP_NAME}.exe"
VERSION_FILE = "app_version.txt"
EXE_REQUIRED_FILES = (EXE_NAME, VERSION_FILE)
# 更新の作業用フォルダ（一時フォルダの下）の名前の始まり
WORK_DIR_PREFIX = "lora_taghelper_update_"
# exe の引数: 入れ替えをする／入れ替えのあとに、作業用フォルダを消す
APPLY_UPDATE_FLAG = "--apply-update"
REMOVE_WORK_DIR_FLAG = "--remove-update-dir"
REMOVE_ATTEMPTS = 30          # 入れ替えをした exe が終わるまでは消せないので、1 秒おきにやり直す
# 前回の更新で入れたファイルの一覧（アプリのフォルダに置く。次の更新で、削除されたファイルを見分ける）
FILE_LIST_NAME = ".lora_taghelper_files.json"
# 上書き・削除の前のバックアップ（アプリのフォルダの下。新しいものから BACKUP_KEEP 個を残す）
BACKUP_DIR_NAME = "update_backups"
BACKUP_KEEP = 3
# exe にまとめた版は、バックアップがアプリ一式（約 170 MB）になるので、直前の 1 回分だけ残す
EXE_BACKUP_KEEP = 1
LOG_NAME = "update.log"
# 更新で、書き換えも削除もしないもの（利用者のファイルと、更新そのもののファイル）
PROTECTED_PATHS = frozenset({
    ".venv", ".git", "output", BACKUP_DIR_NAME, FILE_LIST_NAME, LOG_NAME,
    "config.json", "history.json", "ai_usage.json", "ai_cache.json", "tag_translation_cache.json",
})

_VERSION_PATTERN = re.compile(r"v?(\d+(?:\.\d+)*)")
_VERSION_IN_SOURCE = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)


class UpdateError(Exception):
    """更新を確かめられない・進められない（画面には、この文をそのまま出す）。"""


class UpdateCancelled(UpdateError):
    """利用者がダウンロードをやめた。"""


# ================================================================ 版
def parse_version(text: str) -> Optional[Tuple[int, ...]]:
    """``v0.14.5`` や ``0.14.5`` を (0, 14, 5) にする。開発版（``0.15.dev0``）や読めない形は None。"""
    match = _VERSION_PATTERN.fullmatch(text.strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def is_dev_version(text: str) -> bool:
    """開発版（``0.15.dev0`` のように ``.dev`` を含む版）か。開発版では更新しない。"""
    return ".dev" in text


def is_newer(candidate: str, current: str) -> bool:
    """candidate が current より新しい正式な版か（どちらかが読めなければ False）。"""
    new, now = parse_version(candidate), parse_version(current)
    if new is None or now is None:
        return False
    width = max(len(new), len(now))   # 0.14 と 0.14.0 を同じにそろえて比べる
    return new + (0,) * (width - len(new)) > now + (0,) * (width - len(now))


# ================================================================ 問い合わせ
@dataclass(frozen=True)
class ReleaseInfo:
    version: str        # 先頭の v を除いた版（例: 0.14.5）
    tag: str            # タグ（例: v0.14.5）
    name: str
    notes: str          # リリースの説明文
    page_url: str       # リリースのページ
    zip_url: str        # ソースの ZIP
    asset_url: str = ""  # exe にまとめた版の ZIP（添付ファイル。なければ空）


def exe_asset_name(version: str) -> str:
    """リリースに添付する、exe にまとめた版の ZIP の名前。"""
    return f"{APP_NAME}-v{version}-windows-x64.zip"


Opener = Callable[..., object]


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    })


def fetch_latest_release(opener: Opener = urllib.request.urlopen,
                         timeout: float = REQUEST_TIMEOUT_SECONDS) -> ReleaseInfo:
    """GitHub に、正式なリリースの最新を問い合わせる。確かめられなければ UpdateError。"""
    try:
        with opener(_request(LATEST_RELEASE_URL), timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise UpdateError(tr("リリースが見つかりませんでした（リポジトリが公開されていないか、まだリリースがありません）。")) from None
        if error.code in (403, 429):
            raise UpdateError(tr("GitHub への問い合わせの回数が上限に達しました。しばらくしてから確かめてください。")) from None
        raise UpdateError(tr("GitHub に問い合わせられませんでした（HTTP {code}）。", code=error.code)) from None
    except (urllib.error.URLError, OSError) as error:
        raise UpdateError(tr("GitHub に接続できませんでした: {reason}", reason=_reason(error))) from None
    except ValueError:
        raise UpdateError(tr("GitHub からの応答を読めませんでした。")) from None
    return _release_from(data)


def _reason(error: Exception) -> str:
    return str(getattr(error, "reason", "") or error)


def _release_from(data: object) -> ReleaseInfo:
    if not isinstance(data, dict):
        raise UpdateError(tr("GitHub からの応答を読めませんでした。"))
    tag, zip_url, page_url = data.get("tag_name"), data.get("zipball_url"), data.get("html_url")
    if not (isinstance(tag, str) and isinstance(zip_url, str) and isinstance(page_url, str)):
        raise UpdateError(tr("GitHub からの応答を読めませんでした。"))
    if parse_version(tag) is None:
        raise UpdateError(tr("最新のリリースの版を読めませんでした: {tag}", tag=tag))
    notes = data.get("body")
    name = data.get("name")
    version = tag.strip().lstrip("v")
    return ReleaseInfo(
        version=version, tag=tag, name=name if isinstance(name, str) and name else tag,
        notes=notes if isinstance(notes, str) else "", page_url=page_url, zip_url=zip_url,
        asset_url=_asset_url(data.get("assets"), exe_asset_name(version)),
    )


def _asset_url(assets: object, name: str) -> str:
    for asset in assets if isinstance(assets, list) else []:
        if isinstance(asset, dict) and asset.get("name") == name:
            url = asset.get("browser_download_url")
            return url if isinstance(url, str) else ""
    return ""


def check_for_update(current: str = __version__,
                     fetch: Callable[[], ReleaseInfo] = fetch_latest_release) -> Optional[ReleaseInfo]:
    """新しい版があれば、そのリリースを返す（なければ None）。確かめられなければ UpdateError。"""
    release = fetch()
    return release if is_newer(release.version, current) else None


# ================================================================ ダウンロード
def download(url: str, destination: Path, progress: Optional[Callable[[int, int], None]] = None,
             cancelled: Callable[[], bool] = lambda: False, opener: Opener = urllib.request.urlopen,
             timeout: float = REQUEST_TIMEOUT_SECONDS) -> Path:
    """url を destination に保存する。progress(受け取った量, 全体の量。分からなければ 0)。"""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with opener(_request(url), timeout=timeout) as response, open(destination, "wb") as file:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled():
                    raise UpdateCancelled(tr("ダウンロードをやめました。"))
                chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                file.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except UpdateError:
        destination.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, OSError) as error:
        destination.unlink(missing_ok=True)
        raise UpdateError(tr("新しい版をダウンロードできませんでした: {reason}", reason=_reason(error))) from None
    return destination


# ================================================================ ZIP の確認と展開
def read_version_from_source(text: str) -> Optional[str]:
    """``core/version.py`` の中身から版を読む。"""
    match = _VERSION_IN_SOURCE.search(text)
    return match.group(1) if match else None


def extract_release(zip_path: Path, destination: Path, expected_version: str) -> Path:
    """ZIP を確かめて destination に展開し、アプリのフォルダ（ZIP の中の一番上のフォルダ）を返す。

    止める（UpdateError）のは: ZIP として読めない、ZIP の外へ出るパスがある、一番上のフォルダが 1 つでない、
    必要なファイル（REQUIRED_FILES）がない、``core/version.py`` の版が expected_version と違う。
    """
    return _extract(zip_path, destination, expected_version, REQUIRED_FILES, "core/version.py",
                    read_version_from_source)


def extract_exe_release(zip_path: Path, destination: Path, expected_version: str) -> Path:
    """exe にまとめた版の ZIP を確かめて展開する（``extract_release`` と同じ。版は VERSION_FILE で確かめる）。"""
    return _extract(zip_path, destination, expected_version, EXE_REQUIRED_FILES, VERSION_FILE, str.strip)


def _extract(zip_path: Path, destination: Path, expected_version: str, required_files: Sequence[str],
             version_file: str, read_version: Callable[[str], Optional[str]]) -> Path:
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = archive.namelist()
            top = _single_top_folder(names)
            for required in required_files:
                if f"{top}/{required}" not in names:
                    raise UpdateError(tr("ダウンロードした ZIP に {name} がありません。", name=required))
            version = read_version(archive.read(f"{top}/{version_file}").decode("utf-8-sig", errors="replace"))
            if version != expected_version:
                raise UpdateError(tr("ダウンロードした ZIP の版（{found}）が、リリースの版（{expected}）と違います。",
                                     found=version or "?", expected=expected_version))
            destination = Path(destination)
            destination.mkdir(parents=True, exist_ok=True)
            archive.extractall(destination)
    except zipfile.BadZipFile:
        raise UpdateError(tr("ダウンロードしたファイルを ZIP として読めませんでした。")) from None
    return destination / top


def _single_top_folder(names: Sequence[str]) -> str:
    tops = set()
    for name in names:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or ":" in path.parts[0]:
            raise UpdateError(tr("ダウンロードした ZIP に、展開できないパスがあります: {name}", name=name))
        tops.add(path.parts[0])
    if len(tops) != 1:
        raise UpdateError(tr("ダウンロードした ZIP の形が、アプリのリリースと違います。"))
    return tops.pop()


# ================================================================ 入れ替え
def list_files(root: Path) -> List[str]:
    """root の下のファイルを、root からの相対パス（/ 区切り）で並べる。"""
    root = Path(root)
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())


def is_protected(relative: str) -> bool:
    """更新で書き換えも削除もしないパスか（利用者のファイルと、更新そのもののファイル）。"""
    parts = PurePosixPath(relative).parts
    return bool(parts) and (parts[0] in PROTECTED_PATHS or relative in PROTECTED_PATHS)


def read_file_list(app_dir: Path) -> Optional[List[str]]:
    """前回の更新で入れたファイルの一覧。ない・読めなければ None（そのときは、ファイルを消さない）。"""
    try:
        data = json.loads((Path(app_dir) / FILE_LIST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list):
        return None
    # アプリのフォルダの外を指すもの（絶対パス・..）は使わない（一覧が書き換えられていても、外は消さない）
    return [f for f in files if isinstance(f, str) and _is_inside(f)]


def _is_inside(relative: str) -> bool:
    path = PurePosixPath(relative.replace("\\", "/"))
    return bool(path.parts) and not path.is_absolute() and ".." not in path.parts and ":" not in path.parts[0]


def write_file_list(app_dir: Path, files: Iterable[str], version: str) -> None:
    target = Path(app_dir) / FILE_LIST_NAME
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"version": version, "files": sorted(files)}, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    temporary.replace(target)


@dataclass
class UpdateResult:
    written: List[str]       # 上書き・新しく置いたファイル
    removed: List[str]       # 消したファイル（新しい版にない）
    backup_dir: Path


def apply_update(new_root: Path, app_dir: Path, old_version: str, new_version: str,
                 log: Callable[[str], None] = lambda message: None, keep: int = BACKUP_KEEP) -> UpdateResult:
    """new_root（展開した新しい版）のファイルで、app_dir を入れ替える。アプリを閉じてから呼ぶこと。

    上書き・削除の前に、元のファイルを ``update_backups/v<old_version>/`` に写す。途中で失敗したら、
    それまでに変えたファイルを元に戻してから、UpdateError を出す。成功したら、バックアップは新しいものから
    keep 個だけ残す。
    """
    new_root, app_dir = Path(new_root), Path(app_dir)
    new_files = [f for f in list_files(new_root) if not is_protected(f)]
    previous = read_file_list(app_dir)
    removed_candidates = sorted(set(previous) - set(new_files)) if previous is not None else []
    backup_dir = _new_backup_dir(app_dir / BACKUP_DIR_NAME, old_version)
    written: List[str] = []
    created: List[str] = []        # 新しく置いた（元はなかった）ファイル。失敗したら消す
    backed_up: List[str] = []      # バックアップした（上書き・削除した）ファイル。失敗したら戻す
    removed: List[str] = []
    try:
        for relative in new_files:
            target = app_dir / relative
            if target.is_file():
                _copy(target, backup_dir / relative)
                backed_up.append(relative)
            else:
                created.append(relative)
            _copy(new_root / relative, target)
            written.append(relative)
        for relative in removed_candidates:
            target = app_dir / relative
            if is_protected(relative) or not target.is_file():
                continue
            _copy(target, backup_dir / relative)
            backed_up.append(relative)
            target.unlink()
            removed.append(relative)
            log(tr("削除: {path}", path=relative))
        write_file_list(app_dir, new_files, new_version)
    except OSError as error:
        _roll_back(app_dir, backup_dir, backed_up, created, log)
        raise UpdateError(tr("ファイルを入れ替えられませんでした（元に戻しました）: {error}", error=error)) from None
    prune_backups(app_dir / BACKUP_DIR_NAME, keep)
    return UpdateResult(written, removed, backup_dir)


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def _roll_back(app_dir: Path, backup_dir: Path, backed_up: List[str], created: List[str],
               log: Callable[[str], None]) -> None:
    for relative in backed_up:
        try:
            if _same_content(backup_dir / relative, app_dir / relative):
                continue    # 書き換える前に失敗した（別に開いているアプリが使用中のファイルなど）
            _copy(backup_dir / relative, app_dir / relative)
        except OSError as error:
            log(tr("元に戻せませんでした: {path}（{error}）", path=relative, error=error))
    for relative in created:
        try:
            (app_dir / relative).unlink(missing_ok=True)
        except OSError as error:
            log(tr("元に戻せませんでした: {path}（{error}）", path=relative, error=error))


def _same_content(first: Path, second: Path) -> bool:
    return second.is_file() and filecmp.cmp(first, second, shallow=False)


def _new_backup_dir(backup_root: Path, old_version: str) -> Path:
    """``v<版>``。同じ名前があれば ``v<版>-2`` などにする（前のバックアップを上書きしない）。"""
    candidate = backup_root / f"v{old_version}"
    number = 2
    while candidate.exists():
        candidate = backup_root / f"v{old_version}-{number}"
        number += 1
    return candidate


def remove_work_dir(path: str, attempts: int = REMOVE_ATTEMPTS, delay: float = 1.0) -> bool:
    """更新の作業用フォルダを消す。消せたら True。

    一時フォルダの直下の、WORK_DIR_PREFIX で始まるフォルダだけを消す（引数で別の場所を渡されても消さない）。
    """
    target = Path(path)
    if not target.name.startswith(WORK_DIR_PREFIX) or target.resolve().parent != Path(tempfile.gettempdir()).resolve():
        return False
    for attempt in range(attempts):
        if attempt:
            time.sleep(delay)
        shutil.rmtree(target, ignore_errors=True)
        if not target.exists():
            return True
    return False


def prune_backups(backup_root: Path, keep: int = BACKUP_KEEP) -> List[Path]:
    """バックアップのフォルダを、新しいものから keep 個だけ残す。消したフォルダを返す。"""
    backup_root = Path(backup_root)
    if not backup_root.is_dir():
        return []
    folders = sorted((p for p in backup_root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = []
    for folder in folders[keep:]:
        shutil.rmtree(folder, ignore_errors=True)
        removed.append(folder)
    return removed


__all__ = [
    "APPLY_UPDATE_FLAG", "APP_NAME", "EXE_BACKUP_KEEP", "EXE_NAME", "EXE_REQUIRED_FILES", "REMOVE_WORK_DIR_FLAG", "VERSION_FILE",
    "WORK_DIR_PREFIX", "exe_asset_name", "extract_exe_release", "remove_work_dir", "write_file_list",
    "BACKUP_DIR_NAME", "BACKUP_KEEP", "FILE_LIST_NAME", "LATEST_RELEASE_URL", "LOG_NAME", "PROTECTED_PATHS",
    "REPOSITORY", "REQUIRED_FILES", "ReleaseInfo", "UpdateCancelled", "UpdateError", "UpdateResult",
    "apply_update", "check_for_update", "download", "extract_release", "fetch_latest_release", "is_dev_version",
    "is_newer", "is_protected", "list_files", "parse_version", "prune_backups", "read_file_list",
    "read_version_from_source",
]
