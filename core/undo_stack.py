"""メモリ上の編集を取り消すための Undo スタック（ディスク上のファイルは扱わない）。

使い方は2通り:
- 操作を ``with undo_stack.record(dataset):`` で囲む。操作の前の状態を覚えておき、
  データセットが実際に変わったときだけ Undo に積む（何も変わらなければ積まない）。
- 1つの編集をまとめて1回だけ積みたい場合（キャプションの直接編集など）は
  ``push_once(dataset, key)`` を変更の直前に呼ぶ。同じ key で続けて呼んでも、
  その間に他の Undo 操作がなければ2回目以降は積まない。
"""

from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from .dataset import DatasetModel

DEFAULT_MAX_UNDO_DEPTH = 30


class UndoRecord:
    """record() の結果。ブロックを抜けたあと changed に「Undo に積んだか」が入る。"""

    def __init__(self) -> None:
        self.changed = False


class UndoStack:
    def __init__(self, max_depth: int = DEFAULT_MAX_UNDO_DEPTH):
        self._stack: List[Dict[str, Any]] = []
        self._max_depth = max_depth
        # 積む・戻す・消すたびに増える。push_once が「直前に自分が積んだか」を判断するのに使う
        self._version = 0
        self._once_key: Optional[tuple] = None

    @property
    def can_undo(self) -> bool:
        return bool(self._stack)

    @property
    def depth(self) -> int:
        return len(self._stack)

    def push(self, dataset: DatasetModel) -> None:
        """操作の前の状態を積む（変更の有無を確かめない。通常は record を使う）。"""
        self._push_snapshot(dataset.create_snapshot())

    def _push_snapshot(self, snapshot: Dict[str, Any]) -> None:
        self._stack.append(snapshot)
        if len(self._stack) > self._max_depth:
            self._stack.pop(0)
        self._version += 1

    @contextmanager
    def record(self, dataset: DatasetModel) -> Iterator[UndoRecord]:
        """ブロック内でデータセットが変わったときだけ、ブロック前の状態を Undo に積む。

        ブロック内で例外が起きても、それまでに変わった分は積む（途中まで反映された変更を戻せるように）。
        """
        before = dataset.create_snapshot()
        result = UndoRecord()
        try:
            yield result
        finally:
            if dataset.differs_from_snapshot(before):
                self._push_snapshot(before)
                result.changed = True

    def push_once(self, dataset: DatasetModel, key: Any) -> bool:
        """key ごとに1回だけ積む。積んだら True。

        同じ key で前回積んだあと、他の操作で積む・戻す・消すが起きていなければ積まない。
        """
        if self._once_key == (key, self._version):
            return False
        self.push(dataset)
        self._once_key = (key, self._version)
        return True

    def undo(self, dataset: DatasetModel) -> bool:
        """直前の状態に戻す。戻せる状態がなければ False。"""
        if not self._stack:
            return False
        dataset.restore_snapshot(self._stack.pop())
        self._version += 1
        return True

    def clear(self) -> None:
        self._stack.clear()
        self._version += 1


__all__ = ["DEFAULT_MAX_UNDO_DEPTH", "UndoRecord", "UndoStack"]
