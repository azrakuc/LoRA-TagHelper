"""ファイルを失わないように読み書きする共通の処理。

壊れたファイルの退避（設定・履歴・自動翻訳のキャッシュ・タグセットで使う）と、JSON の安全な読み書き。

保存済みのファイルが壊れて読めないとき、そのまま初期値で上書きすると中身が失われる。
壊れたファイルを `<名前>.<日時>.bak` に移して残し、呼び出し側は初期値で起動する。
"""

import json
import logging
import os
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

_MAX_TIMESTAMP_SHIFTS = 10_000
_T = TypeVar("_T")


def backup_corrupt_file(path: Path, label: str = "ファイル") -> Optional[Path]:
    """壊れたファイルを `<name>.<timestamp>.bak` へ移して、移した先を返す。

    移し先が既にあればタイムスタンプを 1 マイクロ秒ずつ進め、既存のバックアップを上書きしない。
    移せなかったときは None を返す（ログに label を出す。label は「設定ファイル」など）。
    """
    path = Path(path)
    timestamp = datetime.now()
    for _ in range(_MAX_TIMESTAMP_SHIFTS):
        candidate = path.with_name(f"{path.name}.{timestamp.strftime('%Y%m%d-%H%M%S-%f')}.bak")
        if candidate.exists():
            timestamp += timedelta(microseconds=1)
            continue
        try:
            shutil.move(str(path), str(candidate))
            return candidate
        except OSError as error:
            logger.warning("壊れた%sの退避に失敗しました: %s", label, error)
            return None
    logger.warning("壊れた%sの退避先を確保できませんでした: %s", label, path)
    return None


def load_json_or_backup(path: Path, label: str, parse: Callable[[Any], _T]) -> Optional[_T]:
    """JSON を読んで parse(内容) を返す。ファイルがなければ None。

    読めない（権限など）ときは OSError。壊れている（JSON でない、または parse が ValueError・KeyError・TypeError・
    AttributeError を出す）ときは、退避してから ValueError（メッセージは退避先の名前）。
    退避できなければ OSError（呼び出し側は上書きしない）。
    """
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return parse(json.loads(data.decode("utf-8")))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("%sのファイルが壊れています (%s): %s", label, path, error)
        backup = backup_corrupt_file(path, label)
        if backup is None:
            raise OSError(f"cannot move the broken file: {path}") from error
        raise ValueError(backup.name) from error


def write_json(path: Path, content: dict) -> None:
    """一時ファイルに書いてから置き換える。書けなければ OSError（前のファイルは残る）。"""
    data = json.dumps(content, ensure_ascii=False, indent=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(data, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


__all__ = ["backup_corrupt_file", "load_json_or_backup", "write_json"]
