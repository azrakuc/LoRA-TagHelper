"""壊れたファイルを消さずに退避する共通の処理（設定・履歴・自動翻訳のキャッシュで使う）。

保存済みのファイルが壊れて読めないとき、そのまま初期値で上書きすると中身が失われる。
壊れたファイルを `<名前>.<日時>.bak` に移して残し、呼び出し側は初期値で起動する。
"""

import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_MAX_TIMESTAMP_SHIFTS = 10_000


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


__all__ = ["backup_corrupt_file"]
