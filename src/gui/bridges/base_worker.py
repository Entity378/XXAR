import weakref
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtProperty, pyqtSignal, pyqtSlot

from src.gui import alert_dialogs
from src.system.localization import localized
from src.system.logger import get_logger

logger = get_logger(__name__)


# Every live WorkerRegistry registers itself here so shutdown_all_workers can join them at app exit.
_registries: "list[weakref.ref]" = []


class BaseWorker(QThread):
    # Shared base for every background QThread in the app.
    # Subclasses implement work(); run() is the never-die-silently backstop that always reports failure.
    error = pyqtSignal(str)
    # Lifecycle signal the registry keys off, kept separate from any domain 'finished' a subclass may declare.
    # Always fires once run() returns, so deleteLater/slot-clear never depend on a shadowed signal name.
    workerFinished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None

    def work(self):
        raise NotImplementedError

    def run(self):
        try:
            self.work()
        except Exception as e:
            logger.exception(f"[{type(self).__name__}] unhandled worker error")
            self.error.emit(str(e))
        finally:
            self.workerFinished.emit()

    def set_process(self, process):
        # Register a child process so cancel() kills it instead of orphaning it.
        self._process = process

    def is_cancelled(self) -> bool:
        return self.isInterruptionRequested()

    def cancel(self):
        # Cooperative cancel: request interruption and terminate any registered child process.
        self.requestInterruption()
        process = self._process
        if process is not None:
            try:
                if process.poll() is None:
                    process.terminate()
            except Exception:
                logger.exception(f"[{type(self).__name__}] failed to terminate child process")


class FunctionWorker(BaseWorker):
    # Runs an arbitrary callable off the GUI thread; the callable reports its own results/signals.
    # An optional threading.Event is set by cancel() so a function that polls it stops on shutdown too.
    def __init__(self, function, cancel_event=None, parent=None):
        super().__init__(parent)
        self._fn = function
        self._cancel_event = cancel_event

    def work(self):
        self._fn()

    def cancel(self):
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().cancel()


class WorkerRegistry(QObject):
    # One per bridge/connector: tracks live workers by name.
    # Guards double-start, frees each on finish (deleteLater + slot clear), and joins them on shutdown.

    def __init__(self, owner_name: str = ""):
        super().__init__()
        self._owner_name = owner_name or "workers"
        self._workers: dict[str, QThread] = {}
        self._game_lock_holders: set = set()
        self._on_done: dict[str, Callable] = {}
        _registries.append(weakref.ref(self))

    def is_running(self, name: str) -> bool:
        worker = self._workers.get(name)
        if worker is None:
            return False
        try:
            return worker.isRunning()
        except RuntimeError:
            # The C++ object was already deleted by deleteLater; the Python ref is stale.
            self._workers.pop(name, None)
            return False

    def get(self, name: str) -> QThread | None:
        return self._workers.get(name)

    def start(self, name: str, worker: QThread, holds_game_lock: bool = False, on_done: Callable | None = None) -> bool:
        # Refuse to start over a still-running worker; the caller should report "busy".
        # Returns True if the worker was started; on_done then runs on the GUI thread once it has finished.

        # A worker born on another thread cannot be reparented here, so Qt leaves it unowned.
        # Dropping the Python reference then frees a live QThread: qFatal, process gone, no log.
        if QThread.currentThread() is not self.thread():
            logger.error(f"[{self._owner_name}] worker '{name}' started from a foreign thread; it will run unparented")

        if self.is_running(name):
            logger.debug(f"[{self._owner_name}] worker '{name}' already running; start refused")
            return False
        if holds_game_lock and game_lock_holder(skip_current_thread=False) is not None:
            logger.debug(f"[{self._owner_name}] worker '{name}' refused; game lock held by '{game_lock_holder(False)}'")
            return False
        # Set the worker's parent so it is not destroyed while it is still running.
        worker.setParent(self)
        worker.setObjectName(name)
        # Keyed off workerFinished (not finished) so a subclass that shadows finished still cleans up.
        worker.workerFinished.connect(self._on_finished)
        self._workers[name] = worker
        if holds_game_lock:
            self._game_lock_holders.add(name)
        if on_done is not None:
            self._on_done[name] = on_done
        worker.start()
        if holds_game_lock:
            game_write_state().refresh()
        return True

    def _on_finished(self):
        worker = self.sender()
        if worker is None:
            return
        worker.deleteLater()
        name = worker.objectName()
        # Only drop the slot if the finished worker is still the one we hold.
        # A stale (superseded) worker must not clear the pointer to the live one.
        if self._workers.get(name) is worker:
            # run() has returned but the thread may not have terminated yet.
            # An unparented worker is owned by this reference alone, so dropping it now would destroy it live.
            worker.wait()
            self._workers.pop(name, None)
            self._game_lock_holders.discard(name)
            on_done = self._on_done.pop(name, None)
            try:
                # Before busyChanged: a write queued on it (a GameBanana install) must not take the lock first.
                if on_done is not None:
                    on_done()
            except Exception:
                logger.exception(f"[{self._owner_name}] completion of '{name}' failed")
            finally:
                # Unconditional: a game_lock_holder() call may already have dropped this holder as finished.
                game_write_state().refresh()

    def start_write(self, name: str, worker: QThread, notify: Callable, on_done: Callable | None = None) -> bool:
        # A game-file write holds the game lock, and a refused one tells the user through notify(title, message, sticker).
        if self.start(name, worker, holds_game_lock=True, on_done=on_done):
            return True
        logger.warning(f"[{self._owner_name}] write '{name}' refused: game lock held by '{game_lock_holder(False)}'")
        notify(*alert_dialogs.write_in_progress())
        return False

    def cancel(self, name: str):
        worker = self._workers.get(name)
        if worker is None:
            return
        try:
            worker.cancel() if hasattr(worker, "cancel") else worker.requestInterruption()
        except RuntimeError:
            self._workers.pop(name, None)

    def running_game_lock_holder(self, skip_current_thread: bool = True) -> str | None:
        # A holder never blocks itself: what it calls on its own thread is part of that same operation.
        # Taking the lock ignores that, so a holder's thread can never open a second one.
        current = QThread.currentThread() if skip_current_thread else None
        for name in list(self._game_lock_holders):
            if not self.is_running(name):
                self._game_lock_holders.discard(name)
                continue
            if self._workers.get(name) is not current:
                return name
        return None

    def shutdown(self, timeout_ms: int = 3000):
        # Cancel, quit, and join every live worker so none is destroyed mid-run.
        # A game-file write is waited out with no deadline, since a cut Apply leaves only some of its pcks rewritten.
        for name, worker in list(self._workers.items()):
            try:
                if not worker.isRunning():
                    continue
                if name in self._game_lock_holders:
                    logger.info(f"[{self._owner_name}] waiting for '{name}' to finish writing game files")
                    worker.quit()
                    while not worker.wait(5000):
                        logger.info(f"[{self._owner_name}] '{name}' is still writing, waiting")
                    continue
                worker.cancel() if hasattr(worker, "cancel") else worker.requestInterruption()
                worker.quit()
                if not worker.wait(timeout_ms):
                    logger.warning(f"[{self._owner_name}] worker '{name}' did not stop within {timeout_ms}ms")
            except RuntimeError:
                pass
        self._workers.clear()
        self._game_lock_holders.clear()
        self._on_done.clear()


