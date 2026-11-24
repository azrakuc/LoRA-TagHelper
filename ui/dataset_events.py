"""データセットの変更を各画面に知らせる仕組み（Issue #3）。

MainWindow が各画面の更新メソッドを順に呼ぶのをやめ、変更の種類を通知して、
各画面が自分の表示を更新する形にする。

- 通知は ``DatasetEvents.notify(Change.TAGS, source=...)`` のように出す。
- 画面は ``register(view)`` で登録し、``apply_dataset_change(change)`` を実装する。
- 表示中の画面（``is_active(view)`` が真）には、すぐに届ける。
- 表示していない画面には「更新が必要」という印（未反映の変更）だけを残し、
  ``activate(view)``（タブが表示されたとき）にまとめて届ける。何度変更があっても、表示時の更新は1回。
- 画面に ``activate()`` があれば、表示されるたびに呼ぶ（タブ6のサムネイルの読み込みなど）。

core は Qt に依存させないため、この仕組みは ui 側に置く。
"""

from dataclasses import dataclass
from enum import Flag, auto
from typing import Callable, Dict, Optional

from PySide6.QtCore import QObject, Signal
from core.i18n import tr


class Change(Flag):
    NONE = 0
    TAGS = auto()        # メモリ上のタグ・確認状態が変わった（編集・Undo・自動整理・整列など）
    LOADED = auto()      # データセットを読み込んだ・読み込み直した・復元した（表示の状態を初期化する）
    SAVED = auto()       # txt に保存した
    DICTIONARY = auto()  # 分類の設定（JSON辞書・カテゴリ順・設定画面の保存）が変わった


@dataclass(frozen=True)
class DatasetChange:
    kinds: Change
    # 変更を起こした画面。その画面は自分で表示を更新済みなので、タグの変更だけなら無視してよい
    source: Optional[object] = None
    # タグコピペのコピー中タグセットと貼り付け印も解除する（Undo・読み込み・保存など）
    clear_copy: bool = False
    # SAVED のとき、すべて保存できたか（失敗があればタグコピペの貼り付け印を残す）
    all_saved: bool = True

    def merged(self, other: "DatasetChange") -> "DatasetChange":
        """表示していない間に溜まった変更を1つにまとめる。"""
        return DatasetChange(
            kinds=self.kinds | other.kinds,
            source=self.source if self.source is other.source else None,
            clear_copy=self.clear_copy or other.clear_copy,
            all_saved=self.all_saved and other.all_saved,
        )

    def has(self, kind: Change) -> bool:
        return bool(self.kinds & kind)

    def only_tags_from(self, view) -> bool:
        """view 自身が起こしたタグの変更だけか（その画面は更新しなくてよい）。"""
        return self.kinds == Change.TAGS and self.source is view


class DatasetEvents(QObject):
    # 届け方に関係なく、通知のたびに発信する（ステータスバーの更新など、画面以外の処理用）
    changed = Signal(object)

    def __init__(self, is_active: Callable[[object], bool], parent=None):
        super().__init__(parent)
        self._is_active = is_active
        self._views = []
        self._pending: Dict[int, DatasetChange] = {}

    def register(self, view) -> None:
        if not hasattr(view, "apply_dataset_change"):
            raise TypeError(tr("{class_name} に apply_dataset_change がありません", class_name=type(view).__name__))
        self._views.append(view)

    def notify(self, kinds: Change, *, source=None, clear_copy: bool = False, all_saved: bool = True) -> None:
        change = DatasetChange(kinds, source=source, clear_copy=clear_copy, all_saved=all_saved)
        for view in self._views:
            if self._is_active(view):
                view.apply_dataset_change(change)
            else:
                pending = self._pending.get(id(view))
                self._pending[id(view)] = change if pending is None else pending.merged(change)
        self.changed.emit(change)

    def activate(self, view) -> None:
        """view が表示されたときに呼ぶ。未反映の変更があれば届けてから、view.activate() を呼ぶ。

        登録していない画面（データセット選択・設定など）では何もしない。
        """
        if not any(registered is view for registered in self._views):
            return
        change = self._pending.pop(id(view), None)
        if change is not None:
            view.apply_dataset_change(change)
        activate = getattr(view, "activate", None)
        if callable(activate):
            activate()

    def has_pending(self, view) -> bool:
        """反映待ちの変更があるか（アプリからは使わない。テストで状態を確かめるために残す）。"""
        return id(view) in self._pending


__all__ = ["Change", "DatasetChange", "DatasetEvents"]
