"""What a platform adapter promises the session: a fresh look at the run's document, and one typed action at a time.

An adapter never decides. It finds the run's own document by identity (process, window, document), says what it
sees, and performs an action on controls it addresses directly: no keystrokes, no clipboard, no screen positions.
Every call runs on one thread, in order.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Protocol


class DesktopError(RuntimeError):
    """Base of the adapter's errors; messages are safe to show (they never hold document text)."""


class DesktopSetupError(DesktopError):
    """The run could not start: a missing permission, editor or session. Nothing was typed or clicked."""


class UnsupportedControl(DesktopError):
    """The editor has no safe, unique control for the operation. Nothing was dispatched."""


class AccessLost(DesktopError):
    """The platform no longer lets the run see or use the editor (a permission was taken back, the interface ended)."""


class StaleObservation(DesktopError):
    """What was seen is no longer there; look again. Nothing was dispatched."""


class NotInFront(StaleObservation):
    """Just before acting, something else was in front: a takeover. Nothing was dispatched, and nothing may be from here on."""


class UncertainDispatch(DesktopError):
    """The action was sent, and whether it took effect is not known. Never send it again: look first."""


@dataclass(frozen=True)
class Control:
    """One control of the run's document, as evidence shows it (never the document's text)."""

    role: str
    name: str
    actions: tuple[str, ...] = ()
    states: tuple[str, ...] = ()


@dataclass(frozen=True)
class Observation:
    """One fresh look at the run's document.

    ``document`` is the document in front in the run's window, as a path or a file name; None when none is open.
    ``text`` is the editor's own text with ``\\n`` line endings; None when it could not be read.
    """

    snapshot: int
    alive: bool
    pid: int | None = None
    window: str | None = None
    document: str | None = None
    foreground: bool = False
    modal: str | None = None
    locked: bool = False
    ambiguous: str | None = None
    text: str | None = None
    controls: tuple[Control, ...] = ()


@dataclass(frozen=True)
class Check:
    """One thing ``hercules doctor`` and the start of a run look at."""

    name: str
    ok: bool
    detail: str
    fix: str | None = None


@dataclass(frozen=True)
class Probe:
    """The machine as the run finds it. ``problems`` stop the run before any input."""

    os_build: str
    editor_version: str
    driver: str
    checks: tuple[Check, ...] = ()

    @property
    def problems(self) -> tuple[Check, ...]:
        return tuple(check for check in self.checks if not check.ok)


def not_stopped(allowed: Callable[[], bool]) -> None:
    """Raise when the run was stopped while the adapter was getting ready to act. The next try finds the gate shut."""
    if not allowed():
        raise StaleObservation("the run was stopped")


class DesktopProvider(Protocol):
    """A platform adapter.

    The gate lets an action through before the adapter reads the editor again and sends it, and both the window in
    front and the tester's mind may change in between. So ``replace``, ``save`` and ``close_document`` keep one
    promise, as the last thing before anything is sent: the run's document is still in front
    (else :class:`NotInFront`), and ``allowed`` still says yes (see :func:`not_stopped`).
    """

    def probe(self) -> Probe: ...

    def launch(self, path: Path, private_dir: Path) -> None:
        """Ask the editor to open ``path``, and bind to that document only. ``private_dir`` holds the editor's own files."""

    def observe(self) -> Observation: ...

    def replace(self, seen: Observation, start: int, end: int, text: str, allowed: Callable[[], bool]) -> None:
        """Replace characters ``start`` to ``end`` of ``seen.text`` with ``text``, through the editor's text control."""

    def save(self, seen: Observation, allowed: Callable[[], bool]) -> bool:
        """Save the run's document with the editor's own Save; False when there was nothing to save, so nothing was sent."""

    def close_document(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        """Close the run's document and nothing else."""

    def closed(self) -> bool:
        """Whether the run's document is no longer open anywhere in the editor."""

    def detach(self) -> None:
        """Let go of the platform's interfaces. Never closes anything."""


OperationKind = Literal["open", "replace", "append", "save", "close", "reopen"]
