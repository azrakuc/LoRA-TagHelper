"""使用量の記録・送信前の上限チェック・同一リクエストの応答キャッシュ."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import date
from pathlib import Path

from ..models import Usage
from core.i18n import tr


class QuotaError(Exception):
    pass


def _write_text_atomic(path: Path, text: str) -> None:
    """一時ファイルに書いてから置き換える（書きかけのファイルを残さない。ほかの保存と同じ方式）."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


class UsageTracker:
    def __init__(self, path: Path, rpm: int = 0, rpd: int = 0) -> None:
        self.path = path
        self.rpm = rpm
        self.rpd = rpd
        self._recent: deque[float] = deque()
        self._lock = threading.Lock()
        self._days: dict[str, dict[str, int]] = {}
        if path.exists():
            try:
                self._days = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._days = {}

    def today(self) -> dict[str, int]:
        return self._days.setdefault(
            date.today().isoformat(), {"requests": 0, "input_tokens": 0, "output_tokens": 0}
        )

    def check(self) -> None:
        """送信前チェック。上限に達していれば QuotaError."""
        with self._lock:
            now = time.monotonic()
            while self._recent and now - self._recent[0] > 60:
                self._recent.popleft()
            if self.rpd and self.today()["requests"] >= self.rpd:
                raise QuotaError(tr("本日のリクエスト上限（{rpd}回）に達しました", rpd=self.rpd))
            if self.rpm and len(self._recent) >= self.rpm:
                wait = int(60 - (now - self._recent[0])) + 1
                raise QuotaError(tr("1分あたりの上限（{rpm}回）です。{wait}秒後に再送してください", rpm=self.rpm, wait=wait))
            self._recent.append(now)

    def record(self, usage: Usage | None, requests: int = 1) -> None:
        """API を呼んだ結果を記録する。requests は呼んだ回数（再試行した場合は 2 以上）.

        check() は送信前に1回分だけ数えるので、2回目以降の分は1分あたりの回数にもここで加える。
        """
        with self._lock:
            t = self.today()
            t["requests"] += requests
            now = time.monotonic()
            for _ in range(max(0, requests - 1)):
                self._recent.append(now)
            if usage:
                t["input_tokens"] += usage.input_tokens
                t["output_tokens"] += usage.output_tokens
            # 直近30日分のみ保持
            for k in sorted(self._days)[:-30]:
                del self._days[k]
            try:
                _write_text_atomic(self.path, json.dumps(self._days))
            except OSError:
                pass


class ResponseCache:
    def __init__(self, path: Path | None, max_entries: int = 300) -> None:
        self.path = path
        self.max_entries = max_entries
        self._data: OrderedDict[str, str] = OrderedDict()
        if path and path.exists():
            try:
                self._data = OrderedDict(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass

    @staticmethod
    def key(*parts: str | bytes | None) -> str:
        h = hashlib.sha256()
        for p in parts:
            if p is None:
                p = b"\0none"
            h.update(p if isinstance(p, bytes) else p.encode("utf-8"))
            h.update(b"\x1f")
        return h.hexdigest()

    def get(self, key: str) -> str | None:
        v = self._data.get(key)
        if v is not None:
            self._data.move_to_end(key)
        return v

    def put(self, key: str, text: str) -> None:
        self._data[key] = text
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)
        if self.path:
            try:
                _write_text_atomic(self.path, json.dumps(self._data, ensure_ascii=False))
            except OSError:
                pass
