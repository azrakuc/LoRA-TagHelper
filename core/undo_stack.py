"""メモリ上の編集を取り消す・やり直すための Undo・Redo の履歴（ディスク上のファイルは扱わない）。

1 段に積むのは「変わった画像と、その画像の変わる前の状態」の組だけ（v0.15 段階 4）。
画像はデータセットの ``ImageItem`` そのもので持つので、読み込み・復元で画像を作り直したら
``clear()`` で履歴を消すこと。

使い方は2通り:
- 操作を ``with undo_stack.record(dataset):`` で囲む。操作の前の状態を覚えておき、
  実際に変わった画像があったときだけ Undo に積む（何も変わらなければ積まない）。
  変わる画像が分かっているときは ``record(dataset, items)`` で渡すと、その画像だけを写して比べる。
- 1つの編集をまとめて1回だけ積みたい場合（キャプションの直接編集など）は
  ``push_once(dataset, key, items)`` を変更の直前に呼ぶ。同じ key で続けて呼んでも、
  その間に他の Undo 操作がなければ2回目以降は積まない。

新しく積むと、Redo の履歴は消える。
"""

from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from .dataset import DatasetModel, ImageItem

DEFAULT_MAX_UNDO_DEPTH = 30

# 1 段 = (画像, その画像の状態 ``ImageItem.to_snapshot()``) の一覧
_Step = List[Tuple[ImageItem, Dict[str, Any]]]


class UndoRecord:
    """record() の結果。ブロックを抜けたあと changed に「Undo に積んだか」が入る。"""

    def __init__(self) -> None:
        self.changed = False


def _capture(items: Iterable[ImageItem]) -> _Step:
    return [(item, item.to_snapshot()) for item in items]


def _targets(dataset: DatasetModel, items: Optional[Iterable[ImageItem]]) -> Iterable[ImageItem]:
    """記録する画像。渡されなければデータセットの全画像。"""
    return dataset.items if items is None else items


class UndoStack:
    def __init__(self, max_depth: int = DEFAULT_MAX_UNDO_DEPTH):
        self._undo_steps: List[_Step] = []
        self._redo_steps: List[_Step] = []
        self._max_depth = max_depth
        # 積む・戻す・やり直す・消すたびに増える。push_once が「直前に自分が積んだか」を判断するのに使う
        self._version = 0
        self._once_key: Optional[tuple] = None

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_steps)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_steps)

    @property
    def depth(self) -> int:
        return len(self._undo_steps)

    @property
    def redo_depth(self) -> int:
        return len(self._redo_steps)

    def push(self, dataset: DatasetModel, items: Optional[Iterable[ImageItem]] = None) -> None:
        """操作の前の状態を積む（変更の有無を確かめない。通常は record を使う）。

        items を渡せばその画像だけ、渡さなければ全画像の状態を積む。
        """
        self._push_new_step(_capture(_targets(dataset, items)))

    def _push_new_step(self, step: _Step) -> None:
        """新しい操作の段を積む。Redo の履歴は消す。"""
        if not step:
            return
        self._redo_steps.clear()
        self._append(self._undo_steps, step)

    def _append(self, steps: List[_Step], step: _Step) -> None:
        steps.append(step)
        if len(steps) > self._max_depth:
            steps.pop(0)
        self._version += 1

    @contextmanager
    def record(self, dataset: DatasetModel, items: Optional[Iterable[ImageItem]] = None) -> Iterator[UndoRecord]:
        """ブロック内で状態が変わった画像だけを、ブロック前の状態とともに Undo に積む。

        items を渡せば、その画像だけを写して比べる（渡した画像のほかは変えない操作に使う）。
        渡さなければ全画像を対象にする。
        ブロック内で例外が起きても、それまでに変わった分は積む（途中まで反映された変更を戻せるように）。
        """
        before = _capture(_targets(dataset, items))
        result = UndoRecord()
        try:
            yield result
        finally:
            changed = [(item, state) for item, state in before if not item.matches_snapshot(state)]
            if changed:
                self._push_new_step(changed)
                result.changed = True

    def push_once(self, dataset: DatasetModel, key: Any, items: Optional[Iterable[ImageItem]] = None) -> bool:
        """key ごとに1回だけ積む。積んだら True。

        同じ key で前回積んだあと、他の操作で積む・戻す・やり直す・消すが起きていなければ積まない。
        items を渡せばその画像だけ、渡さなければ全画像の状態を積む。
        """
        if self._once_key == (key, self._version):
            return False
        self.push(dataset, items)
        self._once_key = (key, self._version)
        return True

    def undo(self, dataset: DatasetModel) -> bool:
        """直前の操作の前の状態に戻す。戻せる状態がなければ False。戻す前の状態は Redo に積む。"""
        return self._move(self._undo_steps, self._redo_steps)

    def redo(self, dataset: DatasetModel) -> bool:
        """直前に戻した操作をやり直す。やり直せる状態がなければ False。やり直す前の状態は Undo に積む。"""
        return self._move(self._redo_steps, self._undo_steps)

    def _move(self, source: List[_Step], destination: List[_Step]) -> bool:
        """source の最後の段に戻し、戻す前の状態を destination に積む。

        取り出した段はもう使わないので、状態のリストを写さずに画像と入れ替える（exchange_snapshot）。
        """
        if not source:
            return False
        step = source.pop()
        self._append(destination, [(item, item.exchange_snapshot(state)) for item, state in step])
        return True

    def clear(self) -> None:
        self._undo_steps.clear()
        self._redo_steps.clear()
        self._version += 1


__all__ = ["DEFAULT_MAX_UNDO_DEPTH", "UndoRecord", "UndoStack"]
