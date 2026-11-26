"""Run a function on a QThread and report progress / completion back to the GUI thread."""

from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QThread, Signal


class FunctionWorker(QObject):
    """Call ``fn(report_progress, *args, **kwargs)`` on a worker thread.

    ``report_progress(phase, current, total)`` emits :attr:`progress`.
    :attr:`finished` carries ``(result, "")`` on success or ``(None, error_message)``.
    """

    progress = Signal(str, int, int)
    finished = Signal(object, str)

    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def report_progress(self, phase: str, current: int, total: int) -> None:
        self.progress.emit(phase, current, total)

    def run(self) -> None:
        try:
            result = self._fn(self.report_progress, *self._args, **self._kwargs)
        except Exception as error:
            self.finished.emit(None, str(error))
            return
        self.finished.emit(result, "")
        # 送った結果を手放す。結果が例外を持つと（ui/widgets/translation_ui.py の _Run）、例外のトレースバックが
        # この関数の実行状態を持つので「例外 → … → 実行状態 → result → 例外」の循環になり、例外を投げ直した
        # 先の呼び出し元（画面部品）まで、GC が走るまで消えなくなる（#40）
        del result


def start_worker(
    parent: QObject,
    worker: FunctionWorker,
    on_finished: Callable[[Any, str], None],
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    on_thread_finished: Optional[Callable[[], None]] = None,
) -> QThread:
    """Move ``worker`` to a new QThread owned by ``parent`` and start it.

    Pass bound methods of QObjects (e.g. ``self._on_done``) as callbacks so that Qt
    delivers them on the GUI thread. Plain functions/lambdas would be called directly
    from the worker thread. The caller must keep a reference to ``worker`` until
    ``on_thread_finished`` runs, then drop it: the worker is owned by Python and is
    deleted on the GUI thread when the last reference goes.

    The worker is deliberately not deleted with ``deleteLater`` on the worker thread.
    That deletion ran while the GUI thread was handling ``on_finished``: the worker
    thread held Qt's internal lock and waited for the GIL, and the GUI thread held the
    GIL and waited for that lock, so the app could freeze (a deadlock; seen in about a
    third of stress runs of the translation tests, 2026-11-16).
    """
    thread = QThread(parent)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    if on_progress is not None:
        worker.progress.connect(on_progress)
    worker.finished.connect(on_finished)
    worker.finished.connect(thread.quit)
    thread.finished.connect(thread.deleteLater)
    if on_thread_finished is not None:
        thread.finished.connect(on_thread_finished)
    thread.start()
    return thread


def finished_thread_is_current(receiver: QObject, current: Optional[QThread]) -> bool:
    """``on_thread_finished`` の中で呼ぶ: 終わったスレッドが ``current``（今保持しているスレッド）か。

    前のスレッドの後片付けは、結果（``on_finished``）を受け取ったあと少し遅れて届く。その間に次の処理を
    始めていると、前のスレッドの後片付けが新しいスレッドへの参照を消してしまい、新しい処理の結果が
    画面に届かなくなる。後片付けでは、これが True のときだけ参照を消すこと。
    シグナル以外から直接呼ばれた場合（``sender()`` が None）は True を返す。
    """
    sender = receiver.sender()
    return sender is None or sender is current


__all__ = ["FunctionWorker", "finished_thread_is_current", "start_worker"]