def shutdown_all_workers(timeout_ms: int = 3000):
    # Join every registry's workers; call once from QApplication.aboutToQuit.
    for ref in list(_registries):
        registry = ref()
        if registry is None:
            continue
        try:
            registry.shutdown(timeout_ms)
        except Exception:
            logger.exception("worker registry shutdown failed")


def refuse_if_writing(notify: Callable) -> bool:
    # Backstop for the locked inputs: a slot that changes shared state does nothing while a game write runs.
    if game_lock_holder() is None:
        return False
    notify(*alert_dialogs.write_in_progress())
    return True


def refuse_missing_wem(replacements: dict, notify: Callable) -> bool:
    for entries in replacements.values():
        for replacement in entries.values():
            if not Path(replacement["wem_path"]).exists():
                notify("", localized("A staged WEM is missing on disk: %1", replacement["wem_path"]))
                return True
    return False


def report_finished_write(bridge, summary: dict, text: str):
    if summary["failed_pcks"]:
        bridge.errorOccurred.emit("", summary["failed_pcks_text"])
    else:
        bridge.toastRequested.emit(text)


def game_lock_holder(skip_current_thread: bool = True) -> str | None:
    # Name of the live worker holding the game lock, or None.
    # Game switches and game-file writes hold it, so they can never interleave.
    for ref in list(_registries):
        registry = ref()
        if registry is None:
            continue
        name = registry.running_game_lock_holder(skip_current_thread)
        if name is not None:
            return name
    return None


class GameWriteState(QObject):
    # The game lock as a QML property: every XXAR input locks itself while busy is true.
    busyChanged = pyqtSignal()
    progressChanged = pyqtSignal()
    progressReported = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self._busy = False
        self._progress = -1
        self.progressReported.connect(self._set_progress)

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @pyqtProperty(int, notify=progressChanged)
    def progress(self):
        return self._progress

    @pyqtSlot(int)
    def _set_progress(self, percent):
        self._progress = percent
        self.progressChanged.emit()

    def refresh(self):
        busy = game_lock_holder(skip_current_thread=False) is not None
        if busy != self._busy:
            self._busy = busy
            self._set_progress(-1)
            self.busyChanged.emit()


_game_write_state = None


def game_write_state() -> GameWriteState:
    # Created on the GUI thread by application.py before any write can start.
    global _game_write_state
    if _game_write_state is None:
        _game_write_state = GameWriteState()
    return _game_write_state
