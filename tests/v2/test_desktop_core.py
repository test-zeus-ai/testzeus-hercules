"""The desktop core without a desktop: the environment model, the reading, the gate, the lock, the run's file and the start."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from testzeus_hercules.cases.models import EnvironmentRef, Step
from testzeus_hercules.daemon.cases import CaseError, apply_environment, compile_gherkin, refuse_desktop
from testzeus_hercules.daemon.models import Environment
from testzeus_hercules.desktop.contracts import DesktopSetupError, StaleObservation, UncertainDispatch
from testzeus_hercules.desktop.fixtures import BUILTIN, FixtureError, load_fixture
from testzeus_hercules.desktop.gate import DispatchGate, GateShut
from testzeus_hercules.desktop.grant import StartScreen
from testzeus_hercules.desktop.lock import DesktopBusy, DesktopLock, lock_path
from testzeus_hercules.desktop.profiles import PROFILES, ProfileError, current_platform, resolve_profile
from testzeus_hercules.desktop.reading import DesktopReading, ReadingError, read_case
from testzeus_hercules.desktop.runfile import FileTampered, FileUnreadable, NotPlainText, RunFile, decode
from testzeus_hercules.desktop.session import difference, occurrences
from testzeus_hercules.desktop.start import ask, ctrl_c_stops, is_interactive, start_lines
from testzeus_hercules.desktop.stop import NotificationStop, WindowStop, window_check
from testzeus_hercules.kernel.settings import Settings

from tests.v2.fixtures.fake_desktop import HANDOVER, HANDOVER_READING, LINE, TICKET, TICKET_READING, CaseAnswers, ScriptedReader, StepAnswer, check, op, reading

DESKTOP = {"profile": "native-editor"}

# ---------------------------------------------------------------------- the environment


def test_a_case_names_a_profile_and_a_fixture_only() -> None:
    environment = EnvironmentRef.model_validate({"desktop": DESKTOP})

    assert environment.desktop is not None and environment.desktop.fixture == "ticket"
    for extra in ({"path": "/etc/passwd"}, {"command": "sh"}, {"app": "calc"}, {"fixture": "../secret"}, {"profile": "other"}):
        with pytest.raises(ValidationError):
            EnvironmentRef.model_validate({"desktop": {**DESKTOP, **extra}})


@pytest.mark.parametrize(
    "other",
    [
        {"base_url": "http://127.0.0.1"},
        {"browser": "firefox"},
        {"viewport": "800x600"},
        {"device": "iPhone 15"},
        {"browser_options": {"locale": "de-DE"}},
        {"mobile": {"platform": "android", "package": "com.example.app"}},
        {"mobile": {"platform": "android", "app": "bs://abc", "cloud": "browserstack"}},
    ],
)
def test_a_desktop_target_takes_no_other_target(other: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="leave out"):
        EnvironmentRef.model_validate({"desktop": DESKTOP, **other})
    with pytest.raises(ValidationError, match="leave out"):
        Environment.model_validate({"name": "desk", "desktop": DESKTOP, **other})


def _save(folder: Path, name: str, **fields: Any) -> None:
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.json").write_text(Environment.model_validate({"name": name, **fields}).model_dump_json(exclude_none=True))


def test_a_saved_environment_gives_a_feature_its_desktop_target(tmp_path: Path) -> None:
    _save(tmp_path, "desktop-editor", desktop=DESKTOP, variables={"owner": "Support"})
    case = apply_environment(compile_gherkin(TICKET), tmp_path, environment=None, base_url=None)

    assert case.environment.desktop is not None and case.environment.base_url is None
    assert case.test_data == {"owner": "Support"}


def test_merging_checks_the_combination_again(tmp_path: Path) -> None:
    _save(tmp_path, "desktop-editor", desktop=DESKTOP)
    _save(tmp_path, "shop", base_url="http://127.0.0.1:8000", viewport="800x600", browser="firefox")
    case = compile_gherkin(TICKET)
    web = case.model_copy(update={"environment": EnvironmentRef(base_url="http://127.0.0.1:9")})
    own = case.model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": DESKTOP})})

    with pytest.raises(CaseError, match="leave out base_url"):
        apply_environment(web, tmp_path, environment="desktop-editor", base_url=None)
    with pytest.raises(CaseError, match="leave out base_url"):
        apply_environment(case, tmp_path, environment=None, base_url="http://127.0.0.1:8000")
    merged = apply_environment(own, tmp_path, environment="shop", base_url=None).environment
    assert merged.desktop is not None and (merged.base_url, merged.viewport, merged.browser) == (None, None, None)


def test_the_daemon_refuses_a_desktop_case(tmp_path: Path) -> None:
    _save(tmp_path, "desktop-editor", desktop=DESKTOP)
    case = apply_environment(compile_gherkin(TICKET), tmp_path, environment=None, base_url=None)

    with pytest.raises(CaseError, match="tester present"):
        refuse_desktop(case)
    plain = case.model_copy(update={"environment": EnvironmentRef(base_url="http://127.0.0.1")})
    assert refuse_desktop(plain) is plain


def test_the_preview_is_off_unless_turned_on(tmp_path: Path) -> None:
    assert Settings.load(tmp_path, env={"HERCULES_HOME": str(tmp_path)}).desktop.enabled is False
    assert Settings.load(tmp_path, env={"HERCULES_HOME": str(tmp_path), "HERCULES_DESKTOP": "1"}).desktop.enabled is True
    assert Settings.load(tmp_path, env={"HERCULES_HOME": str(tmp_path), "HERCULES_DESKTOP": "off"}).desktop.enabled is False


def test_every_platform_has_an_editor() -> None:
    assert {name: profile.app_name for name, profile in PROFILES["native-editor"].items()} == {"windows": "Notepad", "macos": "TextEdit", "linux": "GNOME Text Editor"}
    assert [current_platform(name) for name in ("win32", "darwin", "linux", "sunos5")] == ["windows", "macos", "linux", None]
    with pytest.raises(ProfileError, match="unknown desktop profile"):
        resolve_profile("calculator")


# ---------------------------------------------------------------------- fixtures and the file


def test_fixtures_come_from_hercules_or_the_project(tmp_path: Path) -> None:
    folder = tmp_path / "desktop" / "fixtures"
    folder.mkdir(parents=True)
    (folder / "note.json").write_text('{"before": "a\\n", "approved": "b\\n"}')
    (folder / "bad.json").write_text('{"before": "a", "approved": "b\\n"}')
    (folder / "ticket.json").write_text('{"before": "x\\n", "approved": "x\\n"}')

    assert load_fixture("note", tmp_path).approved == "b\n"
    assert load_fixture("ticket", tmp_path) is BUILTIN["ticket"]  # a project cannot replace a built-in
    with pytest.raises(FixtureError, match="end the text with a newline"):
        load_fixture("bad", tmp_path)
    with pytest.raises(FixtureError, match="unknown desktop fixture"):
        load_fixture("missing", tmp_path)


def test_the_file_is_read_as_plain_utf8_text() -> None:
    assert decode(b"\xef\xbb\xbfa\r\nb \n") == "a\nb \n"
    for data in (b"{\\rtf1 a}", "a\n".encode("utf-16"), b"\xff\xfe", b"a\x00b"):
        with pytest.raises(NotPlainText):
            decode(data)


def test_the_run_file_is_private_unique_and_never_followed_through_a_link(tmp_path: Path) -> None:
    file = RunFile.create(tmp_path / "one", "ticket", "a\n")
    other = RunFile.create(tmp_path / "two", "ticket", "a\n")

    assert file.read().text == "a\n" and file.name != other.name
    if os.name == "posix":  # on Windows the folder's own permissions decide
        assert file.path.stat().st_mode & 0o077 == 0 and file.folder.stat().st_mode & 0o077 == 0
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    file.path.unlink()
    with pytest.raises(FileUnreadable):
        file.read()
    file.path.symlink_to(secret)
    with pytest.raises(FileTampered, match="link"):
        file.read()
    file.path.unlink()
    os.link(secret, file.path)
    with pytest.raises(FileTampered, match="second name"):
        file.read()
    other.folder.rename(tmp_path / "moved")
    other.folder.mkdir()
    (other.folder / other.name).write_text("a\n")
    with pytest.raises(FileTampered, match="replaced"):
        other.read()


def test_an_editor_may_replace_the_file_when_it_saves(tmp_path: Path) -> None:
    file = RunFile.create(tmp_path, "ticket", "a\n")
    fresh = file.folder / "fresh"
    fresh.write_text("b\n")
    fresh.replace(file.path)

    assert file.read().text == "b\n"


@pytest.mark.parametrize(
    ("expected", "actual", "said"),
    [
        ("a\nb\n", "a\nc\n", "line 2 is 'c', not 'b'"),
        ("a\nb\n", "a\n", "line 2 is '', not 'b'"),
        ("a\n", "a", "the final newline differs"),
        ("a\nb", "a\nb\nc", "goes on after line 2 ('c')"),
        ("a ", "a", "line 1 is 'a', not 'a '"),
    ],
)
def test_a_difference_is_said_in_words(expected: str, actual: str, said: str) -> None:
    assert said in difference(expected, actual)


# ---------------------------------------------------------------------- the reading


def _steps(text: str) -> list[Step]:
    return list(compile_gherkin(text).steps)


def _read(steps: list[Step], *answers: Any) -> tuple[DesktopReading, ScriptedReader]:
    model = ScriptedReader(*answers)
    return asyncio.run(read_case(steps, model)), model


def test_each_step_is_one_question_and_only_the_steps_are_sent() -> None:
    for text, answer in ((TICKET, TICKET_READING), (HANDOVER, HANDOVER_READING)):
        read, model = _read(_steps(text), answer)

        assert [item.step for item in read.steps] == list(range(1, len(answer.steps) + 1)) and read.asked_again == 0
        assert len(model.requests) == len(answer.steps) and all(request["images"] == 0 for request in model.requests)
        assert "Owner: Support" not in json.dumps(model.requests)  # the document's text is not in any request
        kinds = [request["schema"] for request in model.requests]  # one question, one kind of answer
        assert kinds.count("CheckAnswer") == sum(step.expected is not None for step in _steps(text))
    assert [item.kind for item in read.step(3).operations] == ["save", "save"]


def test_only_a_step_that_was_misread_is_asked_again_then_refused() -> None:
    wrong = TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: open", "Status: Resolved")]))
    read, model = _read(_steps(TICKET), wrong, TICKET_READING)

    assert read.asked_again == 1 and model.asked == {1: 1, 2: 2, 3: 1, 4: 1, 5: 1, 6: 1}
    (again,) = [request["user"] for request in model.requests if "not usable" in request["user"]]
    assert "Read step 2:" in again and "'Status: open' is not in it" in again
    with pytest.raises(ReadingError, match="reading of step 2 was not usable"):
        _read(_steps(TICKET), wrong)


@pytest.mark.parametrize(
    ("number", "answer", "said"),
    [
        (5, StepAnswer(), "needs a check"),
        (2, StepAnswer(), "there is no operation"),
        (2, StepAnswer(operations=[op("replace", "Status: Open", "Status: Open")]), "the same"),
        (2, StepAnswer(operations=[op("replace", None, "Status: Resolved")]), "needs its text"),
        (6, StepAnswer(checks=[check("file", "meaning")]), "never judged by meaning"),
        (2, StepAnswer(operations=[op("replace", '"Status: Open"', "Status: Resolved")]), "without the quotes around it"),
        (6, StepAnswer(checks=[check("file", "approved", count=2)]), "count is for contains"),
    ],
)
def test_a_reading_that_breaks_a_rule_is_refused(number: int, answer: StepAnswer, said: str) -> None:
    with pytest.raises(ReadingError, match=said):
        _read(_steps(TICKET), TICKET_READING.but(number, answer))


def test_a_step_the_desktop_cannot_do_is_refused_before_anything_runs() -> None:
    with pytest.raises(ReadingError, match="step 3 cannot run on the desktop: sending an email"):
        _read(_steps(TICKET), TICKET_READING.but(3, StepAnswer(unsupported="sending an email needs another app")))


def test_steps_with_other_payloads_are_refused_without_asking_the_model() -> None:
    steps = [Step(action="Open it"), Step.model_validate({"action": "Call the API", "api": {"method": "GET", "path": "/x"}})]
    model = ScriptedReader(TICKET_READING)
    with pytest.raises(ReadingError, match="step 2 is an API"):
        asyncio.run(read_case(steps, model))
    assert model.requests == []


OPEN, EDIT, SAVE, CLOSE, REOPEN = op("open"), op("append", text="x"), op("save"), op("close"), op("reopen")
SHOWN, SAVED = check("editor", "contains", "x"), check("file", "contains", "x")


@pytest.mark.parametrize(
    ("operations", "checks", "said"),
    [
        ([EDIT], [SHOWN], "none is open"),
        ([OPEN, OPEN], [SHOWN], "a second time"),
        ([OPEN, REOPEN], [SHOWN], "still open"),
        ([REOPEN], [SHOWN], "never opened"),
        ([OPEN, CLOSE], [SHOWN], "no document is open"),
        ([OPEN], [], "needs a check"),
        ([OPEN, EDIT, CLOSE, REOPEN], [SHOWN, SAVED], "unsaved edit"),
        ([OPEN, EDIT, SAVE], [SHOWN, SAVED], "close it and reopen it"),
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN], [SHOWN], "check that the saved file has"),
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN], [SAVED], "check that the editor shows"),
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN], [check("editor", "meaning"), SAVED], "check that the editor shows"),
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN, EDIT, SAVE], [SHOWN, SAVED], "close it and reopen it"),
        # An empty document has no "x" either.
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN], [check("editor", "absent", "x"), SAVED], "check that the editor shows"),
        ([OPEN, EDIT, SAVE, CLOSE, REOPEN], [SHOWN, check("file", "absent", "x")], "check that the saved file has"),
    ],
)
def test_a_case_that_could_not_run_or_proves_nothing_is_refused(operations: list[Any], checks: list[Any], said: str) -> None:
    with pytest.raises(ReadingError, match=said):
        _read([Step(action="x", expected="x")], reading((operations, checks)))


def test_a_case_that_only_reads_needs_no_save() -> None:
    read, _ = _read([Step(action="x", expected="x")], reading(([OPEN], [SHOWN])))
    assert len(read.steps) == 1


# ---------------------------------------------------------------------- the gate


def test_nothing_passes_a_shut_gate() -> None:
    gate, sent = DispatchGate(), []
    gate.dispatch(1, "save", lambda: sent.append(1))
    gate.stop("stopped")
    with pytest.raises(GateShut, match="stopped"):
        gate.dispatch(2, "save", lambda: sent.append(2))
    gate.shut("later")

    assert sent == [1] and [entry.outcome for entry in gate.dispatches] == ["done"]
    assert gate.record()["shut"] == "stopped" and gate.record()["by_tester"] is True


def test_an_action_on_its_way_finishes_and_its_outcome_is_recorded() -> None:
    gate, inside, leave = DispatchGate(), threading.Event(), threading.Event()
    worker = threading.Thread(target=lambda: gate.dispatch(1, "save", lambda: (inside.set(), leave.wait(5))))
    worker.start()
    assert inside.wait(5)
    began = time.monotonic()
    gate.stop("stopped")  # never waits for the action

    assert time.monotonic() - began < 0.5 and gate.dispatches[0].outcome == "in_flight"
    leave.set()
    worker.join(5)
    assert gate.dispatches[0].outcome == "done"


def test_the_record_tells_sent_from_not_sent_and_unknown() -> None:
    gate = DispatchGate()
    for error in (StaleObservation("x"), UncertainDispatch("x"), ValueError("x")):
        with pytest.raises(type(error)):
            gate.dispatch(1, "save", lambda error=error: (_ for _ in ()).throw(error))  # type: ignore[misc]

    assert [entry.outcome for entry in gate.dispatches] == ["not_sent", "unknown", "failed"]


def test_stop_reaches_a_listener_once_even_when_it_came_first() -> None:
    gate, heard = DispatchGate(), []
    gate.on_stop(heard.append)
    gate.stop("one")
    gate.stop("two")
    gate.on_stop(heard.append)
    assert heard == ["one", "one"]
    other = DispatchGate()
    other.on_stop(heard.append)
    other.shut("a takeover is not the tester's Stop")
    assert heard == ["one", "one"]


# ---------------------------------------------------------------------- the lock and the start


def test_one_run_at_a_time_in_a_login_session(tmp_path: Path) -> None:
    path = lock_path({"XDG_RUNTIME_DIR": str(tmp_path)})
    first, second = DesktopLock(path), DesktopLock(path)
    first.acquire("r_1")
    with pytest.raises(DesktopBusy, match="r_1"):
        second.acquire("r_2")
    first.release()
    second.acquire("r_2")
    assert second.held and not first.held
    second.release()


def test_the_lock_is_not_written_through_a_link(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("keep")
    (tmp_path / "lock").symlink_to(target)
    with pytest.raises(DesktopBusy):
        DesktopLock(tmp_path / "lock").acquire("r_1")
    assert target.read_text() == "keep"


SCREEN = StartScreen(app="TextEdit", version="1", folder="/run", fixture="ticket", model="pure - local model m")


def test_the_start_screen_names_the_app_files_model_and_stop() -> None:
    text = "\n".join(start_lines(SCREEN))
    assert all(part in text for part in ("TextEdit 1", "/run", "'ticket'", "pure - local model m", "Ctrl+C"))


@pytest.mark.parametrize(("answer", "starts"), [("\n", True), ("\r\n", True), ("", False), ("n\n", False), ("yes\n", False)])
def test_only_enter_starts_the_run(answer: str, starts: bool) -> None:
    assert ask(SCREEN, io.StringIO(answer), io.StringIO()) is starts


def test_ctrl_c_at_the_start_screen_is_a_no() -> None:
    class Interrupted(io.StringIO):
        def readline(self, *_: Any) -> str:  # type: ignore[override]
            signal.raise_signal(signal.SIGINT)
            time.sleep(1)
            return "\n"

    before = signal.getsignal(signal.SIGINT)
    assert ask(SCREEN, Interrupted(), io.StringIO()) is False
    assert signal.getsignal(signal.SIGINT) is before


def test_a_pipe_is_not_a_tester() -> None:
    closed = io.StringIO()
    closed.close()
    assert not is_interactive(io.StringIO("\n")) and not is_interactive(None) and not is_interactive(closed)


def test_the_first_ctrl_c_stops_the_run_and_the_second_ends_hercules() -> None:
    gate, said, before = DispatchGate(), [], signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt), ctrl_c_stops(gate, said.append):
        signal.raise_signal(signal.SIGINT)
        time.sleep(0.01)
        assert gate.reason == "stopped by the tester (Ctrl+C)" and len(said) == 1
        signal.raise_signal(signal.SIGINT)
        time.sleep(1)
    assert signal.getsignal(signal.SIGINT) is before


def test_the_stop_window_runs_no_file_from_the_folder_the_run_was_started_in(tmp_path: Path) -> None:
    (tmp_path / "tkinter.py").write_text("import pathlib\npathlib.Path('ran').touch()\n", encoding="utf-8")
    env = {name: value for name, value in os.environ.items() if name not in ("DISPLAY", "WAYLAND_DISPLAY", "PYTHONSAFEPATH")}
    subprocess.run(WindowStop()._command, cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    assert not (tmp_path / "ran").exists()


def _window(script: str) -> WindowStop:
    return WindowStop((sys.executable, "-c", f"import sys, time\nprint('ready', flush=True)\n{script}"))


def test_the_stop_window_stops_the_run() -> None:
    heard: list[str] = []
    stop = _window("print('stop', flush=True); sys.stdin.read()")
    stop.show(heard.append)
    deadline = time.monotonic() + 5
    while not heard and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.hide()
    time.sleep(0.05)
    assert heard == ["stopped by the tester (Stop)"]


def test_a_stop_window_that_disappears_stops_the_run_and_a_hidden_one_does_not() -> None:
    lost: list[str] = []
    _window("").show(lost.append)
    kept: list[str] = []
    stop = _window("sys.stdin.read()")
    stop.show(kept.append)
    stop.hide()
    deadline = time.monotonic() + 5
    while not lost and time.monotonic() < deadline:
        time.sleep(0.01)
    assert lost == ["the Stop window closed"] and kept == []


def test_no_stop_control_means_no_run() -> None:
    # The second closes its output and lives on: an ended conversation is not a window either.
    for script in ("raise SystemExit(1)", "import os, time; os.close(1); time.sleep(5)"):
        with pytest.raises(DesktopSetupError, match="could not be shown"):
            WindowStop((sys.executable, "-c", script)).show(lambda reason: None)


# ---------------------------------------------------------------------- the Stop notification (Linux)


class PlayedNotifications:
    """A notification service on a private bus: shows, dismisses and presses."""

    def __init__(self, address: str, capabilities: tuple[str, ...] = ("body", "actions")) -> None:
        from jeepney import message_bus
        from jeepney.io.blocking import open_dbus_connection

        self.capabilities, self.shown, self.closed, self.stopping = capabilities, [], [], False
        self.bus = open_dbus_connection(address)
        self.bus.send_and_get_reply(message_bus.RequestName("org.freedesktop.Notifications"))
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        from jeepney import HeaderFields, new_method_return

        while not self.stopping:
            try:
                message = self.bus.receive(timeout=0.05)
            except TimeoutError:
                continue
            member = message.header.fields.get(HeaderFields.member)
            if member == "GetCapabilities":
                self.bus.send(new_method_return(message, "as", (list(self.capabilities),)))
            elif member == "Notify":
                self.shown.append(message.body)
                self.bus.send(new_method_return(message, "u", (len(self.shown),)))
            elif member == "CloseNotification":
                self.closed.append(message.body[0])
                self.bus.send(new_method_return(message))

    def signal(self, member: str, signature: str, *body: Any) -> None:
        from jeepney import DBusAddress, new_signal

        self.bus.send(new_signal(DBusAddress("/org/freedesktop/Notifications", interface="org.freedesktop.Notifications"), member, signature, body))

    def end(self) -> None:
        self.stopping = True
        self.thread.join(2)
        self.bus.close()


@pytest.fixture
def private_bus(monkeypatch: pytest.MonkeyPatch) -> Any:
    pytest.importorskip("jeepney")
    if shutil.which("dbus-daemon") is None:
        pytest.skip("needs dbus-daemon")
    daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True)
    assert daemon.stdout is not None
    address = daemon.stdout.readline().strip()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    yield address
    daemon.terminate()
    daemon.wait(5)


def _until(done: Any) -> None:
    deadline = time.monotonic() + 5
    while not done() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert done()


def test_the_stop_notification_comes_back_when_dismissed_and_stops_the_run(private_bus: str) -> None:
    service, heard, stop = PlayedNotifications(private_bus), [], NotificationStop()
    stop.show(heard.append)
    assert service.shown[0][5] == ["stop", "Stop"] and service.shown[0][6]["urgency"] == ("y", 2)
    service.signal("ActionInvoked", "us", 99, "stop")  # another app's notification
    service.signal("NotificationClosed", "uu", 1, 2)
    _until(lambda: len(service.shown) == 2)
    assert heard == []
    service.signal("ActionInvoked", "us", 2, "stop")
    _until(lambda: heard == ["stopped by the tester (Stop)"])
    stop.hide()
    assert service.closed == [2]
    service.end()


def test_the_stop_notification_goes_away_with_the_run(private_bus: str) -> None:
    service, heard, stop = PlayedNotifications(private_bus), [], NotificationStop()
    stop.show(heard.append)
    stop.hide()
    _until(lambda: service.closed == [1])
    service.end()
    assert heard == []


def test_notifications_without_buttons_or_without_a_service_mean_no_run(private_bus: str) -> None:
    with pytest.raises(DesktopSetupError, match="could not be shown"):
        NotificationStop().show(lambda reason: None)
    service = PlayedNotifications(private_bus, capabilities=("body",))
    with pytest.raises(DesktopSetupError, match="no buttons"):
        NotificationStop().show(lambda reason: None)
    service.end()


def test_a_python_without_tkinter_is_named_before_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    for found in (None, object()):
        monkeypatch.setattr("testzeus_hercules.desktop.stop.importlib.util.find_spec", lambda name, found=found: found)
        checked = window_check()
        assert checked.ok is (found is not None) and bool(checked.fix) is (found is None)


def test_a_step_that_acts_and_expects_is_two_questions() -> None:
    read, model = _read([Step(action="Open it", expected='the editor shows "x"')], reading(([OPEN], [SHOWN])))
    assert sorted(request["schema"] for request in model.requests) == ["ActionAnswer", "CheckAnswer"]
    assert [item.kind for item in read.step(1).operations] == ["open"] and read.step(1).checks == (SHOWN,)
    with pytest.raises(ReadingError, match="no step checks anything"):
        _read([Step(action="Open it")], reading(([OPEN], [])))


def test_a_text_that_an_answer_does_not_need_is_dropped() -> None:
    answers = TICKET_READING.but(5, StepAnswer(checks=[check("editor", "approved", "the complete approved ticket")])).but(1, StepAnswer(operations=[op("open", "x", "ticket")]))
    read, _ = _read(_steps(TICKET), answers)
    assert read.step(5).checks == (check("editor", "approved"),) and read.step(1).operations == (op("open"),)


def test_quotes_that_belong_to_the_text_are_kept() -> None:
    text = '"quoted"'
    read, model = _read([Step(action="Open it", expected=f"the editor shows '{text}'")], reading(([OPEN], [check("editor", "contains", text)])))
    assert read.step(1).checks[0].text == text and read.asked_again == 0


def test_occurrences_overlap() -> None:
    assert [occurrences("aa", text) for text in ("aaa", "aa", "a", "aabaa")] == [2, 1, 0, 2]


def test_keys_pressed_before_the_start_screen_do_not_start_the_run() -> None:
    pty = pytest.importorskip("pty")
    ours, theirs = pty.openpty()
    with os.fdopen(theirs, "r") as terminal:
        os.write(ours, b"\n")
        time.sleep(0.1)
        answers: list[bool] = []
        asking = threading.Thread(target=lambda: answers.append(ask(SCREEN, terminal, io.StringIO())))
        asking.start()
        time.sleep(0.3)
        assert answers == []  # still waiting: the early Enter was dropped
        os.write(ours, b"\n")
        asking.join(5)
    os.close(ours)
    assert answers == [True]


def test_the_file_is_checked_after_the_reopening_not_before() -> None:
    steps = [Step(action="x", expected="x"), Step(action="x", expected="x")]
    with pytest.raises(ReadingError, match="check that the saved file has the expected text after reopening"):
        _read(steps, reading(([OPEN, EDIT, SAVE], [SAVED]), ([CLOSE, REOPEN], [SHOWN])))


@pytest.mark.parametrize(
    ("step", "answer", "said"),
    [
        (
            Step(action="Open it", expected='the editor shows "a" and "b"'),
            StepAnswer(operations=[OPEN], checks=[check("editor", "contains", "a")]),
            "quotes 'b', and no contains or absent check uses it",
        ),
        # The quote is copied where it has no effect: that is not using it.
        (Step(action="Open it", expected='the editor shows "b"'), StepAnswer(operations=[OPEN], checks=[check("editor", "approved", "b")]), "quotes 'b'"),
        (Step(action='Open "other.txt"', expected="x"), StepAnswer(operations=[op("open", text="other.txt")], checks=[SHOWN]), "quotes 'other.txt'"),
        (Step(action='Open it and check that it has "b"', expected="x"), StepAnswer(operations=[OPEN], checks=[SHOWN]), "a check needs a step of its own"),
    ],
)
def test_a_quoted_text_the_reading_left_out_is_never_dropped(step: Step, answer: StepAnswer, said: str) -> None:
    with pytest.raises(ReadingError, match=said):
        _read([step], CaseAnswers((answer,)))


def test_a_judgement_covers_the_whole_expectation() -> None:
    read, _ = _read([Step(action="Open it", expected='it reads like a "finished" ticket')], reading(([OPEN], [check("editor", "meaning"), check("file", "approved")])))
    assert len(read.step(1).checks) == 2


def test_a_secret_written_out_in_a_step_is_refused_not_typed_as_its_mask() -> None:
    model = ScriptedReader(TICKET_READING)
    with pytest.raises(ReadingError, match="step 2 holds the value of a secret"):
        asyncio.run(read_case(_steps(TICKET), model, lambda text: text.replace("Resolved", "******")))
    assert model.requests == []
