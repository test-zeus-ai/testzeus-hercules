"""One desktop run at a time in a login session: an operating-system lock that a crash releases."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import IO, Mapping

LOCK_NAME = "hercules-desktop.lock"
_LOCKED_BYTE = 1 << 20  # Windows: past the end, so that another run can still read who holds the lock


class DesktopBusy(RuntimeError):
    """Another desktop run holds the lock; the message is safe to show."""


def lock_path(env: Mapping[str, str]) -> Path:
    """The lock file of this login session, in a folder only this user can write to."""
    runtime = env.get("XDG_RUNTIME_DIR")
    if runtime and Path(runtime).is_dir():
        return Path(runtime) / LOCK_NAME
    user = str(os.getuid()) if hasattr(os, "getuid") else (env.get("USERNAME") or "user")
    session = env.get("SESSIONNAME") or "session"  # Windows: one per login
    safe = "".join(char if char.isalnum() else "_" for char in f"{user}-{session}")
    return Path(tempfile.gettempdir()) / f"{safe}-{LOCK_NAME}"


class DesktopLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: IO[str] | None = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def acquire(self, run_id: str) -> None:
        if self.path.is_symlink():  # Windows has no O_NOFOLLOW
            raise DesktopBusy(f"the desktop lock {self.path} is a link; remove it")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        try:
            handle = os.fdopen(os.open(self.path, flags, 0o600), "r+", encoding="utf-8")
        except OSError as exc:
            raise DesktopBusy(f"the desktop lock {self.path} cannot be opened ({type(exc).__name__})") from None
        try:
            _lock(handle)
        except OSError:
            holder = _holder(handle)
            handle.close()
            raise DesktopBusy(f"another desktop run is using this login session{holder}; wait for it to end, or stop it") from None
        handle.seek(0)
        handle.truncate()
        handle.write(f"{run_id} pid {os.getpid()}\n")
        handle.flush()
        self._handle = handle

    def release(self) -> None:
        """Let the next run start. The file stays: removing it could let two runs lock two different files."""
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.close()


def _holder(handle: IO[str]) -> str:
    try:
        handle.seek(0)
        text = handle.read(200).strip()
    except OSError:
        return ""
    return f" ({text})" if text else ""


def _lock(handle: IO[str]) -> None:
    try:
        import fcntl
    except ImportError:
        import msvcrt

        os.lseek(handle.fileno(), _LOCKED_BYTE, os.SEEK_SET)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        return
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
