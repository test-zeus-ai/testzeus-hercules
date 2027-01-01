"""The three platform adapters against fakes of their platform layer: what they bind to, what they send, and when they refuse.

These show that the adapters keep the contract, not that the editors behave like the fakes: bench/desktop/trials.py runs them on
the real ones."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import pytest

from testzeus_hercules.desktop.contracts import AccessLost, Check, NotInFront, StaleObservation, UncertainDispatch, UnsupportedControl
from testzeus_hercules.desktop.providers import linux, macos, windows
from testzeus_hercules.desktop.providers.linux import LinuxProvider
from testzeus_hercules.desktop.providers.macos import AxGone, MacProvider
from testzeus_hercules.desktop.providers.windows import BUTTON, DOCUMENT, EDIT, MENU_ITEM, TAB_ITEM, WINDOW, UiGone, WindowsProvider
from testzeus_hercules.desktop.session import takeover


@pytest.fixture(autouse=True)
def _python_with_tkinter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whether this machine's Python has tkinter does not matter here."""
    ok = Check("stop", True, "the Stop window can be shown")
    monkeypatch.setattr(windows, "window_check", lambda: ok)
    monkeypatch.setattr(macos, "window_check", lambda: ok)


TEXT = "Ticket: TZ-1042\nStatus: Open\nZoë 👋\n"


# ---------------------------------------------------------------------- Windows


@dataclass
class FakeElement:
    name: str = ""
    kind: int = 0
    class_name: str = ""
    handle: int = 0
    pid: int = 7
    offscreen: bool = False
    children: list[FakeElement] = field(default_factory=list)
    value: str | None = None
    read_only: bool = False
    is_selected: bool | None = None
    is_modal: bool = False
    on_invoke: Callable[[], None] | None = None
    invoked: int = 0
    gone: bool = False

    def find(self, kinds: Sequence[int]) -> list[FakeElement]:
        if self.gone:
            raise UiGone("gone")
        found = [child for child in self.children if child.kind in kinds]
        return found + [item for child in self.children for item in child.find(kinds)]

    def text(self) -> str | None:
        return self.value

    def set_text(self, text: str) -> bool:
        if self.read_only:
            return False
        self.value = text
        return True

    def invoke(self) -> bool:
        self.invoked += 1
        if self.on_invoke is not None:
            self.on_invoke()
        return True

    def expand(self) -> bool:
        return True

    def collapse(self) -> None:
        return None

    def selected(self) -> bool | None:
        return self.is_selected

    def modal(self) -> bool:
        return self.is_modal

    def close(self) -> bool:
        return self.invoke()


class FakeUi:
    version = "fake UI Automation"

    def __init__(self, path: Path, *, tabs: Sequence[str] = ("notes.txt",), native: str = "RichEditD2DPT", line_break: str = "\r", shortcut: str = "", separate_menu: bool = True) -> None:
        self.path, self.front, self.is_locked, self.admin, self.sent = path, 1, False, False, []
        self.editor = FakeElement("Text editor", DOCUMENT, native, handle=11 if native else 0, value=TEXT.replace("\n", line_break))
        self.close_button = FakeElement("Close Tab", BUTTON, on_invoke=self._close)
        self.tab = FakeElement(f"{path.name}. Unmodified.", TAB_ITEM, children=[self.close_button], is_selected=True)
        self.others = [FakeElement(f"{name}. Unmodified.", TAB_ITEM, children=[FakeElement("Close Tab", BUTTON)], is_selected=False) for name in tabs]
        self.save = FakeElement(f"Save{shortcut}", MENU_ITEM, on_invoke=self.close_menu)
        self.menu = FakeElement("File", MENU_ITEM, children=[] if separate_menu else [self.save])
        self.window = FakeElement(f"{path.name} - Notepad", WINDOW, "Notepad", handle=1, children=[*self.others, self.tab, self.menu, self.editor])
        self.popup = FakeElement("", 50033, "PopupHost", handle=2, children=[FakeElement("Save as", MENU_ITEM), self.save])
        self.stranger = FakeElement("Save", WINDOW, "Other", handle=3, pid=99, children=[FakeElement("Save", MENU_ITEM)])
        self.all = [self.stranger, self.window, *([self.popup] if separate_menu else [])]

    def close_menu(self) -> None:
        """Choosing an item closes the menu: its items are gone from the tree."""
        self.menu.children.clear()
        if self.popup in self.all:
            self.all.remove(self.popup)

    def _close(self) -> None:
        self.window.children.remove(self.tab)
        self.others[0].is_selected = True

    def windows(self) -> list[FakeElement]:
        return self.all

    def foreground(self) -> int:
        return self.front

    def locked(self) -> bool:
        return self.is_locked

    def elevated(self) -> bool:
        return self.admin

    def select(self, handle: int, start: int, end: int) -> None:
        self.selected = (handle, start, end)

    def replace_selection(self, handle: int, text: str) -> None:
        assert self.selected[0] == handle
        self.sent.append((*self.selected, text))

    def open(self, path: Path) -> None:
        assert path == self.path

    def release(self) -> None:
        return None


