"""Run a function on a QThread and report progress / completion back to the GUI thread."""

import gc
from typing import Any, Callable, List, Optional

import shiboken6
from PySide6.QtCore import QObject, QThread, Signal, Slot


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


class _GcPause(QObject):
    """別スレッドの処理が 1 つでも動いている間、Python の自動のごみ回収（GC）を止める（v0.14.3）。

    GC は、そのときに動いているスレッドで、Qt の部品の Python 側のオブジェクトもたどる。GUI スレッドが
    GIL を手放して部品を消している最中に、別スレッドで GC が走ると、消えかけの部品に触れてアクセス違反で
    落ちる（v0.14.2 でサムネイルの読み込みで見つけ、データセットの読み込みでも、一覧の作り直しと重ねる
    試験で 6 回中 2 回起きた）。止めている間のごみは、すべて終わったときに GUI スレッドでまとめて集める。

    GUI スレッドだけで使う（``start_worker`` も終わりの通知も GUI スレッドで動く）。
    """

    def __init__(self) -> None:
        super().__init__()
        self._threads: List[QThread] = []
        self._paused = False           # GC を止めているか（すべて終わって戻すまで True）
        self._gc_was_enabled = False   # 止める前に、自動の GC が有効だったか

    def add(self, thread: QThread) -> None:
        # 「止めているか」は、スレッドの一覧の空き具合では決めない。前の処理が終わってから、戻す処理
        # （_on_thread_finished。GUI スレッドに届く）が動くまでの間に次の処理を始めると、一覧は空でも GC は
        # 止まったまま。そこで「止める前も止まっていた」と覚えると、GC が戻らなくなっていた（v0.14.4）
        self._forget_finished_threads()
        if not self._paused:
            self._paused = True
            self._gc_was_enabled = gc.isenabled()
            gc.disable()
        self._threads.append(thread)
        # 呼び出し側の後片付け（on_thread_finished）より後につなぐ。worker を手放したあとで集めるため
        thread.finished.connect(self._on_thread_finished)

    @property
    def running(self) -> int:
        """まだ終わっていないスレッドの数。"""
        self._forget_finished_threads()
        return len(self._threads)

    def _forget_finished_threads(self) -> None:
        # 送り手（sender()）では見分けない。スレッドの後片付け（deleteLater）が先に動くと、送り手が分からない
        self._threads = [t for t in self._threads if shiboken6.isValid(t) and not t.isFinished()]

    @Slot()
    def _on_thread_finished(self) -> None:
        self._forget_finished_threads()
        if self._threads or not self._paused:
            return
        self._paused = False
        if self._gc_was_enabled:
            # 止めていた間にたまった若いごみは、ここ（GUI スレッド）ですぐ集める。
            # 全部の世代（gc.collect()）は集めない。データが多いと 1 回 0.2 秒ほどかかり、その間は画面が止まる
            # （1 万枚で、スクロールのたびのサムネイルの読み込みのあとに引っかかった。v0.15）。古い世代は、
            # Python の自動の GC に任せる。自動の GC が走るのは、別スレッドの処理が 1 つも動いていない間
            # （動いている間は、ここで止めている）なので、GUI スレッドで走る。
            # v0.14.2 で「戻すだけだと、ほかのスレッドの処理中にまとめて集めて落ちた」のは、GC をサムネイルの
            # 読み込み中だけ止めていたため。v0.14.3 からは、すべての別スレッドの処理の間止めている。
            gc.enable()
            gc.collect(1)


_gc_pause: Optional[_GcPause] = None


def _get_gc_pause() -> _GcPause:
    """アプリで共通の _GcPause（GUI スレッドで作るので、終わりの通知も GUI スレッドで受け取る）。"""
    global _gc_pause
    if _gc_pause is None:
        _gc_pause = _GcPause()
    return _gc_pause


def running_worker_count() -> int:
    """``start_worker`` で始めて、まだ終わっていないスレッドの数（GUI スレッドで呼ぶ）。"""
    return _get_gc_pause().running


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

    Python's automatic garbage collection is paused while any worker started here is
    running, and resumed (with a collection) on the GUI thread when the last one ends.
    See :class:`_GcPause` for why. Call this on the GUI thread.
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
    _get_gc_pause().add(thread)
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


__all__ = ["FunctionWorker", "finished_thread_is_current", "running_worker_count", "start_worker"]
