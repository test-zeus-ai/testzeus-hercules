"""Notepad on Windows 11, through Microsoft UI Automation (COM).

Its trials have passed on Windows 11's tabbed Notepad and on the classic one (see bench/desktop/README.md for where).

Notepad may open the document as a tab in the tester's own window, in a process it shares with their other tabs. The
run's file name is unique, so its tab is too: the adapter works only while that tab is the selected one, edits the
window's text control by its handle, saves through the File menu's own item, and closes that tab only.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol, Sequence

from testzeus_hercules.desktop.contracts import Check, Control, DesktopSetupError, NotInFront, Observation, Probe, StaleObservation, UncertainDispatch, UnsupportedControl, not_stopped
from testzeus_hercules.desktop.stop import window_check

BUTTON, EDIT, MENU_ITEM, TAB_ITEM, DOCUMENT, WINDOW = 50000, 50004, 50011, 50019, 50030, 50032
_ROLES = {BUTTON: "button", EDIT: "edit", MENU_ITEM: "menu item", TAB_ITEM: "tab", DOCUMENT: "document", WINDOW: "window"}
_NOTEPAD_CLASS = "Notepad"
_MENU_S = 2.0
# Window classes of Notepad's text control that take edit messages: Windows 11's own, and the classic one.
_NATIVE_EDITS = frozenset({"RichEditD2DPT", "Edit"})


class UiGone(Exception):
    """The element no longer answers."""


class Element(Protocol):
    """One UI Automation element."""

    name: str
    kind: int
    class_name: str
    handle: int
    pid: int
    offscreen: bool

    def find(self, kinds: Sequence[int]) -> list[Any]: ...
    def text(self) -> str | None: ...
    def set_text(self, text: str) -> bool: ...
    def invoke(self) -> bool: ...
    def expand(self) -> bool: ...
    def collapse(self) -> None: ...
    def selected(self) -> bool | None: ...
    def modal(self) -> bool: ...
    def close(self) -> bool: ...


class Ui(Protocol):
    """The part of Windows the adapter uses."""

    version: str

    def windows(self) -> list[Any]: ...
    def foreground(self) -> int: ...
    def locked(self) -> bool: ...
    def elevated(self) -> bool: ...
    def select(self, handle: int, start: int, end: int) -> None: ...
    def replace_selection(self, handle: int, text: str) -> None: ...
    def open(self, path: Path) -> None: ...
    def release(self) -> None: ...


class WindowsProvider:
    def __init__(self, ui: Ui | None = None) -> None:
        self._ui = ui
        self._path: Path | None = None
        self._window: int | None = None
        self._tabbed = False  # the run's window has shown tabs, which may be the tester's
        self._snapshots = 0

    # ------------------------------------------------------------------ the machine

    def probe(self) -> Probe:
        checks: list[Check] = []
        build, edition = platform.version(), _edition()
        checks.append(
            Check("system", True, f"{edition} build {build}")
            if edition == "Windows 11" or self._ui is not None
            else Check("system", False, f"this preview supports Windows 11 only (here: {edition or 'no Windows'}, build {build or 'unknown'})")
        )
        try:
            ui = self._connect()
        except ImportError:
            from testzeus_hercules.desktop.providers import INSTALL_HINT

            checks.append(Check("driver", False, "the desktop extra is not installed", INSTALL_HINT))
            return Probe(f"{edition} {build}", "", "Microsoft UI Automation", tuple(checks))
        except Exception as exc:
            checks.append(Check("driver", False, f"UI Automation does not answer ({type(exc).__name__})"))
            return Probe(f"{edition} {build}", "", "Microsoft UI Automation", tuple(checks))
        checks.append(Check("driver", True, ui.version))
        checks.append(
            Check("user", False, "Hercules runs as administrator; a desktop test needs a standard user", "start it from a normal terminal") if ui.elevated() else Check("user", True, "a standard user")
        )
        checks.append(Check("session", False, "the desktop is locked", "unlock it and run again") if ui.locked() else Check("session", True, "the desktop is unlocked"))
        checks.append(window_check())
        return Probe(f"{edition} {build}", _notepad_version(), ui.version, tuple(checks))

    def _connect(self) -> Ui:
        if self._ui is None:
            self._ui = ComUi()
        return self._ui

    # ------------------------------------------------------------------ the document

    def launch(self, path: Path, private_dir: Path) -> None:
        self._path, self._window, self._tabbed = path, None, False
        try:
            self._connect().open(path)
        except OSError as exc:
            raise DesktopSetupError(f"Notepad could not start ({type(exc).__name__})") from None

    def observe(self) -> Observation:
        self._snapshots += 1
        ui = self._connect()
        try:
            return self._read(ui)
        except UiGone:
            raise StaleObservation("Notepad's controls changed while they were read") from None

    def _read(self, ui: Ui) -> Observation:
        assert self._path is not None
        window = self._find(ui)
        if window is None:
            # Before it is bound, Notepad is still starting; after that, the run's window is gone.
            return Observation(snapshot=self._snapshots, alive=self._window is None, locked=ui.locked())
        front, tabs = self._front(window)
        editors = self._editors(window)
        dialogs = [item for item in window.find([WINDOW]) if item.modal() and not item.offscreen]
        ours = self._is_ours(front)
        if ours:
            self._window = window.handle
            self._tabbed = self._tabbed or bool(tabs)
        same_name = sum(self._is_ours(tab.name) for tab in tabs)
        ambiguous = f"{same_name} tabs with the document's name" if same_name > 1 else f"{len(editors)} text areas" if len(editors) > 1 else None
        return Observation(
            snapshot=self._snapshots,
            alive=True,
            pid=window.pid,
            window=str(window.handle),
            document=str(self._path) if ours else front or None,
            foreground=ui.foreground() == window.handle,
            modal=dialogs[0].name or "untitled" if dialogs else None,
            locked=ui.locked(),
            ambiguous=ambiguous,
            text=_lines(editors[0].text()) if ours and len(editors) == 1 else None,
            # Other tabs belong to the tester: count them, never name them.
            controls=(Control("window", "Notepad"), *(Control(_ROLES[item.kind], "the run's document") for item in editors), Control("tabs", str(len(tabs)))),
        )

    def _find(self, ui: Ui) -> Any | None:
        """The run's window: the bound one, else the only Notepad window whose document in front is the run's."""
        windows = [window for window in ui.windows() if window.class_name == _NOTEPAD_CLASS]
        if self._window is not None:
            return next((window for window in windows if window.handle == self._window), None)
        found = [window for window in windows if self._is_ours(self._front(window)[0])]
        return found[0] if len(found) == 1 else None

    @staticmethod
    def _front(window: Any) -> tuple[str, list[Any]]:
        """The document in front in ``window`` (its selected tab, or the title of a Notepad without tabs) and the tabs."""
        tabs = window.find([TAB_ITEM])
        if not tabs:
            return window.name.removesuffix(" - Notepad"), []
        chosen = [tab for tab in tabs if tab.selected()]
        return (chosen[0].name if len(chosen) == 1 else ""), tabs

    def _is_ours(self, name: str) -> bool:
        """Whether a tab or title names the run's file, which Notepad follows with its state (``ticket-1a2b3c.txt. Modified.``)."""
        assert self._path is not None
        bare = name.lstrip("*")
        return bare == self._path.name or bare.startswith(f"{self._path.name}. ") or bare.startswith(f"{self._path.name} ")

    @staticmethod
    def _editors(window: Any) -> list[Any]:
        return [item for item in window.find([DOCUMENT, EDIT]) if not item.offscreen]

    def _in_front(self, seen: Observation, *, menu: bool = False) -> Any:
        """The run's window, with the run's tab in front. It must have the focus (or, with ``menu``, its open menu)."""
        try:
            window = self._find(self._connect())
            if window is None or str(window.handle) != seen.window:
                raise NotInFront("the run's window is not in front any more")
            front = self._front(window)[0]
            if not front:
                raise StaleObservation("Notepad's tabs changed")
            if not self._is_ours(front):
                raise NotInFront("the run's tab is not in front any more")
            if not self._focused(window, menu=menu):
                raise NotInFront("another window has the focus")
        except UiGone:
            raise StaleObservation("Notepad's controls changed") from None
        return window

    def _last_look(self, seen: Observation, allowed: Callable[[], bool], *, menu: bool = False) -> None:
        """Right before sending: the run's tab is still in front in a window with the focus, and the run was not stopped."""
        self._in_front(seen, menu=menu)
        not_stopped(allowed)

    def _focused(self, window: Any, *, menu: bool) -> bool:
        """Whether ``window`` has the focus. With ``menu``, its open menu may have it, which is a window of its own; no window
        at all may have it for a moment while the menu opens. A window that is not known is not ours."""
        ui = self._connect()
        front, deadline = ui.foreground(), time.monotonic() + _MENU_S
        while menu and not front and time.monotonic() < deadline:
            time.sleep(0.05)
            front = ui.foreground()
        if front == window.handle:
            return True
        return menu and bool(front) and any(other.handle == front and other.pid == window.pid and other.class_name != _NOTEPAD_CLASS for other in ui.windows())

    def replace(self, seen: Observation, start: int, end: int, text: str, allowed: Callable[[], bool]) -> None:
        window = self._in_front(seen)
        with _nothing_sent():
            editors = self._editors(window)
            if len(editors) != 1:
                raise UnsupportedControl(f"Notepad shows {len(editors)} text areas; exactly one is needed")
            editor = editors[0]
            raw = editor.text()
        now = _lines(raw)
        if raw is None or now is None or now != seen.text:
            raise StaleObservation("the text changed since it was read")
        self._last_look(seen, allowed)
        if editor.class_name in _NATIVE_EDITS and editor.handle:
            self._connect().select(editor.handle, _position(raw, start), _position(raw, end))
            self._last_look(seen, allowed)  # Notepad may take seconds to answer
            self._connect().replace_selection(editor.handle, text.replace("\n", _line_break(raw)))
            return
        with _nothing_sent():
            taken = editor.set_text((now[:start] + text + now[end:]).replace("\n", _line_break(raw)))
        if not taken:
            raise UnsupportedControl("this Notepad's text control cannot be edited through UI Automation")

    def save(self, seen: Observation, allowed: Callable[[], bool]) -> bool:
        window = self._in_front(seen)
        with _nothing_sent():
            menus = [item for item in window.find([MENU_ITEM]) if _label(item) == "File"]
            self._last_look(seen, allowed)
            if len(menus) != 1 or not menus[0].expand():
                raise UnsupportedControl("Notepad's File menu was not found (this preview needs English labels)")
        deadline = time.monotonic() + _MENU_S
        items = self._save_items(window)
        while len(items) != 1 and time.monotonic() < deadline:  # the menu takes a moment to open
            time.sleep(0.05)
            items = self._save_items(window)
        if len(items) != 1:
            menus[0].collapse()
            raise UnsupportedControl("the File menu has no single Save item")
        # Save acts on whichever tab is in front, and the tester may have changed it, or left, while the menu opened.
        try:
            self._last_look(seen, allowed, menu=True)
        except StaleObservation:
            menus[0].collapse()
            raise
        if not items[0].invoke():
            raise UncertainDispatch("Save did not confirm")
        # The menu is this adapter's own: let it close, so that it is not taken for another window with the focus. Only a
        # wait: when the focus went somewhere else, the next look finds it there.
        deadline = time.monotonic() + _MENU_S
        while (self._save_items(window) or self._connect().foreground() != window.handle) and time.monotonic() < deadline:
            time.sleep(0.05)
        return True

    def _save_items(self, window: Any) -> list[Any]:
        try:
            items = [item for item in window.find([MENU_ITEM]) if _label(item) == "Save"]
            if items:
                return items
            # The open menu is a window of its own.
            others = [other for other in self._connect().windows() if other.pid == window.pid and other.class_name != _NOTEPAD_CLASS]
            return [item for other in others for item in other.find([MENU_ITEM]) if _label(item) == "Save"]
        except UiGone:
            return []

    def close_document(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        window = self._in_front(seen)
        with _nothing_sent():
            tabs = window.find([TAB_ITEM])
            chosen = [tab for tab in tabs if tab.selected()]
            buttons = chosen[0].find([BUTTON]) if len(chosen) == 1 and self._is_ours(chosen[0].name) else None
        if not tabs and not self._tabbed:  # a Notepad without tabs: the window holds the run's document only
            self._last_look(seen, allowed)
            if not window.close():
                raise UnsupportedControl("Notepad's window cannot be closed through UI Automation")
            return
        if buttons is None:  # never the window: its other tabs are the tester's
            raise StaleObservation("Notepad's tabs changed")
        if len(buttons) != 1:
            raise UnsupportedControl("the run's tab has no single close button")
        self._last_look(seen, allowed)
        if not buttons[0].invoke():
            raise UncertainDispatch("the tab's close button did not confirm")

    def closed(self) -> bool:
        if self._window is None:  # never seen: Notepad may still be opening it
            return False
        try:
            windows = [window for window in self._connect().windows() if window.class_name == _NOTEPAD_CLASS]
            names = [name for window in windows for name in (self._front(window)[0], *(tab.name for tab in window.find([TAB_ITEM])))]
        except UiGone:
            return False
        return not any(self._is_ours(name) for name in names)

    def detach(self) -> None:
        if self._ui is not None:
            self._ui.release()
        self._window = None


@contextmanager
def _nothing_sent() -> Iterator[None]:
    """A control that disappears before the action was sent is a stale look, which is taken again."""
    try:
        yield
    except UiGone:
        raise StaleObservation("Notepad's controls changed") from None


def _lines(text: str | None) -> str | None:
    return None if text is None else text.replace("\r\n", "\n").replace("\r", "\n")


def _edition() -> str:
    """``Windows 11``, ``Windows Server`` or an older ``Windows``, from the running system (Windows calls 11 version 10)."""
    version = getattr(sys, "getwindowsversion", None)
    if version is None:
        return ""
    found = version()
    if found.product_type != 1:
        return "Windows Server"
    return "Windows 11" if found.build >= 22000 else "Windows"


_PACKAGES = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"


def _notepad_version() -> str:
    """The Store Notepad's version for this user, or ``classic`` when only the system's own is there."""
    try:
        import winreg
    except ImportError:  # not Windows: a test
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PACKAGES) as packages:  # type: ignore[attr-defined]
            names = [winreg.EnumKey(packages, index) for index in range(winreg.QueryInfoKey(packages)[0])]  # type: ignore[attr-defined]
    except OSError:
        names = []
    found = [name.split("_")[1] for name in names if name.startswith("Microsoft.WindowsNotepad_") and "_neutral_" not in name]
    return max(found, key=lambda version: [int(part) for part in version.split(".") if part.isdigit()]) if found else "classic"