@pytest.fixture
def notepad(tmp_path: Path) -> tuple[WindowsProvider, FakeUi]:
    ui = FakeUi(tmp_path / "ticket-1a2b3c.txt")
    provider = WindowsProvider(ui)
    provider.launch(ui.path, tmp_path)
    return provider, ui


def test_windows_binds_the_runs_own_tab_and_never_names_the_others(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    seen = provider.observe()

    assert takeover(seen, str(ui.path)) is None and seen.text == TEXT
    assert "notes" not in repr(seen) and [control.name for control in seen.controls] == ["Notepad", "the run's document", "2"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda ui: setattr(ui, "front", 3), "another window"),
        (lambda ui: setattr(ui, "is_locked", True), "locked"),
        (lambda ui: (setattr(ui.tab, "is_selected", False), setattr(ui.others[0], "is_selected", True)), "another document"),
        (lambda ui: ui.window.children.append(FakeElement("Notepad", WINDOW, is_modal=True)), "dialog"),
        (lambda ui: ui.window.children.append(FakeElement(ui.tab.name, TAB_ITEM, is_selected=False)), "told apart"),
        (lambda ui: ui.all.remove(ui.window), "ended"),
    ],
    ids=["focus", "lock", "tab", "dialog", "twin", "closed"],
)
def test_windows_sees_every_takeover(notepad: tuple[WindowsProvider, FakeUi], change: Callable[[FakeUi], Any], said: str) -> None:
    provider, ui = notepad
    provider.observe()
    change(ui)
    assert said in (takeover(provider.observe(), str(ui.path)) or "")


@pytest.mark.parametrize(
    ("native", "line_break", "position", "text"),
    [("RichEditD2DPT", "\r", (16, 28), "a\rb"), ("Edit", "\r\n", (17, 29), "a\r\nb"), ("Edit", "\n", (16, 28), "a\nb")],  # the classic Notepad keeps a file's own line breaks
)
def test_windows_edits_by_handle_in_the_controls_own_positions(tmp_path: Path, native: str, line_break: str, position: tuple[int, int], text: str) -> None:
    ui = FakeUi(tmp_path / "t.txt", native=native, line_break=line_break)
    provider = WindowsProvider(ui)
    provider.launch(ui.path, tmp_path)
    start = TEXT.index("Status: Open")
    provider.replace(provider.observe(), start, start + 12, "a\nb", lambda: True)
    assert ui.sent == [(11, *position, text)]


