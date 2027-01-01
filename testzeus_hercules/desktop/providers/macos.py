"""TextEdit on macOS, through the Accessibility interface (AX).

Its trials have passed on macOS 26 (see bench/desktop/README.md for where). TextEdit saves a changed document by itself when it
loses the focus, so the run's own file may change after a takeover without Hercules having sent anything.

TextEdit is one process with a window per document, shared with the tester's other documents. The run's window is the
one whose ``AXDocument`` is the run's file. Text goes into that window's text area; Save is the File menu's own
item, which acts on the window in front, so it is used only while that is the run's; closing presses that window's own
close button. TextEdit is never quit, and its preferences are never changed: a ``.txt`` file opens as plain text.
"""

from __future__ import annotations

import os
import platform
import subprocess
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol
from urllib.parse import unquote, urlsplit

from testzeus_hercules.desktop.contracts import AccessLost, Check, Control, DesktopSetupError, NotInFront, Observation, Probe, StaleObservation, UncertainDispatch, UnsupportedControl, not_stopped
from testzeus_hercules.desktop.stop import window_check

BUNDLE = "com.apple.TextEdit"
_MAX_NODES = 1000


class AxGone(Exception):
    """The element no longer answers."""


class Ax(Protocol):
    """The part of macOS the adapter uses. Elements are opaque."""

    version: str

    def app_version(self, bundle: str) -> str: ...
    def trusted(self) -> bool: ...
    def locked(self) -> bool: ...
    def pid(self, bundle: str) -> int | None: ...
    def running(self, pid: int) -> bool: ...
    def application(self, pid: int) -> Any: ...
    def get(self, element: Any, name: str) -> Any: ...
    def set_range(self, element: Any, start: int, length: int) -> None: ...
    def set_text(self, element: Any, name: str, text: str) -> None: ...
    def press(self, element: Any) -> None: ...
    def same(self, one: Any, other: Any) -> bool: ...
    def open(self, bundle: str, path: Path) -> None: ...