def _label(item: Any) -> str:
    """A menu item's name without its shortcut (``Save\\tCtrl+S`` in the classic Notepad)."""
    return str(item.name).split("\t")[0]


def _line_break(raw: str) -> str:
    """The line break the control uses for this document: Notepad keeps a file's own."""
    return next((mark for mark in ("\r\n", "\r", "\n") if mark in raw), "\r\n")


def _position(raw: str, index: int) -> int:
    """Where character ``index`` of :func:`_lines` is in the control's own text, in UTF-16 units as Windows counts."""
    at = 0
    for _ in range(index):
        at += 2 if raw.startswith("\r\n", at) else 1
    return len(raw[:at].encode("utf-16-le")) // 2


# ---------------------------------------------------------------------- the real Windows


class ComElement:
    """A UI Automation element (``IUIAutomationElement``)."""

    def __init__(self, ui: ComUi, raw: Any) -> None:
        self._ui, self._raw = ui, raw
        with _com_errors():
            self.name = str(raw.CurrentName or "")
            self.kind = int(raw.CurrentControlType)
            self.class_name = str(raw.CurrentClassName or "")
            self.handle = int(raw.CurrentNativeWindowHandle or 0)
            self.pid = int(raw.CurrentProcessId)
            self.offscreen = bool(raw.CurrentIsOffscreen)

    def find(self, kinds: Sequence[int]) -> list[ComElement]:
        return [element for kind in kinds for element in self._ui.find(self._raw, kind)]

    def _pattern(self, number: int, name: str) -> Any | None:
        with _com_errors():
            raw = self._raw.GetCurrentPattern(number)
            return raw.QueryInterface(getattr(self._ui.client, name)) if raw else None

    def text(self) -> str | None:
        with _com_errors():
            value = self._pattern(10014, "IUIAutomationTextPattern")
            if value is not None:
                return str(value.DocumentRange.GetText(-1) or "")
            value = self._pattern(10002, "IUIAutomationValuePattern")
            return None if value is None else str(value.CurrentValue or "")

    def set_text(self, text: str) -> bool:
        with _com_errors():
            value = self._pattern(10002, "IUIAutomationValuePattern")
            if value is None or value.CurrentIsReadOnly:
                return False
        return _sent(lambda: value.SetValue(text))

    def invoke(self) -> bool:
        with _nothing_sent():
            pattern = self._pattern(10000, "IUIAutomationInvokePattern")
        if pattern is None:
            raise UnsupportedControl(f"Notepad's {_ROLES.get(self.kind, 'control')} cannot be invoked")
        return _sent(pattern.Invoke)

    def expand(self) -> bool:
        pattern = self._pattern(10005, "IUIAutomationExpandCollapsePattern")
        if pattern is None:
            return False
        with _com_errors():  # opening a menu changes nothing, so a failure is not an unknown outcome
            pattern.Expand()
        return True

    def collapse(self) -> None:
        with suppress(Exception):
            self._pattern(10005, "IUIAutomationExpandCollapsePattern").Collapse()  # type: ignore[union-attr]

    def selected(self) -> bool | None:
        with _com_errors():
            pattern = self._pattern(10010, "IUIAutomationSelectionItemPattern")
            return None if pattern is None else bool(pattern.CurrentIsSelected)

    def modal(self) -> bool:
        with _com_errors():
            pattern = self._pattern(10009, "IUIAutomationWindowPattern")
            return pattern is not None and bool(pattern.CurrentIsModal)

    def close(self) -> bool:
        with _nothing_sent():
            pattern = self._pattern(10009, "IUIAutomationWindowPattern")
        return pattern is not None and _sent(pattern.Close)


