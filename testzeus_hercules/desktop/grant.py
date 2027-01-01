"""What an interactive start hands to a desktop run: the tester's permission to use their desktop, and their Stop.

Only ``hercules run`` in a terminal makes one (see :mod:`~testzeus_hercules.desktop.start`). A run without a grant,
such as a daemon worker's or a coding agent's, refuses a desktop case before it touches anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from testzeus_hercules.desktop.contracts import DesktopProvider
from testzeus_hercules.desktop.gate import DispatchGate
from testzeus_hercules.desktop.lock import DesktopLock
from testzeus_hercules.desktop.profiles import EditorProfile
from testzeus_hercules.desktop.session import DesktopLimits

NOT_INTERACTIVE = (
    "a desktop case works on the tester's own desktop, so it starts only from `hercules run` in a terminal, with the tester present " "(not from the UI, the daemon, a coding agent, CI or a pipe)"
)
NOT_ENABLED = "desktop tests are a limited preview and are off: turn them on with HERCULES_DESKTOP=1, or desktop.enabled: true in .hercules/config.yaml"


@dataclass(frozen=True)
class StartScreen:
    """What the tester sees and agrees to before the run starts."""

    app: str
    version: str
    untested: bool
    folder: str
    fixture: str
    model: str
    checks: tuple[str, ...] = ()


class StopControl(Protocol):
    """A visible Stop that works without the model, the run's event loop or the terminal."""

    def show(self, on_stop: Callable[[str], None]) -> str:
        """Show it, and say where it is; :class:`~testzeus_hercules.desktop.contracts.DesktopSetupError` when it cannot be shown."""

    def hide(self) -> None: ...


@dataclass
class DesktopGrant:
    provider: DesktopProvider
    profile: EditorProfile
    lock: DesktopLock
    stop: StopControl
    confirm: Callable[[StartScreen], bool]
    gate: DispatchGate = field(default_factory=DispatchGate)
    # Where the case's steps go to be read (the run's mode line), for the start screen.
    model: str = "no model"
    limits: DesktopLimits = field(default_factory=DesktopLimits)
    # Tells the tester something while the run goes on (where the Stop control is).
    tell: Callable[[str], None] = lambda line: None