def test_windows_counts_positions_in_utf16(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    provider.replace(provider.observe(), len(TEXT), len(TEXT), "x", lambda: True)
    assert ui.sent[0][1] == len(TEXT) + 1  # the wave takes two


def test_windows_without_a_native_control_sets_the_value_or_refuses(tmp_path: Path) -> None:
    ui = FakeUi(tmp_path / "t.txt", native="")
    provider = WindowsProvider(ui)
    provider.launch(ui.path, tmp_path)
    provider.replace(provider.observe(), 0, 6, "Case", lambda: True)
    assert ui.editor.value == TEXT.replace("Ticket", "Case", 1).replace("\n", "\r") and ui.sent == []
    ui.editor.read_only = True
    with pytest.raises(UnsupportedControl):
        provider.replace(provider.observe(), 0, 4, "x", lambda: True)


@pytest.mark.parametrize(("separate", "shortcut"), [(True, ""), (False, ""), (True, "\tCtrl+S")])
def test_windows_saves_through_its_own_menu_only(tmp_path: Path, separate: bool, shortcut: str) -> None:
    ui = FakeUi(tmp_path / "t.txt", separate_menu=separate, shortcut=shortcut)
    provider = WindowsProvider(ui)
    provider.launch(ui.path, tmp_path)
    provider.save(provider.observe(), lambda: True)
    assert ui.save.invoked == 1 and ui.stranger.children[0].invoked == 0
    ui.all.append(ui.popup)
    ui.save.name = "Speichern"
    with pytest.raises(UnsupportedControl, match="no single Save"):
        provider.save(provider.observe(), lambda: True)


def test_windows_closes_the_runs_tab_and_leaves_the_testers(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    assert not provider.closed()
    provider.close_document(provider.observe(), lambda: True)
    assert provider.closed() and ui.close_button.invoked == 1 and ui.others[0].children[0].invoked == 0 and ui.window.invoked == 0


def test_windows_refuses_to_act_once_the_tab_is_not_in_front(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    seen = provider.observe()
    ui.tab.is_selected, ui.others[0].is_selected = False, True
    for act in (lambda: provider.replace(seen, 0, 1, "x", lambda: True), lambda: provider.save(seen, lambda: True), lambda: provider.close_document(seen, lambda: True)):
        with pytest.raises(StaleObservation):
            act()
    assert ui.sent == [] and ui.save.invoked == 0 and ui.close_button.invoked == 0


def test_windows_refuses_an_administrator_and_a_locked_desktop(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    assert provider.probe().problems == ()
    ui.admin = ui.is_locked = True
    assert [check.name for check in provider.probe().problems] == ["user", "session"]


def test_a_lost_answer_on_windows_is_unknown_not_repeated() -> None:
    def lost() -> None:
        raise RuntimeError("RPC server unavailable")

    with pytest.raises(UncertainDispatch):
        windows._sent(lost)


# ---------------------------------------------------------------------- macOS


class FakeAx:
    version = "fake Accessibility"

    def app_version(self, bundle: str) -> str:
        return "1.20"

    def __init__(self, path: Path) -> None:
        self.path, self.is_trusted, self.is_locked, self.pressed, self.fail = path, True, False, [], set()
        self.area = {"AXRole": "AXTextArea", "AXValue": TEXT}
        self.window = {"AXRole": "AXWindow", "AXDocument": path.as_uri(), "AXChildren": [{"AXRole": "AXScrollArea", "AXChildren": [self.area]}], "AXCloseButton": {"AXTitle": "close ours"}}
        self.notes = {"AXRole": "AXWindow", "AXDocument": "file:///Users/tester/notes.txt", "AXChildren": [], "AXCloseButton": {"AXTitle": "close notes"}}
        self.save = {"AXTitle": "Save", "AXEnabled": True}
        bar = {"AXChildren": [{"AXTitle": "Edit", "AXChildren": []}, {"AXTitle": "File", "AXChildren": [{"AXChildren": [{"AXTitle": "Save As…"}, self.save]}]}]}
        self.app: dict[str, Any] = {"AXWindows": [self.notes, self.window], "AXFocusedWindow": self.window, "AXFrontmost": True, "AXMenuBar": bar}
        self.range: tuple[int, int] | None = None

    def trusted(self) -> bool:
        return self.is_trusted

    def locked(self) -> bool:
        return self.is_locked

    def pid(self, bundle: str) -> int | None:
        return 5 if bundle == macos.BUNDLE and self.app else None

    def running(self, pid: int) -> bool:
        return pid == 5 and bool(self.app)

    def application(self, pid: int) -> Any:
        return self.app

    def get(self, element: Any, name: str) -> Any:
        if name in self.fail:
            raise AxGone(name)
        return element.get(name)

    def set_range(self, element: Any, start: int, length: int) -> None:
        self.range = (start, length)

    def set_text(self, element: Any, name: str, text: str) -> None:
        assert element is self.area and name == "AXSelectedText" and self.range is not None
        units = self.area["AXValue"].encode("utf-16-le")
        start, length = self.range
        self.area["AXValue"] = (units[: start * 2] + text.encode("utf-16-le") + units[(start + length) * 2 :]).decode("utf-16-le")

    def press(self, element: Any) -> None:
        if "press" in self.fail:
            raise AxGone("press")
        self.pressed.append(element["AXTitle"])
        if element["AXTitle"] == "close ours":
            self.app["AXWindows"].remove(self.window)
            self.app["AXFocusedWindow"] = self.notes

    def same(self, one: Any, other: Any) -> bool:
        return one is other

    def open(self, bundle: str, path: Path) -> None:
        assert bundle == macos.BUNDLE and path == self.path


@pytest.fixture
def textedit(tmp_path: Path) -> tuple[MacProvider, FakeAx]:
    if sys.platform == "win32":
        pytest.skip("the adapter reads POSIX paths")
    folder = tmp_path / "a folder"
    folder.mkdir()
    ax = FakeAx(folder / "ticket-1a2b3c.txt")
    provider = MacProvider(ax)
    provider.launch(ax.path, tmp_path)
    return provider, ax


def test_macos_binds_the_window_of_the_runs_file(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    seen = provider.observe()
    assert takeover(seen, str(ax.path)) is None and seen.text == TEXT and "notes" not in repr(seen)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda ax: ax.app.update(AXFrontmost=False), "another window"),
        (lambda ax: ax.app.update(AXFocusedWindow=ax.notes), "another window"),
        (lambda ax: setattr(ax, "is_locked", True), "locked"),
        (lambda ax: ax.window["AXChildren"].append({"AXRole": "AXSheet", "AXTitle": "Save"}), "dialog"),
        (lambda ax: ax.app.update(AXFocusedWindow={"AXSubrole": "AXDialog", "AXTitle": "Alert"}), "dialog"),
        (lambda ax: ax.app["AXWindows"].append(dict(ax.window)), "told apart"),
        (lambda ax: ax.app["AXWindows"].remove(ax.window), "no longer open"),
        (lambda ax: setattr(ax, "app", {}), "ended"),
    ],
    ids=["app", "window", "lock", "sheet", "alert", "twin", "closed", "quit"],
)
def test_macos_sees_every_takeover(textedit: tuple[MacProvider, FakeAx], change: Callable[[FakeAx], Any], said: str) -> None:
    provider, ax = textedit
    provider.observe()
    change(ax)
    assert said in (takeover(provider.observe(), str(ax.path)) or "")


def test_macos_edits_saves_and_closes_only_the_runs_document(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    seen = provider.observe()
    provider.replace(seen, len(TEXT), len(TEXT), "new → line\n", lambda: True)
    assert ax.area["AXValue"] == TEXT + "new → line\n"
    provider.save(provider.observe(), lambda: True)
    provider.close_document(provider.observe(), lambda: True)
    assert ax.pressed == ["Save", "close ours"] and provider.closed() and ax.app["AXWindows"] == [ax.notes]


def test_macos_does_not_press_save_when_nothing_changed(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    ax.save["AXEnabled"] = False
    provider.save(provider.observe(), lambda: True)
    assert ax.pressed == []
    ax.save["AXTitle"] = "Sichern"
    with pytest.raises(UnsupportedControl, match="no single Save"):
        provider.save(provider.observe(), lambda: True)


def test_macos_never_saves_while_another_window_is_in_front(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    seen = provider.observe()
    ax.app["AXFocusedWindow"] = ax.notes
    for act in (lambda: provider.replace(seen, 0, 1, "x", lambda: True), lambda: provider.save(seen, lambda: True), lambda: provider.close_document(seen, lambda: True)):
        with pytest.raises(StaleObservation):
            act()
    assert ax.pressed == [] and ax.area["AXValue"] == TEXT


def test_macos_names_the_missing_permission_and_notices_when_it_is_taken_back(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    assert provider.probe().problems == ()
    ax.is_trusted = False
    (problem,) = provider.probe().problems
    assert "Privacy & Security > Accessibility" in (problem.fix or "")
    with pytest.raises(AccessLost):
        provider.observe()


def test_a_lost_answer_on_macos_is_unknown_not_repeated(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    seen = provider.observe()
    ax.fail.add("press")
    with pytest.raises(UncertainDispatch):
        provider.save(seen, lambda: True)


# ---------------------------------------------------------------------- Linux


class FakeProcess:
    pid = 77

    def __init__(self) -> None:
        self.ended = False

    def poll(self) -> int | None:
        return 0 if self.ended else None


class FakeBus:
    """The editor's accessibility tree, as GNOME Text Editor 46 shows it."""

    def __init__(self, process: FakeProcess, title: str) -> None:
        self.process, self.sent, self.error, self.lost_answer = process, [], None, None
        self.nodes: dict[str, dict[str, Any]] = {
            "/root": {"children": ["/w"]},
            "/w": {"name": title, "role": "application", "states": {"active", "showing"}, "children": ["/b", "/t"], "actions": ["page.save-as", "page.save", "win.close-current-page", "window.close"]},
            "/b": {"name": "Open", "role": "button", "states": {"showing"}, "children": []},
            "/t": {"name": "", "role": "text box", "states": {"editable", "multi_line", "showing"}, "children": [], "text": TEXT.removesuffix("\n")},
        }

    def get(self, ref: Any, interface: str, name: str) -> Any:
        return self.nodes[ref[1]]["name"]

    def call(self, ref: Any, interface: str, method: str, signature: str | None = None, body: tuple[Any, ...] = ()) -> tuple[Any, ...]:
        if self.error is not None:
            raise self.error
        if method == "GetConnectionUnixProcessID":
            return ({":1.5": 42, ":1.9": self.process.pid}[body[0]],)
        if ref[0] == "org.a11y.atspi.Registry":
            return ([(":1.5", "/x"), (":1.9", "/x")],)
        node = self.nodes["/root" if ref[1] == linux._REGISTRY[1] else ref[1]]
        if method == "GetChildren":
            return ([(ref[0], child) for child in node["children"]],)
        if method == "GetState":
            bits = sum(1 << linux._STATES[name] for name in node["states"])
            return ((bits & 0xFFFFFFFF, bits >> 32),)
        if method == "GetRoleName":
            return (node["role"],)
        if method == "GetText":
            return (node["text"],)
        if method == "GetActions":
            return ([(name, "", "") for name in node.get("actions", [])],)
        self.sent.append((ref, method, body))
        if method == "DoAction" and node["actions"][body[0]] == "window.close":
            self.process.ended = True
            if self.lost_answer is not None:
                raise self.lost_answer
        return (True,)

    def close(self) -> None:
        return None


@pytest.fixture
def gnome(tmp_path: Path) -> tuple[LinuxProvider, FakeBus]:
    if sys.platform == "win32":
        pytest.skip("the adapter reads POSIX paths")
    path = tmp_path / "ticket-1a2b3c.txt"
    provider, process = LinuxProvider({"HOME": str(tmp_path.parent)}, editor="/usr/bin/gnome-text-editor"), FakeProcess()
    bus = FakeBus(process, f"{path.name} (~/{tmp_path.name}) - Text Editor")
    provider._bus, provider._process, provider._path = bus, process, path  # type: ignore[assignment]
    return provider, bus


def test_linux_binds_by_process_and_knows_the_document_by_its_folder(gnome: tuple[LinuxProvider, FakeBus]) -> None:
    provider, bus = gnome
    seen = provider.observe()
    assert takeover(seen, str(provider._path)) is None and seen.text == TEXT.removesuffix("\n") and provider._name == ":1.9"
    bus.nodes["/w"]["name"] = "ticket-1a2b3c.txt (/elsewhere) - Text Editor"
    assert "another document" in (takeover(provider.observe(), str(provider._path)) or "")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda bus: bus.nodes["/w"].update(states={"showing"}), "another window"),
        (lambda bus: (bus.nodes["/root"]["children"].append("/d"), bus.nodes.update({"/d": {"name": "Save Changes?", "states": {"modal"}, "children": []}})), "Save Changes?"),
        (lambda bus: (bus.nodes["/w"]["children"].append("/t2"), bus.nodes.update({"/t2": dict(bus.nodes["/t"])})), "2 open documents"),
        (lambda bus: (bus.nodes["/root"]["children"].append("/w2"), bus.nodes.update({"/w2": dict(bus.nodes["/w"])})), "2 windows"),
        (lambda bus: setattr(bus.process, "ended", True), "ended"),
    ],
    ids=["focus", "dialog", "tab", "window", "ended"],
)
def test_linux_sees_every_takeover(gnome: tuple[LinuxProvider, FakeBus], change: Callable[[FakeBus], Any], said: str) -> None:
    provider, bus = gnome
    change(bus)
    assert said in (takeover(provider.observe(), str(provider._path)) or "")


def test_linux_changes_the_text_in_one_call_and_acts_by_name(gnome: tuple[LinuxProvider, FakeBus]) -> None:
    provider, bus = gnome
    provider.replace(provider.observe(), 16, 28, "Status: Resolved", lambda: True)
    provider.save(provider.observe(), lambda: True)
    provider.close_document(provider.observe(), lambda: True)

    assert [(ref[1], method) for ref, method, _ in bus.sent] == [("/t", "SetTextContents"), ("/w", "DoAction"), ("/w", "DoAction")]
    assert bus.sent[0][2] == (TEXT.removesuffix("\n").replace("Open", "Resolved"),)
    assert [bus.nodes["/w"]["actions"][body[0]] for _, _, body in bus.sent[1:]] == ["page.save", "window.close"] and provider.closed()


def test_linux_refuses_an_editor_without_the_named_action(gnome: tuple[LinuxProvider, FakeBus]) -> None:
    provider, bus = gnome
    seen = provider.observe()
    bus.nodes["/w"]["actions"].remove("page.save")
    with pytest.raises(UnsupportedControl, match="page.save"):
        provider.save(seen, lambda: True)
    assert bus.sent == []


@pytest.mark.parametrize(("error", "raised"), [(linux._Gone("x"), StaleObservation), (TimeoutError(), StaleObservation), (BrokenPipeError(), AccessLost)])
def test_linux_tells_a_changed_control_from_lost_access(gnome: tuple[LinuxProvider, FakeBus], error: Exception, raised: type[Exception]) -> None:
    provider, bus = gnome
    bus.error = error
    with pytest.raises(raised):
        provider.observe()


def test_linux_asks_about_the_screen_lock_and_gives_up_when_there_is_none(gnome: tuple[LinuxProvider, FakeBus]) -> None:
    provider, _ = gnome

    class Session:
        def __init__(self, answer: Any) -> None:
            self.answer, self.asked = answer, 0

        def call(self, *_: Any) -> tuple[bool]:
            self.asked += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return (self.answer,)

    provider._session = Session(True)  # type: ignore[assignment]
    assert provider.observe().locked is True
    provider._session = nobody = Session(linux._Gone("no service"))  # type: ignore[assignment]
    assert [provider.observe().locked for _ in range(3)] == [False] * 3 and nobody.asked == 1


@pytest.mark.skipif(sys.platform == "win32", reason="the adapter looks at the POSIX user")
@pytest.mark.parametrize(
    ("env", "problem"),
    [
        ({"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "GNOME"}, "GNOME on Wayland only"),
        ({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE"}, "GNOME on Wayland only"),
        ({}, "no session"),
    ],
)
def test_linux_supports_the_named_desktop_only(env: dict[str, str], problem: str) -> None:
    checks = {check.name: check for check in LinuxProvider(env, editor="/nowhere").probe().checks}
    assert not checks["session"].ok and problem in checks["session"].detail and not checks["editor"].ok


def test_every_adapter_can_be_imported_on_every_platform() -> None:
    assert EDIT and windows.ComUi and macos.PyObjCAx and linux.Bus


@pytest.mark.parametrize("error", [linux._Gone("no reply", delivered=True), TimeoutError(), BrokenPipeError()])
def test_an_editor_that_ends_before_it_answers_the_close_is_looked_at(gnome: tuple[LinuxProvider, FakeBus], error: Exception) -> None:
    provider, bus = gnome
    bus.lost_answer = error
    with pytest.raises(UncertainDispatch):
        provider.close_document(provider.observe(), lambda: True)
    assert provider.closed() and len(bus.sent) == 1


def test_controls_that_vanish_before_anything_was_sent_are_a_stale_look(notepad: tuple[WindowsProvider, FakeUi], textedit: tuple[MacProvider, FakeAx], monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(*_: Any) -> Any:
        raise UiGone("gone")

    provider, ui = notepad
    seen = provider.observe()
    monkeypatch.setattr(ui.editor, "text", gone)
    with pytest.raises(StaleObservation):
        provider.replace(seen, 0, 1, "x", lambda: True)
    monkeypatch.setattr(ui.menu, "expand", gone)
    with pytest.raises(StaleObservation):
        provider.save(seen, lambda: True)
    monkeypatch.setattr(ui.tab, "find", gone)
    with pytest.raises(StaleObservation):
        provider.close_document(seen, lambda: True)
    mac, ax = textedit
    seen = mac.observe()
    ax.fail.add("AXValue")
    with pytest.raises(StaleObservation):
        mac.replace(seen, 0, 1, "x", lambda: True)
    assert ui.sent == [] and ax.pressed == []


def test_windows_waits_for_its_menu_to_open(notepad: tuple[WindowsProvider, FakeUi], monkeypatch: pytest.MonkeyPatch) -> None:
    provider, ui = notepad
    seen = provider.observe()
    ui.all.remove(ui.popup)
    looks: list[int] = []

    def sleep(_: float) -> None:
        looks.append(1)
        if len(looks) == 3:
            ui.all.append(ui.popup)

    monkeypatch.setattr(windows.time, "sleep", sleep)
    provider.save(seen, lambda: True)
    assert ui.save.invoked == 1 and len(looks) == 3


@pytest.mark.parametrize("closes", [True, False])
def test_windows_lets_its_own_menu_close_after_saving(notepad: tuple[WindowsProvider, FakeUi], monkeypatch: pytest.MonkeyPatch, closes: bool) -> None:
    provider, ui = notepad
    seen, now = provider.observe(), [0.0]
    monkeypatch.setattr(ui.save, "on_invoke", lambda: setattr(ui, "front", 2))  # the menu still has the focus

    def sleep(seconds: float) -> None:
        now[0] += seconds
        if closes and now[0] > 0.2:
            ui.front = 1
            if ui.popup in ui.all:
                ui.all.remove(ui.popup)

    monkeypatch.setattr(windows.time, "sleep", sleep)
    monkeypatch.setattr(windows.time, "monotonic", lambda: now[0])
    provider.save(seen, lambda: True)
    assert provider.observe().foreground is closes and now[0] < windows._MENU_S + 0.1 and ui.save.invoked == 1


def test_a_document_never_seen_is_not_called_closed(tmp_path: Path) -> None:
    for provider in (WindowsProvider(FakeUi(tmp_path / "a.txt")), MacProvider(FakeAx(tmp_path / "b.txt"))):
        assert provider.closed() is False


def test_windows_saves_nothing_once_the_tester_changed_tabs_or_pressed_stop_in_the_menu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Notepad's Save acts on the tab in front, which the tester may change while the menu opens."""
    for change in (True, False):
        ui = FakeUi(tmp_path / "t.txt")
        provider = WindowsProvider(ui)
        provider.launch(ui.path, tmp_path)
        seen = provider.observe()

        opened: list[int] = []
        closed: list[int] = []

        def expand(ui: FakeUi = ui, change: bool = change, opened: list[int] = opened) -> bool:
            opened.append(1)
            if change:
                ui.tab.is_selected, ui.others[0].is_selected = False, True
            return True

        monkeypatch.setattr(ui.menu, "expand", expand)
        monkeypatch.setattr(ui.menu, "collapse", lambda closed=closed: closed.append(1))
        with pytest.raises(StaleObservation):
            provider.save(seen, lambda change=change, opened=opened: change or not opened)
        assert ui.save.invoked == 0 and closed == [1]


@pytest.mark.parametrize("front", ["another program", "another Notepad window", "a window that is not listed", "Notepad's own menu", "nothing for a moment"])
def test_windows_saves_only_while_notepad_has_the_focus_in_the_menu(notepad: tuple[WindowsProvider, FakeUi], monkeypatch: pytest.MonkeyPatch, front: str) -> None:
    provider, ui = notepad
    seen, closed = provider.observe(), []
    ui.all.append(FakeElement("notes.txt - Notepad", WINDOW, "Notepad", handle=4))

    def expand() -> bool:
        ui.front = {"another program": 3, "another Notepad window": 4, "a window that is not listed": 555, "Notepad's own menu": 2, "nothing for a moment": 0}[front]
        return True

    def wait(seconds: float) -> None:
        ui.front = ui.front or 2

    def choose() -> None:
        ui.close_menu()
        ui.front = 1

    monkeypatch.setattr(ui.menu, "expand", expand)
    monkeypatch.setattr(ui.menu, "collapse", lambda: closed.append(1))
    monkeypatch.setattr(ui.save, "on_invoke", choose)
    monkeypatch.setattr(windows.time, "sleep", wait)
    if front in ("Notepad's own menu", "nothing for a moment"):
        provider.save(seen, lambda: True)
        assert ui.save.invoked == 1 and not closed
    else:
        with pytest.raises(StaleObservation):
            provider.save(seen, lambda: True)
        assert ui.save.invoked == 0 and closed == [1]


def test_windows_saves_nothing_while_no_window_has_the_focus(notepad: tuple[WindowsProvider, FakeUi], monkeypatch: pytest.MonkeyPatch) -> None:
    provider, ui = notepad
    seen, now = provider.observe(), [0.0]
    monkeypatch.setattr(ui.menu, "expand", lambda: setattr(ui, "front", 0) is None)
    monkeypatch.setattr(windows.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(windows.time, "monotonic", lambda: now[0])
    with pytest.raises(NotInFront):
        provider.save(seen, lambda: True)
    assert ui.save.invoked == 0


def test_windows_edits_and_closes_nothing_once_the_focus_is_gone(notepad: tuple[WindowsProvider, FakeUi]) -> None:
    provider, ui = notepad
    seen = provider.observe()
    for front in (0, 3, 555):
        ui.front = front
        with pytest.raises(NotInFront):
            provider.replace(seen, 0, 1, "x", lambda: True)
        with pytest.raises(NotInFront):
            provider.close_document(seen, lambda: True)
    assert ui.sent == [] and ui.close_button.invoked == 0 and ui.window.invoked == 0


@pytest.mark.parametrize("change", ["no tab is selected", "the tester's tab is selected", "the tabs cannot be read"])
def test_windows_never_closes_a_window_that_has_tabs(notepad: tuple[WindowsProvider, FakeUi], monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    """The tabs are read again right before closing; whatever they say then, the tester's tabs stay."""
    provider, ui = notepad
    seen, real, reads = provider.observe(), ui.window.find, [0]

    def find(kinds: Sequence[int]) -> list[Any]:
        if TAB_ITEM in kinds:
            reads[0] += 1
            if reads[0] >= 2:
                ui.tab.is_selected, ui.others[0].is_selected = False, change == "the tester's tab is selected"
                if change == "the tabs cannot be read":
                    return []
        return real(kinds)

    monkeypatch.setattr(ui.window, "find", find)
    with pytest.raises(StaleObservation):
        provider.close_document(seen, lambda: True)
    assert ui.window.invoked == 0 and ui.close_button.invoked == 0


def test_macos_keeps_to_the_textedit_that_showed_the_document(textedit: tuple[MacProvider, FakeAx], monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS' list of running apps may leave TextEdit out for a moment, or name another one first."""
    provider, ax = textedit
    provider.observe()
    for listed in (None, 77):
        monkeypatch.setattr(ax, "pid", lambda bundle, listed=listed: listed)
        assert takeover(provider.observe(), str(ax.path)) is None and not provider.closed()
    monkeypatch.setattr(ax, "running", lambda pid: False)
    assert takeover(provider.observe(), str(ax.path)) == "the editor ended" and provider.closed()


@pytest.mark.parametrize("change", ["no window has the focus", "the document is not known"])
def test_macos_looks_again_when_textedit_cannot_say_which_window_is_in_front(textedit: tuple[MacProvider, FakeAx], change: str) -> None:
    provider, ax = textedit
    seen = provider.observe()
    if change == "no window has the focus":
        ax.app["AXFocusedWindow"] = None
    else:
        ax.window["AXDocument"] = None
    for act in ACTIONS.values():
        with pytest.raises(StaleObservation) as raised:
            act(provider, seen, lambda: True)
        assert not isinstance(raised.value, NotInFront)
    assert ax.pressed == [] and ax.area["AXValue"] == TEXT
    assert takeover(provider.observe(), str(ax.path)) is not None  # when it lasts, the next look ends the run


def test_macos_saves_nothing_once_another_window_is_in_front_or_the_run_was_stopped(textedit: tuple[MacProvider, FakeAx]) -> None:
    provider, ax = textedit
    seen, real = provider.observe(), ax.get

    def get(element: Any, name: str) -> Any:
        if name == "AXEnabled":  # the last thing read before Save
            ax.app["AXFocusedWindow"] = ax.notes
        return real(element, name)

    ax.get = get  # type: ignore[method-assign]
    with pytest.raises(StaleObservation):
        provider.save(seen, lambda: True)
    ax.get, ax.app["AXFocusedWindow"] = real, ax.window  # type: ignore[method-assign]
    with pytest.raises(StaleObservation):
        provider.save(seen, lambda: False)
    assert ax.pressed == []


def test_linux_sends_nothing_when_the_bus_is_lost_or_slow_before_an_action(gnome: tuple[LinuxProvider, FakeBus]) -> None:
    provider, bus = gnome
    seen = provider.observe()
    for error, expected in ((TimeoutError(), StaleObservation), (ConnectionResetError(), AccessLost)):
        bus.error = error
        for act in ACTIONS.values():
            with pytest.raises(expected):
                act(provider, seen, lambda: True)
    assert bus.sent == []


# ------------------------------------------------------------------ the promise every adapter keeps

ACTIONS: dict[str, Callable[[Any, Any, Callable[[], bool]], Any]] = {
    "edit": lambda provider, seen, allowed: provider.replace(seen, 0, 1, "x", allowed),
    "save": lambda provider, seen, allowed: provider.save(seen, allowed),
    "close": lambda provider, seen, allowed: provider.close_document(seen, allowed),
}


@dataclass
class Adapter:
    """One adapter on its fake, and how to read it, take its window away and see what was sent."""

    provider: Any
    fake: Any
    reads: tuple[type, str]
    lose_focus: Callable[[], Any]
    change_document: Callable[[], Any]
    sent: Callable[[], bool]


@pytest.fixture(params=["linux", "macos", "windows"])
def adapter(request: pytest.FixtureRequest) -> Adapter:
    if request.param == "linux":
        provider, bus = request.getfixturevalue("gnome")
        window = bus.nodes["/w"]
        return Adapter(provider, bus, (FakeBus, "call"), lambda: window.update(states={"showing"}), lambda: window.update(name="notes.txt (~/work) - Text Editor"), lambda: bool(bus.sent))
    if request.param == "macos":
        provider, ax = request.getfixturevalue("textedit")
        return Adapter(provider, ax, (FakeAx, "get"), lambda: ax.app.update(AXFrontmost=False), lambda: ax.app.update(AXFocusedWindow=ax.notes), lambda: bool(ax.pressed) or ax.area["AXValue"] != TEXT)
    provider, ui = request.getfixturevalue("notepad")

    def other_tab() -> None:
        ui.tab.is_selected, ui.others[0].is_selected = False, True

    return Adapter(
        provider,
        ui,
        (FakeElement, "find"),
        lambda: setattr(ui, "front", 3),
        other_tab,
        lambda: bool(ui.sent or ui.save.invoked or ui.close_button.invoked or ui.window.invoked or ui.others[0].invoked),
    )


@pytest.mark.parametrize("action", ACTIONS)
def test_every_adapter_acts_while_the_document_is_in_front(adapter: Adapter, action: str) -> None:
    ACTIONS[action](adapter.provider, adapter.provider.observe(), lambda: True)
    assert adapter.sent()


@pytest.mark.parametrize("change", ["lose_focus", "change_document"])
@pytest.mark.parametrize("action", ACTIONS)
def test_no_adapter_acts_once_something_else_is_in_front(adapter: Adapter, monkeypatch: pytest.MonkeyPatch, action: str, change: str) -> None:
    """The change comes after everything else was read, right before the last look."""
    provider, last_look = adapter.provider, adapter.provider._last_look

    def too_late(*args: Any, **kwargs: Any) -> None:
        getattr(adapter, change)()
        last_look(*args, **kwargs)

    monkeypatch.setattr(provider, "_last_look", too_late)
    with pytest.raises(NotInFront):
        ACTIONS[action](provider, provider.observe(), lambda: True)
    assert not adapter.sent()


@pytest.mark.parametrize("change", ["lose_focus", "change_document", "stop"])
def test_an_edit_is_not_finished_once_something_changes_after_the_text_was_selected(adapter: Adapter, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    """TextEdit and Notepad take two calls: select the old text, then replace it. The first may take seconds."""
    name = {MacProvider: "set_range", WindowsProvider: "select"}.get(type(adapter.provider))
    if name is None:
        pytest.skip("one call changes the whole text")
    select, stopped = getattr(adapter.fake, name), []

    def slowly(*args: Any) -> None:
        select(*args)
        stopped.append(1) if change == "stop" else getattr(adapter, change)()

    monkeypatch.setattr(adapter.fake, name, slowly)
    with pytest.raises(StaleObservation):
        ACTIONS["edit"](adapter.provider, adapter.provider.observe(), lambda: not stopped)
    assert not adapter.sent()


@pytest.mark.parametrize("action", ACTIONS)
def test_no_adapter_acts_once_stop_was_pressed_while_it_was_reading(adapter: Adapter, monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    """Stop at the first read after the look, at the second, and so on: whichever it is, nothing is sent."""
    provider, (kind, name) = adapter.provider, adapter.reads
    real, reads = getattr(kind, name), [0]

    def read(self: Any, *args: Any) -> Any:
        reads[0] += 1
        return real(self, *args)

    monkeypatch.setattr(kind, name, read)
    for stop_at in range(1, 200):
        seen = provider.observe()
        reads[0] = 0
        try:
            ACTIONS[action](provider, seen, lambda: reads[0] < stop_at)
        except StaleObservation:
            assert not adapter.sent(), f"sent although Stop came at read {stop_at}"
        else:
            break
    assert adapter.sent() and stop_at > 2  # only a Stop after the last read comes too late