class ComUi:
    """UI Automation and user32, on the desktop thread that made it."""

    def __init__(self) -> None:
        import ctypes

        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient  # type: ignore[import-not-found]

        self.client = UIAutomationClient
        self._uia = comtypes.client.CreateObject(UIAutomationClient.CUIAutomation, interface=UIAutomationClient.IUIAutomation)
        self._user32, self._shell32 = ctypes.windll.user32, ctypes.windll.shell32  # type: ignore[attr-defined]
        self.version = f"Microsoft UI Automation (comtypes {comtypes.__version__})"

    def find(self, raw: Any, kind: int, scope: int = 4) -> list[ComElement]:
        with _com_errors():
            found = raw.FindAll(scope, self._uia.CreatePropertyCondition(30003, kind))
            return [ComElement(self, found.GetElement(index)) for index in range(found.Length)]

    def windows(self) -> list[ComElement]:
        with _com_errors():
            found = self._uia.GetRootElement().FindAll(2, self._uia.CreateTrueCondition())
            windows = []
            for index in range(found.Length):
                with suppress(UiGone):  # a window of another app that closed meanwhile
                    windows.append(ComElement(self, found.GetElement(index)))
            return windows

    def foreground(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def locked(self) -> bool:
        desktop = self._user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP: refused on the lock screen
        if not desktop:
            return True
        self._user32.CloseDesktop(desktop)
        return False

    def elevated(self) -> bool:
        return bool(self._shell32.IsUserAnAdmin())

    def select(self, handle: int, start: int, end: int) -> None:
        import ctypes

        if not self._message(handle, 0x00B1, start, ctypes.c_void_p(end)):  # EM_SETSEL
            raise UnsupportedControl("Notepad's text control does not answer")  # only the selection was asked for

    def replace_selection(self, handle: int, text: str) -> None:
        import ctypes

        if not self._message(handle, 0x00C2, 1, ctypes.cast(ctypes.c_wchar_p(text), ctypes.c_void_p)):  # EM_REPLACESEL
            raise UncertainDispatch("the text was sent, and Notepad did not answer")

    def _message(self, handle: int, message: int, first: int, second: Any) -> bool:
        """Send a message to one control; False when it does not answer within five seconds."""
        import ctypes

        answer = ctypes.c_size_t()
        send = self._user32.SendMessageTimeoutW
        send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)]
        return bool(send(handle, message, first, second, 0x0002, 5000, ctypes.byref(answer)))

    def open(self, path: Path) -> None:
        # Windows 11's Notepad is a Store app, started through this link; the system folder may hold the classic one.
        notepad = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "notepad.exe"
        if not os.path.lexists(notepad):
            notepad = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe"
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)  # Ctrl+C in the terminal must not reach Notepad
        subprocess.Popen([str(notepad), str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)

    def release(self) -> None:
        self._uia = None


@contextmanager
def _com_errors() -> Iterator[None]:
    """Turn a COM error while reading into :class:`UiGone`."""
    try:
        yield
    except Exception as error:
        if type(error).__name__ == "COMError":  # comtypes is only there on Windows, so its class cannot be named here
            raise UiGone(str(error)) from None
        raise


def _sent(call: Any) -> bool:
    """Make an acting call; a COM error after it left is an unknown outcome, never a reason to send it again."""
    try:
        call()
    except Exception as exc:
        raise UncertainDispatch(f"Notepad did not confirm ({type(exc).__name__})") from None
    return True
