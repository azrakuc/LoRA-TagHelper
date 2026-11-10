"""画像ごとの会話状態の保存: <データセット>/.lora_taghelper_ai/state.json.

却下した候補・回答済みの質問・入力履歴・会話ログを保存し、再起動後も続きから作業できるようにする。
キーは画像のファイル名（データセットフォルダ直下の画像のみを扱うため）。
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path

from .models import ImageSession

logger = logging.getLogger(__name__)

STATE_DIR_NAME = ".lora_taghelper_ai"
STATE_FILE_NAME = "state.json"
STATE_VERSION = 1


class SessionStore:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.path = self.folder / STATE_DIR_NAME / STATE_FILE_NAME
        self.sessions: dict[str, ImageSession] = {}

    def load(self) -> None:
        self.sessions = {}
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for name, raw in (data.get("images") or {}).items():
                self.sessions[name] = ImageSession.model_validate(raw)
        except (OSError, ValueError) as error:
            logger.warning("AIタグ補完の作業状態を読み込めませんでした (%s): %s", self.path, error)
            self.sessions = {}

    def save(self) -> None:
        images = {name: s.model_dump() for name, s in self.sessions.items() if not s.is_empty}
        if not images and not self.path.exists():
            return  # 何もしていないデータセットにはフォルダを作らない
        data = json.dumps({"version": STATE_VERSION, "images": images}, ensure_ascii=False, indent=1)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as error:
            logger.warning("AIタグ補完の作業状態を保存できませんでした (%s): %s", self.path, error)

    def session(self, image_name: str) -> ImageSession:
        if image_name not in self.sessions:
            self.sessions[image_name] = ImageSession()
        return self.sessions[image_name]
