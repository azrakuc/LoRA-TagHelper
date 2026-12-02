"""サムネイルのディスクのキャッシュ（v0.15 段階 6）。縮小した画像を PNG のファイルで残し、次の起動から読み直す。

大きな PNG を縮小して読むのは遅く（1,000 枚で 19 秒。段階 1 の測定）、アプリを開くたびにやり直していた。縮小した
小さな画像を残せば、2 回目からは 0.15 秒ほど（1,000 枚）。JPEG は Qt が縮小しながら読むので差が小さい。

このモジュールはファイルの置き場所・名前・上限だけを扱い、Qt に依存しない（画像の読み書きは ``ui/thumbnails.py``）。

- キー: 画像の絶対パス・大きさ・更新日時（ns）・縮小の大きさ。画像が変われば別のキーになり、作り直される。
- 書き込みは一時ファイル → ``os.replace``（途中のファイルを残さない）。複数のスレッドから呼べる。
- 小さなファイル（``min_source_bytes`` 未満）は残さない（読み直すほうが速い）。
- 上限（``limit_bytes``）を超えたら、書いた日時の古いものから消す（目安 90% まで）。
"""

import hashlib
import os
import threading
from pathlib import Path
from typing import Optional, Tuple, Union

DEFAULT_LIMIT_BYTES = 1024 * 1024 * 1024       # 1 GB
DEFAULT_MIN_SOURCE_BYTES = 32 * 1024           # これより小さい画像は残さない
SCAN_EVERY_BYTES = 50 * 1024 * 1024            # これだけ書くたびに、上限を超えていないか調べる
EVICT_TO_RATIO = 0.9
CACHE_SUFFIX = ".png"


class ThumbnailDiskCache:
    """directory の下に、縮小した画像を ``xx/xxxxxxxx.png`` の形で置く。"""

    def __init__(self, directory: Union[str, Path], limit_bytes: int = DEFAULT_LIMIT_BYTES,
                 min_source_bytes: int = DEFAULT_MIN_SOURCE_BYTES, scan_every_bytes: int = SCAN_EVERY_BYTES):
        self.directory = Path(directory)
        self.limit_bytes = limit_bytes
        self.min_source_bytes = min_source_bytes
        self._scan_every_bytes = scan_every_bytes
        self._lock = threading.Lock()
        self._written_since_scan = scan_every_bytes     # 最初の書き込みで、一度調べる

    # ---------------------------------------------------------------- キー
    def key_for(self, source: Union[str, Path], box: int) -> Optional[str]:
        """source の縮小（box 四方に収める）のキー。読めない・小さすぎるときは None（残さない）。"""
        try:
            stat = os.stat(source)
        except OSError:
            return None
        if stat.st_size < self.min_source_bytes:
            return None
        text = f"{os.path.abspath(source)}|{stat.st_size}|{stat.st_mtime_ns}|{box}"
        return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()

    def path_for(self, key: str) -> Path:
        return self.directory / key[:2] / (key[2:] + CACHE_SUFFIX)

    def cached_path(self, key: str) -> Optional[Path]:
        """key のキャッシュのファイル（なければ None）。"""
        path = self.path_for(key)
        return path if path.is_file() else None

    # ---------------------------------------------------------------- 書き込み
    def temp_path_for(self, key: str) -> Path:
        """書き込み用の一時ファイル（同じフォルダ。スレッドごとに別の名前）。"""
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")

    def commit(self, key: str, temp_path: Path) -> bool:
        """一時ファイルをキャッシュに置く。置けたら True（置けなければ一時ファイルを消す）。"""
        try:
            size = temp_path.stat().st_size
            os.replace(temp_path, self.path_for(key))
        except OSError:
            self._discard(temp_path)
            return False
        with self._lock:
            self._written_since_scan += size
            if self._written_since_scan >= self._scan_every_bytes:
                self._written_since_scan = 0
                self._evict_locked()
        return True

    @staticmethod
    def _discard(path: Path) -> None:
        try:
            path.unlink()
        except OSError:
            pass

    # ---------------------------------------------------------------- 上限・消去
    def _files(self):
        """（更新日時, 大きさ, パス）の一覧。一時ファイルは含めない。"""
        result = []
        if not self.directory.is_dir():
            return result
        for sub in os.scandir(self.directory):
            if not sub.is_dir():
                continue
            for entry in os.scandir(sub.path):
                if entry.name.endswith(CACHE_SUFFIX) and entry.is_file():
                    stat = entry.stat()
                    result.append((stat.st_mtime_ns, stat.st_size, entry.path))
        return result

    def _evict_locked(self) -> None:
        files = self._files()
        total = sum(size for _mtime, size, _path in files)
        if total <= self.limit_bytes:
            return
        target = int(self.limit_bytes * EVICT_TO_RATIO)
        for _mtime, size, path in sorted(files):
            if total <= target:
                break
            try:
                os.unlink(path)
                total -= size
            except OSError:
                pass

    def total_size(self) -> Tuple[int, int]:
        """（ファイルの数, 合計の大きさ）。"""
        files = self._files()
        return len(files), sum(size for _mtime, size, _path in files)

    def clear(self) -> Tuple[int, int]:
        """キャッシュをすべて消す。（消したファイルの数, 消した大きさ）を返す。"""
        with self._lock:
            count = size = 0
            for _mtime, file_size, path in self._files():
                try:
                    os.unlink(path)
                    count += 1
                    size += file_size
                except OSError:
                    pass
            if self.directory.is_dir():
                for sub in os.scandir(self.directory):
                    if not sub.is_dir():
                        continue
                    for entry in os.scandir(sub.path):
                        if entry.name.endswith(".tmp"):     # 途中で止まった書き込みの残り
                            self._discard(Path(entry.path))
                    try:
                        os.rmdir(sub.path)      # 空になったフォルダだけ消える
                    except OSError:
                        pass
            self._written_since_scan = self._scan_every_bytes
        return count, size


__all__ = ["DEFAULT_LIMIT_BYTES", "ThumbnailDiskCache"]
