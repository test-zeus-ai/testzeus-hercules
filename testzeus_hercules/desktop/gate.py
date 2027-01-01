"""The dispatch gate: every action passes it, and nothing passes once it is shut.

Stop, Ctrl+C, a cancelled run or a takeover shuts it for good; the run must be started again. Shutting and letting
an action through take the same lock, so an action is either let through before Stop or refused after it. An action
already on its way may finish: its outcome is recorded, or ``unknown``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal

from testzeus_hercules.desktop.contracts import AccessLost, StaleObservation, UncertainDispatch, UnsupportedControl


class GateShut(RuntimeError):
    """The action was not dispatched: the run has been stopped or taken over."""


@dataclass
class Dispatch:
    """One action that was let through."""

    number: int
    step: int
    operation: str
    at_s: float
    outcome: Literal["in_flight", "done", "not_needed", "not_sent", "failed", "unknown"] = "in_flight"
    took_ms: int | None = None
    why: str | None = None  # not sent: what the adapter found instead

    def record(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "step": self.step,
            "operation": self.operation,
            "at_s": round(self.at_s, 3),
            "outcome": self.outcome,
            "took_ms": self.took_ms,
            **({"why": self.why} if self.why else {}),
        }


class DispatchGate:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        # Reentrant: Ctrl+C may shut the gate from a signal handler that interrupted a thread holding the lock.
        self._lock = threading.RLock()
        self._clock = clock
        self._started = clock()
        self._listeners: list[Callable[[str], None]] = []
        self.dispatches: list[Dispatch] = []
        self.reason: str | None = None
        self.by_tester = False
        self.shut_at_s: float | None = None
        self.acknowledged_ms: int | None = None

    @property
    def is_shut(self) -> bool:
        return self.reason is not None

    def on_stop(self, listener: Callable[[str], None]) -> None:
        """Call ``listener`` when the tester stops the run (at once when they already have)."""
        with self._lock:
            self._listeners.append(listener)
            stopped = self.reason if self.by_tester else None
        if stopped is not None:
            listener(stopped)

    def stop(self, reason: str) -> None:
        """The tester's Stop: shut the gate first, then cancel whatever is pending."""
        if self._shut(reason, by_tester=True):
            for listener in tuple(self._listeners):
                listener(reason)

    def shut(self, reason: str) -> None:
        """A takeover, or the end of the run."""
        self._shut(reason, by_tester=False)

    def _shut(self, reason: str, *, by_tester: bool) -> bool:
        with self._lock:
            if self.reason is not None:
                return False
            self.reason, self.by_tester = reason, by_tester
            self.shut_at_s = self._clock() - self._started
            return True

    def acknowledge(self) -> None:
        """The run has seen that the gate is shut and dispatches nothing more."""
        if self.shut_at_s is not None and self.acknowledged_ms is None:
            self.acknowledged_ms = int((self._clock() - self._started - self.shut_at_s) * 1000)

    def dispatch(self, step: int, operation: str, action: Callable[[], bool | None]) -> Dispatch:
        """Let ``action`` through and run it, or raise :class:`GateShut`. An action that returns False had nothing to send."""
        with self._lock:
            if self.reason is not None:
                raise GateShut(self.reason)
            entry = Dispatch(len(self.dispatches) + 1, step, operation, self._clock() - self._started)
            self.dispatches.append(entry)
        began = self._clock()
        try:
            sent = action()
        except UncertainDispatch:
            entry.outcome = "unknown"
            raise
        except (AccessLost, StaleObservation, UnsupportedControl) as exc:  # the adapter found nothing safe to act on
            entry.outcome, entry.why = "not_sent", str(exc)
            raise
        except BaseException:
            entry.outcome = "failed"
            raise
        else:
            entry.outcome = "not_needed" if sent is False else "done"
        finally:
            entry.took_ms = int((self._clock() - began) * 1000)
        return entry

    def record(self) -> dict[str, Any]:
        return {
            "dispatches": [entry.record() for entry in self.dispatches],
            "shut": self.reason,
            "by_tester": self.by_tester,
            "shut_at_s": None if self.shut_at_s is None else round(self.shut_at_s, 3),
            "acknowledged_ms": self.acknowledged_ms,
        }
