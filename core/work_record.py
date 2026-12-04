"""データセットの作業記録の保存: <データセット>/.lora_taghelper_work/state.json（v0.15）。

タグ編集の「作業完了」の印（``is_work_done``）と、タブ2の「確認済」（``is_checked``）を残し、アプリを
起動し直しても続きから作業できるようにする。タグと ``.txt`` には触れない。

画像は、開いたフォルダからの相対パス（``ImageItem.filename``）で見分ける。読み込んでいない画像（読み込む階層を
浅くしたとき・一時的に外した画像）の記録は、そのまま残す。印のある画像がなくなったら、ファイルを消す。
"""

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Union

from .file_safety import backup_corrupt_file

logger = logging.getLogger(__name__)

# 「.」で始まるフォルダは、画像の読み込みの対象にならない（バックアップ・AIタグ補完と同じ）
STATE_DIR_NAME = ".lora_taghelper_work"
STATE_FILE_NAME = "state.json"
STATE_VERSION = 1
# ファイルの中の名前 → ImageItem の属性
MARKS = (("done", "is_work_done"), ("checked", "is_checked"))


class WorkRecord:
    """1 つのデータセットのフォルダの作業記録。"""

    def __init__(self, folder: Union[str, Path]) -> None:
        self.path = Path(folder) / STATE_DIR_NAME / STATE_FILE_NAME
        self.images: Dict[str, List[str]] = self._read()   # 画像の名前 → 付いている印（ファイルの中身と同じ）

    def _read(self) -> Dict[str, List[str]]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as error:
            logger.warning("作業記録を読み込めませんでした (%s): %s", self.path, error)
            backup_corrupt_file(self.path, "作業記録")
            return {}
        try:
            images = json.loads(text)["images"]
            known = {name for name, _attribute in MARKS}
            return {str(image): sorted(known.intersection(marks)) for image, marks in images.items()}
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            # 壊れたファイルは、上書きして失わないように退避する
            logger.warning("作業記録が壊れています (%s): %s", self.path, error)
            backup_corrupt_file(self.path, "作業記録")
            return {}

    def apply(self, item) -> None:
        """記録にある印を、読み込んだ画像に付ける。"""
        for mark in self.images.get(item.filename, ()):
            setattr(item, dict(MARKS)[mark], True)

    def save(self, items: Iterable) -> bool:
        """items の今の印を保存する。変わっていなければ書かない。書いた（消した）ら True。

        書けなかったときは OSError を投げる（記録は前のまま。次に保存するときに、もう一度書く）。
        """
        images = dict(self.images)
        for item in items:
            marks = sorted(name for name, attribute in MARKS if getattr(item, attribute))
            if marks:
                images[item.filename] = marks
            elif images:     # 記録が空なら、印のない画像の名前は作らない（枚数が多いと効く）
                images.pop(item.filename, None)
        if images == self.images:
            return False
        if images:
            self._write(images)
        else:
            self._delete()
        self.images = images
        return True

    def clear(self) -> None:
        """記録をすべて消す（読み込んでいない画像の分も）。"""
        self._delete()
        self.images = {}

    def _write(self, images: Dict[str, List[str]]) -> None:
        data = json.dumps({"version": STATE_VERSION, "images": images}, ensure_ascii=False, indent=1, sort_keys=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            temporary.write_text(data, encoding="utf-8")
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _delete(self) -> None:
        self.path.unlink(missing_ok=True)
        try:
            self.path.parent.rmdir()      # 空のときだけ消える
        except OSError:
            pass                          # フォルダがない・退避したファイルが残っている


__all__ = ["STATE_DIR_NAME", "STATE_FILE_NAME", "WorkRecord"]
