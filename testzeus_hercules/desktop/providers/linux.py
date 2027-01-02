"""GNOME Text Editor on GNOME Wayland, through AT-SPI2: the accessibility bus, spoken directly over D-Bus.

The editor runs as the run's own process (``--standalone``) with a private data folder and in-memory settings. Without
those it opens the tester's last tabs in the run's window and rewrites their saved session. With them, the tester's
own editor, tabs, drafts, recent files and preferences are not touched.

The document is bound by process id: only the accessibility connection of the process this run started is ever
read or acted on. Text goes through the ``EditableText`` interface of the document's text box, and saving and closing
through the window's own named actions (``page.save``). No key is pressed and no pointer moves.

Ubuntu ships the GI bindings for its own Python only, so this adapter uses ``jeepney`` (pure Python) instead.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from testzeus_hercules.desktop.contracts import AccessLost, Check, Control, DesktopSetupError, NotInFront, Observation, Probe, StaleObservation, UncertainDispatch, UnsupportedControl, not_stopped

EDITOR = "gnome-text-editor"
_ATSPI = "org.a11y.atspi."
_ACCESSIBLE, _ACTION, _TEXT, _EDITABLE = (_ATSPI + name for name in ("Accessible", "Action", "Text", "EditableText"))
_REGISTRY = ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")
_BUS = ("org.freedesktop.DBus", "/org/freedesktop/DBus")
_PROPERTIES = "org.freedesktop.DBus.Properties"
_STATES = {"active": 1, "defunct": 6, "editable": 7, "focused": 12, "modal": 16, "multi_line": 17, "showing": 25}
_CALL_TIMEOUT_S = 5.0
_MAX_NODES = 2000
_TITLE_SUFFIX = " - Text Editor"
_SAVE, _CLOSE_WINDOW = "page.save", "window.close"
_SHOWN_ROLES = frozenset({"text box", "button", "toggle button", "dialog", "tab panel"})

Ref = tuple[str, str]


# Errors the bus itself gives for a call that was delivered and never answered.
_NO_ANSWER = frozenset(f"org.freedesktop.DBus.Error.{name}" for name in ("NoReply", "TimedOut", "Timeout", "Disconnected"))


class _Gone(Exception):
    """The accessible object no longer answers."""

    def __init__(self, message: str, *, delivered: bool = False) -> None:
        super().__init__(message)
        self.delivered = delivered  # the call arrived: what became of it is not known


class Bus:
    """A blocking D-Bus connection that returns reply bodies."""

    def __init__(self, address: str) -> None:
        from jeepney.io.blocking import open_dbus_connection

        self._connection = open_dbus_connection(address)

    def call(self, ref: Ref, interface: str, method: str, signature: str | None = None, body: tuple[Any, ...] = ()) -> tuple[Any, ...]:
        from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call

        message = new_method_call(DBusAddress(ref[1], bus_name=ref[0], interface=interface), method, signature, body)
        reply = self._connection.send_and_get_reply(message, timeout=_CALL_TIMEOUT_S)
        if reply.header.message_type == MessageType.error:
            name = str(reply.header.fields.get(HeaderFields.error_name, ""))
            raise _Gone(f"{interface.rsplit('.', 1)[-1]}.{method} was refused", delivered=name in _NO_ANSWER)
        return tuple(reply.body)

    def get(self, ref: Ref, interface: str, name: str) -> Any:
        return self.call(ref, _PROPERTIES, "Get", "ss", (interface, name))[0][1]

    def close(self) -> None:
        self._connection.close()


class LinuxProvider:
    def __init__(self, env: Mapping[str, str], editor: str | None = None) -> None:
        self._env = dict(env)
        self._editor = editor or shutil.which(EDITOR, path=self._env.get("PATH"))
        self._session: Bus | None = None
        self._bus: Bus | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._name: str | None = None  # the run's editor on the accessibility bus
        self._path: Path | None = None
        self._snapshots = 0
        self._has_lock = True  # whether this desktop says if it is locked

    # ------------------------------------------------------------------ the machine

    def probe(self) -> Probe:
        checks = [self._user(), self._desktop(), self._library()]
        version = self._version()
        checks.append(Check("editor", True, f"GNOME Text Editor {version}") if version else Check("editor", False, "GNOME Text Editor is not installed", "sudo apt install gnome-text-editor"))
        if all(check.ok for check in checks):
            checks.append(self._accessibility())
        return Probe(os_build=_os_build(), editor_version=version or "", driver=f"AT-SPI2 over D-Bus (jeepney {_jeepney_version()})", checks=tuple(checks))

    def _user(self) -> Check:
        if os.geteuid() == 0:
            return Check("user", False, "Hercules runs as root; a desktop test needs a standard user", "start it from your own account, without sudo")
        return Check("user", True, "a standard user")

    def _desktop(self) -> Check:
        kind, desktop = self._env.get("XDG_SESSION_TYPE", ""), self._env.get("XDG_CURRENT_DESKTOP", "")
        if kind == "wayland" and "GNOME" in desktop.upper().split(":"):
            return Check("session", True, "GNOME on Wayland")
        return Check(
            "session",
            False,
            f"this preview supports GNOME on Wayland only (here: {desktop or 'no desktop'} on {kind or 'no session'})",
            "log in to a GNOME Wayland session, and run in a terminal there",
        )

    def _library(self) -> Check:
        from testzeus_hercules.desktop.providers import INSTALL_HINT

        version = _jeepney_version()
        return Check("driver", True, f"jeepney {version}") if version else Check("driver", False, "the desktop extra is not installed", INSTALL_HINT)

    def _version(self) -> str | None:
        if self._editor is None:
            return None
        try:
            shown = subprocess.run([self._editor, "--version"], capture_output=True, text=True, timeout=15, env=self._env, stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        found = re.search(r"\d+(?:\.\w+)*", shown)
        return found.group(0) if found else "(unknown version)"

    def _accessibility(self) -> Check:
        try:
            self._connect()
        except Exception as exc:
            return Check("accessibility", False, f"the accessibility bus does not answer ({type(exc).__name__})", "sudo apt install at-spi2-core, then log in again")
        if self._locked():
            return Check("accessibility", False, "the desktop is locked", "unlock it and run again")
        return Check("accessibility", True, "the accessibility bus answers")

    def _connect(self) -> Bus:
        if self._bus is None:
            self._session = Bus(self._env.get("DBUS_SESSION_BUS_ADDRESS") or "SESSION")
            address = self._session.call(("org.a11y.Bus", "/org/a11y/bus"), "org.a11y.Bus", "GetAddress")[0]
            self._bus = Bus(address)
        return self._bus

    def _locked(self) -> bool:
        """Whether the screen is locked. A desktop without a screen lock is asked once: asking again would try to start
        one each time. Without an answer, the lock screen still takes the focus from the run's window, which is a takeover."""
        if self._session is None or not self._has_lock:
            return False
        try:
            return bool(self._session.call(("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"), "org.gnome.ScreenSaver", "GetActive")[0])
        except (_Gone, OSError, TimeoutError):
            self._has_lock = False
            return False

    # ------------------------------------------------------------------ the document

    def launch(self, path: Path, private_dir: Path) -> None:
        if self._process is not None and self._process.poll() is None:
            raise UnsupportedControl("the run's editor is still open")
        if self._editor is None:
            raise DesktopSetupError("GNOME Text Editor is not installed")
        self._connect()
        # In English, whatever the desktop's language: the window's title names the document, and its words are translated.
        language = {"LANGUAGE": "en", "LC_ALL": "C.UTF-8"}
        env = {**self._env, **language, "XDG_DATA_HOME": str(private_dir), "GSETTINGS_BACKEND": "memory"}
        self._path, self._name = path, None
        try:
            # A session of its own: Ctrl+C in the terminal stops Hercules, and must not end the editor.
            self._process = subprocess.Popen([self._editor, "--standalone", str(path)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise DesktopSetupError(f"GNOME Text Editor could not start ({type(exc).__name__})") from None

    def observe(self) -> Observation:
        self._snapshots += 1
        alive = self._process is not None and self._process.poll() is None
        pid = self._process.pid if self._process is not None else None
        nothing = Observation(snapshot=self._snapshots, alive=alive, pid=pid, locked=self._locked())
        if not alive:
            return nothing
        try:
            return self._read(nothing)
        except (_Gone, OSError) as exc:  # TimeoutError is an OSError
            if self._process is not None and self._process.poll() is not None:
                return Observation(snapshot=self._snapshots, alive=False, pid=pid)
            if isinstance(exc, _Gone | TimeoutError):
                raise StaleObservation(f"the editor's controls changed while they were read ({type(exc).__name__})") from None
            raise AccessLost("the accessibility bus no longer answers") from None

    def _read(self, seen: Observation) -> Observation:
        root = self._root()
        if root is None:  # still starting
            return seen
        windows, modal = [], None
        for child in self._children(root):
            states = self._states(child)
            if "modal" in states:
                modal = self._get_name(child) or "untitled"
            elif "defunct" not in states:
                windows.append(child)
        if not windows:
            return replace(seen, modal=modal)
        window = windows[0]
        title = self._get_name(window)
        controls, boxes = [], []
        for ref, role, states in self._walk(window):
            if "multi_line" in states and "editable" in states:
                boxes.append(ref)
            if role in _SHOWN_ROLES:
                controls.append(Control(role, self._get_name(ref)))
        ambiguous = None
        if len(windows) > 1:
            ambiguous = f"{len(windows)} windows"
        elif len(boxes) > 1:
            ambiguous = f"{len(boxes)} open documents"
        text = self._text(boxes[0]) if len(boxes) == 1 else None
        return replace(
            seen,
            window=window[1],
            document=self._document(title),
            foreground="active" in self._states(window),
            modal=modal,
            ambiguous=ambiguous,
            text=text,
            controls=(Control("window", title, tuple(name for name in self._actions(window) if name in (_SAVE, _CLOSE_WINDOW))), *controls),
        )

    def _document(self, title: str) -> str | None:
        """The document the window's title names: ``file (folder) - Text Editor``; the run's path when it is the run's."""
        name = title.removesuffix(_TITLE_SUFFIX)
        if name == title or " (" not in name:
            return None
        assert self._path is not None
        folder, home = str(self._path.parent), self._env.get("HOME", "")
        shown = {folder}
        if home and folder.startswith(home.rstrip("/") + "/"):
            shown.add("~" + folder[len(home.rstrip("/")) :])
        return str(self._path) if name in {f"{self._path.name} ({item})" for item in shown} else name

    def replace(self, seen: Observation, start: int, end: int, text: str, allowed: Callable[[], bool]) -> None:
        box = self._box(seen)
        with _still_there():
            now = self._text(box)
        if now != seen.text or now is None:
            raise StaleObservation("the text changed since it was read")
        self._last_look(seen, allowed)
        # One call for the whole change: a deletion and an insertion could be split by the tester taking over.
        self._send(box, _EDITABLE, "SetTextContents", "s", (now[:start] + text + now[end:],))

    def save(self, seen: Observation, allowed: Callable[[], bool]) -> bool:
        self._do(seen, _SAVE, allowed)
        return True

    def close_document(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        # One action: the window is the run's own and holds its one document, so closing it ends the run's editor.
        self._do(seen, _CLOSE_WINDOW, allowed)

    def closed(self) -> bool:
        return self._process is not None and self._process.poll() is not None

    def detach(self) -> None:
        for bus in (self._bus, self._session):
            if bus is not None:
                with suppress(OSError):
                    bus.close()
        self._bus = self._session = None

    # ------------------------------------------------------------------ the accessibility tree

    def _root(self) -> Ref | None:
        """The run's editor on the accessibility bus, found by its process id only."""
        assert self._process is not None and self._bus is not None
        if self._name is None:
            for name, _ in self._children(_REGISTRY):
                with suppress(_Gone):
                    if self._bus.call(_BUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (name,))[0] == self._process.pid:
                        self._name = name
                        break
        return (self._name, _REGISTRY[1]) if self._name is not None else None

    def _children(self, ref: Ref) -> list[Ref]:
        assert self._bus is not None
        return [(name, path) for name, path in self._bus.call(ref, _ACCESSIBLE, "GetChildren")[0]]

    def _states(self, ref: Ref) -> frozenset[str]:
        assert self._bus is not None
        low, high = self._bus.call(ref, _ACCESSIBLE, "GetState")[0]
        bits = low | high << 32
        return frozenset(name for name, bit in _STATES.items() if bits >> bit & 1)

    def _get_name(self, ref: Ref) -> str:
        assert self._bus is not None
        return str(self._bus.get(ref, _ACCESSIBLE, "Name"))

    def _walk(self, window: Ref) -> Iterator[tuple[Ref, str, frozenset[str]]]:
        assert self._bus is not None
        queue, seen = [window], 0
        while queue:
            ref = queue.pop(0)
            seen += 1
            if seen > _MAX_NODES:
                raise UnsupportedControl("the editor's window has more controls than expected")
            yield ref, str(self._bus.call(ref, _ACCESSIBLE, "GetRoleName")[0]), self._states(ref)
            queue.extend(self._children(ref))

    def _text(self, box: Ref) -> str | None:
        assert self._bus is not None
        text = self._bus.call(box, _TEXT, "GetText", "ii", (0, -1))[0]
        return text if isinstance(text, str) else None

    def _actions(self, ref: Ref) -> list[str]:
        assert self._bus is not None
        return [str(action[0]) for action in self._bus.call(ref, _ACTION, "GetActions")[0]]

    def _window(self, seen: Observation) -> Ref:
        if self._name is None or seen.window is None:
            raise StaleObservation("the run's window is not known")
        return (self._name, seen.window)

    def _box(self, seen: Observation) -> Ref:
        window = self._window(seen)
        with _still_there():
            boxes = [ref for ref, _, states in self._walk(window) if "multi_line" in states and "editable" in states]
        if len(boxes) != 1:
            raise UnsupportedControl(f"the editor shows {len(boxes)} editable documents; exactly one is needed")
        return boxes[0]

    def _last_look(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        """Right before sending: the window is still in front with the run's document, and the run was not stopped."""
        window = self._window(seen)
        with _still_there():
            title, states = self._get_name(window), self._states(window)
        if "active" not in states:
            raise NotInFront("another window has the focus")
        if self._document(title) != seen.document:
            raise NotInFront("the run's document is not in front any more")
        not_stopped(allowed)

    def _do(self, seen: Observation, action: str, allowed: Callable[[], bool]) -> None:
        """Run one of the window's own named actions."""
        window = self._window(seen)
        with _still_there():
            names = self._actions(window)
        if names.count(action) != 1:
            raise UnsupportedControl(f"this version of GNOME Text Editor does not offer {action!r}")
        self._last_look(seen, allowed)
        self._send(window, _ACTION, "DoAction", "i", (names.index(action),))

    def _send(self, ref: Ref, interface: str, method: str, signature: str, body: tuple[Any, ...]) -> None:
        assert self._bus is not None
        try:
            accepted = self._bus.call(ref, interface, method, signature, body)
        except _Gone as exc:
            if exc.delivered:  # closing the window ends the editor, sometimes before it answers
                raise UncertainDispatch(f"no answer to {method}") from None
            raise UnsupportedControl(f"the editor refused {method}") from None
        except (OSError, TimeoutError) as exc:
            raise UncertainDispatch(f"no answer to {method} ({type(exc).__name__})") from None
        if accepted and accepted[0] is False:
            raise UncertainDispatch(f"the editor did not confirm {method}")


@contextmanager
def _still_there() -> Iterator[None]:
    """Reading before an action: controls that are gone or do not answer are a stale look, and a lost bus is lost access."""
    try:
        yield
    except (_Gone, TimeoutError):
        raise StaleObservation("the editor's controls changed") from None
    except OSError:
        raise AccessLost("the accessibility bus no longer answers") from None


def _jeepney_version() -> str | None:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("jeepney")
    except PackageNotFoundError:
        return None


def _os_build() -> str:
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except OSError:
        name = "Linux"
    return f"{name}, kernel {platform.release()}, {platform.machine()}"
