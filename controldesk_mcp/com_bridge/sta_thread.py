"""Single-Apartment-Thread (STA) gateway for all COM calls.

Rules (non-negotiable):
- All COM objects MUST be created and used on the STA thread only.
- Never await inside the STA thread body.
- pythoncom.PumpWaitingMessages() is called between queue items.
- CoInitialize / CoUninitialize bracket the thread body.
"""

from __future__ import annotations

import concurrent.futures
import queue
import threading
import time
from contextvars import Context, copy_context
from dataclasses import dataclass, field
from typing import Any, Callable

from controldesk_mcp.com_bridge.errors import BridgeBusyError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)

# Seconds between queue polls — keeps the message pump responsive without busy-waiting.
_QUEUE_POLL_INTERVAL: float = 0.05

_ABANDONED_HINT = (
    "This call did not run. An earlier call timed out and is still running in ControlDesk, which may be "
    "waiting for a dialog that a person must close. Read controldesk://server/connection-status; retry "
    "once com_thread.busy is false."
)


class StaCall(concurrent.futures.Future[Any]):
    """Future of one STA call that records when the call started running."""

    def __init__(self, operation: str = "") -> None:
        super().__init__()
        self.operation = operation
        self.started_at: float | None = None
        self.abandoned = False

    def mark_started(self) -> bool:
        """Move to RUNNING and record the start time; False if cancelled while queued."""
        if not self.set_running_or_notify_cancel():
            return False
        self.started_at = time.monotonic()
        return True

    def running_for_s(self) -> float:
        """Seconds since the call started running; 0 if it has not started."""
        return 0.0 if self.started_at is None else time.monotonic() - self.started_at


def _operation_name(fn: Callable[..., Any]) -> str:
    target = getattr(fn, "func", fn)  # unwrap functools.partial
    return getattr(target, "__qualname__", None) or type(target).__name__


@dataclass
class _Task:
    """Work item submitted to the STA thread."""

    fn: Callable[..., Any]
    args: tuple[Any, ...]
    future: StaCall = field(default_factory=StaCall)
    context: Context = field(default_factory=copy_context)