class MacProvider:
    def __init__(self, ax: Ax | None = None) -> None:
        self._ax = ax
        self._path: Path | None = None
        self._pid: int | None = None  # the TextEdit that showed the run's document
        self._snapshots = 0

    # ------------------------------------------------------------------ the machine

    def probe(self) -> Probe:
        system = f"macOS {platform.mac_ver()[0] or 'unknown'} ({platform.machine()})"
        try:
            ax = self._connect()
        except ImportError:
            from testzeus_hercules.desktop.providers import INSTALL_HINT

            return Probe(system, "", "Apple Accessibility", (Check("driver", False, "the desktop extra is not installed", INSTALL_HINT),))
        checks = [Check("driver", True, ax.version)]
        checks.append(
            Check("user", False, "Hercules runs as root; a desktop test needs a standard user", "start it without sudo")
            if os.geteuid() == 0 and not self._fake
            else Check("user", True, "a standard user")
        )
        checks.append(
            Check("permission", True, "the Accessibility permission is given")
            if ax.trusted()
            else Check("permission", False, "your terminal has no Accessibility permission", "System Settings > Privacy & Security > Accessibility: turn on your terminal app, then open it again")
        )
        checks.append(Check("session", False, "the desktop is locked", "unlock it and run again") if ax.locked() else Check("session", True, "the desktop is unlocked"))
        checks.append(window_check())
        return Probe(system, ax.app_version(BUNDLE), ax.version, tuple(checks))

    @property
    def _fake(self) -> bool:
        return not isinstance(self._ax, PyObjCAx)

    def _connect(self) -> Ax:
        if self._ax is None:
            self._ax = PyObjCAx()
        return self._ax

    # ------------------------------------------------------------------ the document

    def launch(self, path: Path, private_dir: Path) -> None:
        self._path, self._pid = path, None
        try:
            self._connect().open(BUNDLE, path)
        except (OSError, subprocess.SubprocessError) as exc:
            raise DesktopSetupError(f"TextEdit could not open the document ({type(exc).__name__})") from None

    def observe(self) -> Observation:
        self._snapshots += 1
        try:
            return self._read()
        except AxGone:
            raise StaleObservation("TextEdit's controls changed while they were read") from None

    def _read(self) -> Observation:
        ax = self._connect()
        if not ax.trusted():
            raise AccessLost("the Accessibility permission was taken back")
        pid = self._textedit(ax)
        if pid is None:
            return Observation(snapshot=self._snapshots, alive=self._pid is None, locked=ax.locked())
        app = ax.application(pid)
        ours = self._ours(ax, app)
        if not ours:
            return Observation(snapshot=self._snapshots, alive=True, pid=pid, locked=ax.locked())
        window = ours[0]
        self._pid = pid
        areas = [item for item, role in self._walk(ax, window) if role == "AXTextArea"]
        sheets = [item for item in ax.get(window, "AXChildren") or () if ax.get(item, "AXRole") == "AXSheet"]
        focused = ax.get(app, "AXFocusedWindow")
        in_front = bool(ax.get(app, "AXFrontmost")) and focused is not None
        dialog = None
        if sheets:
            dialog = str(ax.get(sheets[0], "AXTitle") or "a sheet")
        elif in_front and not ax.same(focused, window) and ax.get(focused, "AXSubrole") in ("AXDialog", "AXSystemDialog"):
            dialog = str(ax.get(focused, "AXTitle") or "a dialog")
        text = ax.get(areas[0], "AXValue") if len(areas) == 1 else None
        return Observation(
            snapshot=self._snapshots,
            alive=True,
            pid=pid,
            window="the run's window",
            document=str(self._path),
            foreground=in_front and ax.same(focused, window),
            modal=dialog,
            locked=ax.locked(),
            ambiguous=f"{len(ours)} windows of the document" if len(ours) > 1 else f"{len(areas)} text areas" if len(areas) > 1 else None,
            text=str(text).replace("\r\n", "\n") if text is not None else None,
            controls=(Control("window", self._path.name if self._path else ""), *(Control("text area", "the run's document") for _ in areas)),
        )

    def _ours(self, ax: Ax, app: Any) -> list[Any]:
        return [window for window in ax.get(app, "AXWindows") or () if self._is_ours(ax.get(window, "AXDocument"))]

    def _is_ours(self, url: Any) -> bool:
        if not url or self._path is None:
            return False
        parts = urlsplit(str(url))
        return parts.scheme == "file" and os.path.realpath(unquote(parts.path)) == os.path.realpath(self._path)

    @staticmethod
    def _walk(ax: Ax, window: Any) -> Iterator[tuple[Any, str]]:
        queue, seen = [window], 0
        while queue:
            item = queue.pop(0)
            seen += 1
            if seen > _MAX_NODES:
                raise UnsupportedControl("TextEdit's window has more controls than expected")
            yield item, str(ax.get(item, "AXRole") or "")
            queue.extend(ax.get(item, "AXChildren") or ())

    def _in_front(self) -> tuple[Ax, Any, Any]:
        """TextEdit and the run's window, which must be in front."""
        ax = self._connect()
        try:
            pid = self._textedit(ax)
            app = ax.application(pid) if pid is not None else None
            ours = self._ours(ax, app) if app is not None else []
            focused = ax.get(app, "AXFocusedWindow") if app is not None else None
            if app is None or not ax.get(app, "AXFrontmost"):
                raise NotInFront("another app is in front")
            if len(ours) != 1 or focused is None:  # TextEdit cannot say now: the next look decides
                raise StaleObservation("TextEdit's windows changed")
            if not ax.same(focused, ours[0]):
                raise NotInFront("another TextEdit window is in front")
        except AxGone:
            raise StaleObservation("TextEdit's controls changed") from None
        return ax, app, ours[0]

    def _last_look(self, allowed: Callable[[], bool]) -> None:
        """Right before sending: the run's window is still in front, and the run was not stopped."""
        self._in_front()
        not_stopped(allowed)

    def _area(self) -> tuple[Ax, Any]:
        """The text area of the run's window, which must be in front."""
        ax, _, window = self._in_front()
        try:
            areas = [item for item, role in self._walk(ax, window) if role == "AXTextArea"]
        except AxGone:
            raise StaleObservation("TextEdit's controls changed") from None
        if len(areas) != 1:
            raise UnsupportedControl(f"TextEdit shows {len(areas)} text areas; exactly one is needed")
        return ax, areas[0]

    def replace(self, seen: Observation, start: int, end: int, text: str, allowed: Callable[[], bool]) -> None:
        ax, area = self._area()
        try:
            now = ax.get(area, "AXValue")
        except AxGone:
            raise StaleObservation("TextEdit's text area changed") from None
        if now is None or str(now).replace("\r\n", "\n") != seen.text:
            raise StaleObservation("the text changed since it was read")
        first, last = _units(seen.text[:start]), _units(seen.text[:end])
        self._last_look(allowed)
        try:
            ax.set_range(area, first, last - first)
        except AxGone:
            raise UnsupportedControl("TextEdit's text area does not take a selection") from None  # nothing was changed
        self._last_look(allowed)
        _sent(lambda: ax.set_text(area, "AXSelectedText", text))

    def save(self, seen: Observation, allowed: Callable[[], bool]) -> bool:
        ax, app, _ = self._in_front()
        try:
            menus = [item for item in ax.get(ax.get(app, "AXMenuBar"), "AXChildren") or () if ax.get(item, "AXTitle") == "File"]
            items = [item for menu in menus for group in ax.get(menu, "AXChildren") or () for item in ax.get(group, "AXChildren") or () if ax.get(item, "AXTitle") == "Save"]
            # A document without changes has its Save item turned off: it is saved already.
            usable = [item for item in items if ax.get(item, "AXEnabled") is not False]
        except AxGone:
            raise StaleObservation("TextEdit's menu changed") from None
        if len(items) != 1:
            raise UnsupportedControl("TextEdit's File menu has no single Save item (this preview needs English labels)")
        if not usable:
            return False
        self._last_look(allowed)  # Save acts on the window in front, and finding it in the menus took a moment
        _sent(lambda: ax.press(usable[0]))
        return True

    def close_document(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        ax, _, window = self._in_front()
        try:
            button = ax.get(window, "AXCloseButton")
        except AxGone:
            raise StaleObservation("the run's window changed") from None
        if button is None:
            raise UnsupportedControl("the run's window has no close button")
        self._last_look(allowed)
        _sent(lambda: ax.press(button))

    def closed(self) -> bool:
        if self._pid is None:  # never seen: TextEdit may still be opening it
            return False
        ax = self._connect()
        try:
            pid = self._textedit(ax)
            return pid is None or not self._ours(ax, ax.application(pid))
        except AxGone:
            return False

    def detach(self) -> None:
        self._pid = None

    def _textedit(self, ax: Ax) -> int | None:
        """TextEdit's process: the one that showed the run's document, as long as it runs."""
        if self._pid is None:
            return ax.pid(BUNDLE)
        return self._pid if ax.running(self._pid) else None


def _units(text: str) -> int:
    """The length of ``text`` as macOS counts it: UTF-16 units."""
    return len(text.encode("utf-16-le")) // 2


def _sent(call: Any) -> None:
    """Make an acting call; an error after it left is an unknown outcome, never a reason to send it again."""
    try:
        call()
    except AxGone:
        raise UncertainDispatch("TextEdit did not confirm") from None


# ---------------------------------------------------------------------- the real macOS


class PyObjCAx:
    """The Accessibility interface, through PyObjC."""

    def __init__(self) -> None:
        import AppKit  # type: ignore[import-not-found]
        import ApplicationServices  # type: ignore[import-not-found]
        import objc  # type: ignore[import-not-found]
        import Quartz  # type: ignore[import-not-found]

        self._ax, self._appkit, self._quartz = ApplicationServices, AppKit, Quartz
        self.version = f"Apple Accessibility (PyObjC {objc.__version__})"

    def app_version(self, bundle: str) -> str:
        url = self._appkit.NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle)
        info = self._appkit.NSBundle.bundleWithURL_(url).infoDictionary() if url is not None else None
        return str((info or {}).get("CFBundleShortVersionString", ""))

    def trusted(self) -> bool:
        return bool(self._ax.AXIsProcessTrusted())

    def locked(self) -> bool:
        session = self._quartz.CGSessionCopyCurrentDictionary()
        return session is None or bool(session.get("CGSSessionScreenIsLocked", False))

    def pid(self, bundle: str) -> int | None:
        running = self._appkit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle)
        return int(running[0].processIdentifier()) if len(running) else None

    def running(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def application(self, pid: int) -> Any:
        app = self._ax.AXUIElementCreateApplication(pid)
        self._ax.AXUIElementSetMessagingTimeout(app, 5.0)
        return app

    def get(self, element: Any, name: str) -> Any:
        error, value = self._ax.AXUIElementCopyAttributeValue(element, name, None)
        if error in (-25205, -25212):  # the attribute is not supported, or has no value
            return None
        self._check(error)
        return value

    def set_range(self, element: Any, start: int, length: int) -> None:
        value = self._ax.AXValueCreate(self._ax.kAXValueCFRangeType, (start, length))
        self._check(self._ax.AXUIElementSetAttributeValue(element, "AXSelectedTextRange", value))

    def set_text(self, element: Any, name: str, text: str) -> None:
        self._check(self._ax.AXUIElementSetAttributeValue(element, name, text))

    def press(self, element: Any) -> None:
        self._check(self._ax.AXUIElementPerformAction(element, "AXPress"))

    def same(self, one: Any, other: Any) -> bool:
        return bool(one == other)

    def open(self, bundle: str, path: Path) -> None:
        with suppress(FileNotFoundError):
            subprocess.run(["/usr/bin/open", "-b", bundle, str(path)], check=True, timeout=30, stdin=subprocess.DEVNULL, capture_output=True)
            return
        raise OSError("open is missing")

    @staticmethod
    def _check(error: int) -> None:
        if error:
            raise AxGone(f"AX error {error}")
