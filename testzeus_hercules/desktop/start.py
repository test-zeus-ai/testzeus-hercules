"""An interactive start: the start screen, the tester's yes, the Stop control and Ctrl+C.

Ctrl+C shuts the dispatch gate at once and then cancels the run; a second Ctrl+C ends Hercules without waiting.
"""

from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from typing import Callable, Iterator, Mapping, TextIO

from testzeus_hercules.desktop.gate import DispatchGate
from testzeus_hercules.desktop.grant import DesktopGrant, StartScreen
from testzeus_hercules.desktop.lock import DesktopLock, lock_path
from testzeus_hercules.desktop.profiles import resolve_profile
from testzeus_hercules.desktop.providers import provider_for
from testzeus_hercules.desktop.stop import stop_control


def is_interactive(stdin: TextIO | None) -> bool:
    """Whether a person can answer on ``stdin``."""
    try:
        return stdin is not None and stdin.isatty()
    except (OSError, ValueError):  # closed or detached
        return False


def interactive_grant(profile_name: str, *, env: Mapping[str, str], stdin: TextIO, screen: TextIO) -> DesktopGrant:
    """The grant for a run started in a terminal (:class:`~testzeus_hercules.desktop.profiles.ProfileError` when the platform has no editor)."""
    profile = resolve_profile(profile_name)
    return DesktopGrant(
        provider=provider_for(profile, env),
        profile=profile,
        lock=DesktopLock(lock_path(env)),
        stop=stop_control(profile.platform),
        confirm=lambda shown: ask(shown, stdin, screen),
    )


def start_lines(shown: StartScreen) -> list[str]:
    version = f" {shown.version}" if shown.version and shown.version not in shown.app else ""
    lines = [
        "This test will use your desktop.",
        f"  App:     {shown.app}{version}, one new document only",
        f"  Files:   {shown.folder} (fixture {shown.fixture!r})",
        f"  Model:   {shown.model}",
        "           It gets the case's steps. The document's text goes to it only for an outcome no exact check can decide. No screenshots.",
        "  Stop:    the Stop button that appears, or Ctrl+C here. Using another window also stops the test.",
    ]
    if shown.untested:
        lines.append("  Warning: this editor's adapter has never been run on a real desktop. Save your other work first.")
    return lines


def ask(shown: StartScreen, stdin: TextIO, screen: TextIO) -> bool:
    """Show the start screen and wait for Enter. Ctrl+C, end of input or any other answer is a no."""
    screen.write("\n".join(start_lines(shown)) + "\nPress Enter to start, or Ctrl+C to cancel: ")
    screen.flush()
    previous = signal.getsignal(signal.SIGINT) if threading.current_thread() is threading.main_thread() else None
    try:
        if previous is not None:
            signal.signal(signal.SIGINT, signal.default_int_handler)  # an answer is a yes or a no, not a stopped run
        answer = stdin.readline()
    except KeyboardInterrupt:
        answer = ""
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)
    if answer in ("\n", "\r\n"):
        return True
    screen.write("\nNot started.\n")
    return False


@contextmanager
def ctrl_c_stops(gate: DispatchGate, say: Callable[[str], None]) -> Iterator[None]:
    """Make the first Ctrl+C stop the desktop run, and the second end Hercules."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum: int, frame: object) -> None:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        gate.stop("stopped by the tester (Ctrl+C)")
        say("Stopping: nothing more is sent to the editor.")

    previous = signal.signal(signal.SIGINT, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