class STAThread:
    """Dedicated Windows STA thread that owns all COM objects.

    Submit work via :meth:`submit`; never call COM directly from asyncio.
    """

    def __init__(self) -> None:
        self._queue: queue.Queue[_Task | None] = queue.Queue()
        # Daemon: a COM call that never returns (e.g. behind a modal dialog) must not keep
        # the process alive after shutdown; stop() still ends the thread cleanly otherwise.
        self._thread = threading.Thread(target=self._run, name="sta-com", daemon=True)
        self._lock = threading.Lock()
        self._current: StaCall | None = None

    def start(self) -> None:
        """Start the STA thread. Call once at server startup."""
        self._thread.start()
        _log.info("STA thread started (tid=%s)", self._thread.ident)

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the STA thread gracefully. Blocks until the thread exits."""
        self._queue.put(None)  # sentinel
        self._thread.join(timeout=timeout)
        if self._thread.is_alive():
            _log.warning("STA thread did not stop within %.1f s", timeout)
        else:
            _log.info("STA thread stopped")

    def submit(self, fn: Callable[..., Any], *args: Any) -> StaCall:
        """Schedule ``fn(*args)`` on the STA thread and return its :class:`StaCall`.

        Raises:
            BridgeBusyError: A call whose caller timed out still occupies the
                thread, so this call would only wait behind it. It is not queued.
        """
        with self._lock:
            current = self._current
            if current is not None and current.abandoned:
                raise BridgeBusyError(
                    f"COM call was not started: an earlier call ({current.operation}) timed out and has "
                    f"occupied the COM thread for {current.running_for_s() * 1000:.0f} ms",
                    recovery_hint=_ABANDONED_HINT,
                )
            task = _Task(fn=fn, args=args, future=StaCall(_operation_name(fn)))
            self._queue.put(task)
        return task.future

    def abandon(self, call: StaCall) -> None:
        """Record that *call*'s caller stopped waiting; later submits fail fast until it finishes."""
        with self._lock:
            if call is self._current and not call.done():
                call.abandoned = True
                _log.warning("COM call %s abandoned after timeout; it still occupies the COM thread", call.operation)

    def status(self) -> dict[str, object]:
        """Return what the thread is running, from in-memory state only."""
        with self._lock:
            current = self._current
        if current is None:
            return {"busy": False}
        return {
            "busy": True,
            "operation": current.operation,
            "running_ms": round(current.running_for_s() * 1000),
            "abandoned": current.abandoned,
        }

    def _set_current(self, call: StaCall | None) -> None:
        with self._lock:
            finished = self._current
            self._current = call
        if finished is not None and finished.abandoned:
            _log.warning(
                "Abandoned COM call %s finished after %.0f ms; the COM thread is free",
                finished.operation,
                finished.running_for_s() * 1000,
            )

    # ── Thread body ────────────────────────────────────────────────────────────

    def _run(self) -> None:
        """STA thread body: CoInitialize → pump+drain loop → CoUninitialize."""
        pythoncom = self._co_initialize()
        _log.debug("STA thread: message pump running")
        try:
            while True:
                self._pump(pythoncom)
                try:
                    task = self._queue.get(timeout=_QUEUE_POLL_INTERVAL)
                except queue.Empty:
                    continue

                if task is None:  # shutdown sentinel
                    break

                with self._lock:
                    started = task.future.mark_started()
                    if started:
                        self._current = task.future
                if not started:
                    task.context.run(_log.debug, "STA: skipping cancelled queued call")
                    continue

                try:
                    result = task.context.run(task.fn, *task.args)
                    try:
                        task.future.set_result(result)
                    except concurrent.futures.InvalidStateError:
                        # Future was cancelled by the asyncio timeout — discard result.
                        task.context.run(_log.debug, "STA: discarding result for cancelled future")
                except Exception as exc:  # noqa: BLE001
                    try:
                        task.future.set_exception(exc)
                    except concurrent.futures.InvalidStateError:
                        # Future was cancelled by the asyncio timeout — discard exception.
                        task.context.run(_log.debug, "STA: discarding exception for cancelled future")
                finally:
                    self._set_current(None)
        finally:
            self._co_uninitialize(pythoncom)

    @staticmethod
    def _co_initialize() -> Any:
        try:
            import pythoncom  # noqa: PLC0415

            pythoncom.CoInitialize()
            _log.debug("STA thread: CoInitialize OK")
            return pythoncom
        except ImportError:
            _log.warning("pythoncom not available — COM calls will fail on this platform")
            return None

    @staticmethod
    def _co_uninitialize(pythoncom: Any) -> None:
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
                _log.debug("STA thread: CoUninitialize OK")
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _pump(pythoncom: Any) -> None:
        if pythoncom is not None:
            try:
                pythoncom.PumpWaitingMessages()
            except Exception:  # noqa: BLE001
                pass


# ── Module-level singleton ─────────────────────────────────────────────────────

_sta_thread: STAThread | None = None


def get_sta_thread() -> STAThread:
    """Return the active :class:`STAThread`. Raises if :func:`startup` was not called."""
    if _sta_thread is None:
        msg = "STA thread not started. Call startup() first."
        raise RuntimeError(msg)
    return _sta_thread


def startup() -> None:
    """Create and start the global STA thread. Idempotent."""
    global _sta_thread  # noqa: PLW0603
    if _sta_thread is None:
        _sta_thread = STAThread()
        _sta_thread.start()


def shutdown(timeout: float = 5.0) -> None:
    """Stop and discard the global STA thread, waiting up to *timeout* seconds. Idempotent."""
    global _sta_thread  # noqa: PLW0603
    if _sta_thread is not None:
        _sta_thread.stop(timeout=timeout)
        _sta_thread = None
