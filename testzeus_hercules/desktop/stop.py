"""The visible Stop control: it works while a model is thinking, and without the terminal.

Linux shows a notification with a Stop button, which takes no focus from the editor and needs no X11. Windows and
macOS show a small window of its own process (:mod:`~testzeus_hercules.desktop.stop_window`).
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import threading
from contextlib import suppress
from typing import Any, Callable

from testzeus_hercules.desktop.contracts import Check, DesktopSetupError
from testzeus_hercules.desktop.profiles import Platform

_NOTIFICATIONS = ("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications")
_START_TIMEOUT_S = 10.0
_POLL_S = 0.2


class WindowStop:
    """A small window with one Stop button, in its own process: a busy run cannot freeze it."""

    def __init__(self, command: tuple[str, ...] | None = None) -> None:
        # -P keeps the folder the run was started in off the import path: a file there must not run in place of a module.
        self._command = command or (sys.executable, "-P", "-m", "testzeus_hercules.desktop.stop_window")
        self._process: subprocess.Popen[str] | None = None
        self._hidden = False
        self._shown = False  # the window said so itself: a process that ended without a word showed nothing

    def show(self, on_stop: Callable[[str], None]) -> str:
        try:
            self._process = subprocess.Popen(self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError as exc:
            raise DesktopSetupError(f"the Stop window could not start ({type(exc).__name__})") from None
        answered = threading.Event()
        threading.Thread(target=self._listen, args=(self._process, answered, on_stop), name="desktop-stop", daemon=True).start()
        if not answered.wait(_START_TIMEOUT_S) or not self._shown:
            self.hide()
            raise DesktopSetupError("the Stop window could not be shown; this Python needs tkinter and a desktop session")
        return "the Hercules window on your screen"

    def _listen(self, process: subprocess.Popen[str], answered: threading.Event, on_stop: Callable[[str], None]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            if line.strip() == "ready":
                self._shown = True
                answered.set()
            elif line.strip() == "stop":
                on_stop("stopped by the tester (Stop)")
        answered.set()
        if self._shown and not self._hidden:  # closed or crashed: the tester has no Stop any more, so the run may not go on
            on_stop("the Stop window closed")

    def hide(self) -> None:
        self._hidden = True
        process, self._process = self._process, None
        if process is None:
            return
        with suppress(OSError):
            if process.stdin is not None:
                process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()


class NotificationStop:
    """A desktop notification that stays until the run ends, with a Stop button."""

    def __init__(self) -> None:
        self._done = threading.Event()
        self._id = 0
        self._thread: threading.Thread | None = None

    def show(self, on_stop: Callable[[str], None]) -> str:
        ready: list[str | None] = []
        started = threading.Event()
        self._thread = threading.Thread(target=self._serve, args=(ready, started, on_stop), name="desktop-stop", daemon=True)
        self._thread.start()
        if not started.wait(_START_TIMEOUT_S) or ready != [None]:
            self.hide()
            raise DesktopSetupError(f"the Stop notification could not be shown ({ready[0] if ready else 'no answer'})")
        return "the Hercules notification (open the notification list with the clock if its banner has closed)"

    def _serve(self, ready: list[str | None], started: threading.Event, on_stop: Callable[[str], None]) -> None:
        try:
            from jeepney import DBusAddress, MatchRule, message_bus
            from jeepney.io.blocking import open_dbus_connection

            with open_dbus_connection("SESSION") as bus:
                name, path, interface = _NOTIFICATIONS
                address = DBusAddress(path, bus_name=name, interface=interface)
                rule = MatchRule(type="signal", interface=interface, path=path)
                bus.send_and_get_reply(message_bus.AddMatch(rule), timeout=5)
                if "actions" not in self._call(bus, address, "GetCapabilities")[0]:
                    raise DesktopSetupError("this desktop's notifications have no buttons")
                with bus.filter(rule, bufsize=32) as signals:  # kept even when one arrives during a call
                    self._id = self._notify(bus, address)
                    ready.append(None)
                    started.set()
                    self._watch(bus, address, signals, on_stop)
                with suppress(Exception):
                    self._call(bus, address, "CloseNotification", "u", (self._id,))
        except Exception as exc:
            if not started.is_set():
                ready.append(str(exc) if isinstance(exc, DesktopSetupError) else type(exc).__name__)
                started.set()
            elif not self._done.is_set():
                on_stop("the Stop notification was lost")

    def _watch(self, bus: Any, address: Any, signals: Any, on_stop: Callable[[str], None]) -> None:
        from jeepney import HeaderFields

        while not self._done.is_set():
            try:
                message = bus.recv_until_filtered(signals, timeout=_POLL_S)
            except TimeoutError:
                continue
            member = message.header.fields.get(HeaderFields.member)
            if member not in ("ActionInvoked", "NotificationClosed") or not message.body or message.body[0] != self._id:
                continue
            if member == "ActionInvoked":
                on_stop("stopped by the tester (Stop)")
                return
            self._id = self._notify(bus, address)  # dismissed: the tester must keep a Stop, so show it again

    def _notify(self, bus: Any, address: Any) -> int:
        hints = {"urgency": ("y", 2), "resident": ("b", True)}
        body = "A desktop test is using the text editor. Leave its window in front, or stop the test here."
        return int(self._call(bus, address, "Notify", "susssasa{sv}i", ("Hercules", 0, "", "Hercules desktop test", body, ["stop", "Stop"], hints, 0))[0])

    @staticmethod
    def _call(bus: Any, address: Any, method: str, signature: str | None = None, body: tuple[Any, ...] = ()) -> Any:
        from jeepney import MessageType, new_method_call

        reply = bus.send_and_get_reply(new_method_call(address, method, signature, body), timeout=5)
        if reply.header.message_type == MessageType.error:
            raise DesktopSetupError("the notification service refused the request")
        return reply.body

    def hide(self) -> None:
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


def window_check() -> Check:
    """Whether this Python can show the Stop window (some installs leave tkinter out)."""
    if importlib.util.find_spec("_tkinter") is not None:
        return Check("stop", True, "the Stop window can be shown")
    return Check("stop", False, "this Python has no tkinter, which the Stop window needs", "use the Python from python.org or uv, or with Homebrew: brew install python-tk")


def stop_control(platform: Platform) -> WindowStop | NotificationStop:
    return NotificationStop() if platform == "linux" else WindowStop()
