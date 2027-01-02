"""Whole desktop runs through the run graph and ``hercules run``, with a fake editor: both flows, every injected fault,
every takeover, Stop, what is left open, what is sent to a model, and who may start one."""

from __future__ import annotations

import asyncio
import io
import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import pytest

from testzeus_hercules.cases.gherkin import compile_feature
from testzeus_hercules.cases.models import EnvironmentRef, RunResult, SecretRef
from testzeus_hercules.cli.run import RunCommandDeps, RunOptions, run_command
from testzeus_hercules.decide.backends.stub import StubDecider
from testzeus_hercules.decide.contract import NoulAnswer
from testzeus_hercules.desktop.contracts import AccessLost, Check, NotInFront
from testzeus_hercules.desktop.grant import DesktopGrant
from testzeus_hercules.desktop.lock import DesktopLock
from testzeus_hercules.engine.run_graph import RunDeps, run_case
from testzeus_hercules.export import ExportError, export_run
from testzeus_hercules.kernel.run_context import ListEventSink, RunContext
from testzeus_hercules.kernel.settings import Settings
from testzeus_hercules.kernel.telemetry import RecordingTransport, TelemetryClient

from tests.v2.fixtures.fake_desktop import FAST, HANDOVER, HANDOVER_READING, LINE, TICKET, TICKET_BEFORE, TICKET_READING, FakeEditor, ScriptedReader, StepAnswer, check, grant_for, op, reading

SENTINEL = "SENTINEL-other-window-4417"


class Interpreter:
    model_id = ""

    def __init__(self, model: Any) -> None:
        self.model = model


class Run:
    """One run with a fake editor, and what it left behind."""

    def __init__(
        self,
        tmp_path: Path,
        editor: FakeEditor,
        *,
        text: str = TICKET,
        answer: Any = TICKET_READING,
        fixture: str = "ticket",
        decider: Any = None,
        ready: Callable[[DesktopGrant], None] | None = None,
        **grant: Any,
    ) -> None:
        self.editor, self.model = editor, answer if isinstance(answer, ScriptedReader) else ScriptedReader(answer)
        self.grant: DesktopGrant = grant_for(editor, tmp_path / "lock", **grant)
        if ready is not None:
            ready(self.grant)
        self.case = compile_feature(text).model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor", "fixture": fixture}})})
        settings = Settings.load(tmp_path / "project", env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1"})
        self.events = ListEventSink()
        telemetry = TelemetryClient(settings, RunContext.create(settings).paths, transport=RecordingTransport())
        self.ctx = RunContext.create(settings, events=self.events, telemetry=telemetry)
        self.decider = decider or StubDecider()
        self.result: RunResult = asyncio.run(run_case(self.case, self.ctx, RunDeps(decider=self.decider, interpreter=Interpreter(self.model), desktop=self.grant)))  # type: ignore[arg-type]
        self.dir = self.ctx.paths.run_dir(self.ctx.run_id)
        record = self.dir / "desktop.json"
        self.record: dict[str, Any] = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}

    def step(self, number: int) -> Any:
        return self.result.steps[number - 1]

    @property
    def sent(self) -> list[str]:
        return [entry["operation"] for entry in self.record["dispatches"] if entry["outcome"] != "not_sent"]


# ---------------------------------------------------------------------- the two flows


@pytest.mark.parametrize("hides", [True, False])
def test_the_ticket_flow_passes_and_proves_it(tmp_path: Path, hides: bool) -> None:
    run = Run(tmp_path, FakeEditor(hides_final_newline=hides), platform="linux" if hides else "windows")

    assert run.result.status == "passed", run.result.summary_text()
    assert run.sent == ["open", "replace", "save", "close", "reopen", "close"]
    assert run.record["left_open"] is None and run.record["screenshots"] == 0 and run.record["shut"] == "the run ended"
    assert run.grant.stop.hidden and not run.grant.lock.held  # type: ignore[attr-defined]
    checks = [entry["check"] for number in range(1, 7) for entry in json.loads((run.dir / "steps" / str(number) / "assertions.json").read_text())["assertions"]]
    assert checks == ["edit", "save", "editor_approved", "file_approved"]


def test_the_second_flow_uses_the_same_tools_with_other_data(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(), text=HANDOVER, answer=HANDOVER_READING, fixture="ticket-handover")

    assert run.result.status == "passed", run.result.summary_text()
    assert run.sent == ["open", "append", "save", "save", "close", "reopen", "close"]
    assert next((run.dir / "desktop").glob("*.txt")).read_text(encoding="utf-8") == TICKET_BEFORE + LINE + "\n"


def test_the_case_and_data_hashes_are_the_same_on_every_platform(tmp_path: Path) -> None:
    records = [Run(tmp_path / name, FakeEditor(hides_final_newline=name == "linux"), platform=name).record for name in ("linux", "windows", "macos")]  # type: ignore[arg-type]

    assert len({record["case_sha256"] for record in records}) == 1 and len({json.dumps(record["fixture"]) for record in records}) == 1
    assert [record["platform"] for record in records] == ["linux", "windows", "macos"]


# ---------------------------------------------------------------------- injected faults: none may pass


def _restore(editor: FakeEditor) -> None:
    assert editor.path is not None
    editor.path.write_text(TICKET_BEFORE, encoding="utf-8")


def _other_document(editor: FakeEditor) -> None:
    editor.document = "/home/tester/notes.txt"


def _truncate(editor: FakeEditor) -> None:
    if editor.calls.count("launch") == 2 and editor.text:
        editor.text = editor.text.split("\n")[0]


def _unreadable(editor: FakeEditor) -> None:
    editor.unreadable = editor.calls.count("launch") == 2


def _second_tab(editor: FakeEditor) -> None:
    editor.ambiguous = "2 open documents" if editor.calls.count("launch") == 2 else None


@pytest.mark.parametrize(
    ("hooks", "step", "status", "said"),
    [
        ({"after": {"close": _restore}}, 4, "failed", "no longer holds what was saved: line 2 is 'Status: Open', not 'Status: Resolved'"),
        ({"after": {"save": _other_document}}, 3, "blocked", "another document is in front"),
        ({"after": {"launch": _truncate}}, 4, "failed", "does not show what is on disk: the text ends early after line 1"),
        ({"after": {"launch": _unreadable}}, 4, "unverified", "could not be read"),
        ({"after": {"launch": _second_tab}}, 4, "blocked", "could not be told apart (2 open documents)"),
    ],
    ids=["stale-disk", "wrong-owner", "truncated-text", "missing-read", "stale-tab"],
)
def test_an_injected_fault_is_found_at_its_check_or_guard(tmp_path: Path, hooks: dict[str, Any], step: int, status: str, said: str) -> None:
    run = Run(tmp_path, FakeEditor(**hooks))

    assert run.result.status == "failed" and run.step(step).status == status and said in (run.step(step).actual or "")
    assert all(item.status == "passed" for item in run.result.steps[: step - 1])


def test_an_old_file_under_a_right_looking_editor_never_passes(tmp_path: Path) -> None:
    """The editor shows the new text from memory while the disk holds the old one: at the reopening, or only later."""

    def lie_at(look: int) -> Any:
        def lie(editor: FakeEditor) -> None:
            if editor.calls.count("launch") == 2:
                editor.reopened_looks = getattr(editor, "reopened_looks", 0) + 1  # type: ignore[attr-defined]
                if editor.reopened_looks == look:  # type: ignore[attr-defined]
                    _restore(editor)

        return lie

    at_once = Run(tmp_path / "1", FakeEditor(before={"observe": lie_at(1)}))
    assert at_once.step(4).status == "failed" and "does not show what is on disk" in (at_once.step(4).actual or "")
    later = Run(tmp_path / "2", FakeEditor(before={"observe": lie_at(3)}))
    assert [step.status for step in later.result.steps] == ["passed"] * 5 + ["failed"]
    assert json.loads((later.dir / "steps" / "6" / "assertions.json").read_text())["first_failing"] == "file_approved"


def test_nothing_is_checked_while_the_reopened_editor_is_still_loading(tmp_path: Path) -> None:
    """An empty page shows no "Status: Open" either: a check that a text is gone must wait for the document."""
    text = TICKET.replace("the editor shows the complete approved ticket", 'the editor no longer shows "Status: Open" but still shows "Owner: Support"')
    answer = TICKET_READING.but(5, StepAnswer(checks=[check("editor", "absent", "Status: Open"), check("editor", "contains", "Owner: Support")]))

    def load_late(editor: FakeEditor) -> None:
        if editor.calls.count("launch") == 2:
            full, at, editor.text = editor.text, editor.looks + 6, ""

            def look(editor: FakeEditor) -> None:
                if editor.looks >= at:
                    editor.text = full
                    editor.before.clear()

            editor.before["observe"] = look

    run = Run(tmp_path, FakeEditor(after={"launch": load_late}), text=text, answer=answer)

    shown = [entry for entry in json.loads((run.dir / "steps" / "5" / "assertions.json").read_text())["assertions"]]
    assert run.result.status == "passed" and [entry["verdict"] for entry in shown] == ["passed", "passed"]
    assert run.editor.before == {}  # the text had loaded before anything was checked


@pytest.mark.parametrize("when", ["close", "launch", "check"])
def test_a_lost_edit_fails_even_when_the_checks_hold_for_the_old_text_too(tmp_path: Path, when: str) -> None:
    """Both checks look for a text that was there before the edit: only what was saved can tell."""
    text = TICKET.replace("the editor shows the complete approved ticket", 'the editor shows "Ticket: TZ-1042"').replace(
        "the saved file matches the complete approved ticket", 'the saved file has "Owner: Support"'
    )
    answer = TICKET_READING.but(5, StepAnswer(checks=[check("editor", "contains", "Ticket: TZ-1042")])).but(6, StepAnswer(checks=[check("file", "contains", "Owner: Support")]))

    def lose(editor: FakeEditor) -> None:
        if when == "close" or editor.calls.count("launch") == 2:
            _restore(editor)
            if when == "launch":
                editor.text = TICKET_BEFORE.removesuffix("\n")

    hooks: dict[str, Any] = {"after": {when: lose}}
    if when == "check":  # after the reopening, before the file is checked
        seen = {"looks": 0}

        def late(editor: FakeEditor) -> None:
            if editor.calls.count("launch") == 2:
                seen["looks"] += 1
                if seen["looks"] == 3:
                    _restore(editor)

        hooks = {"before": {"observe": late}}
    run = Run(tmp_path, FakeEditor(**hooks), text=text, answer=answer)

    step = run.step(6 if when == "check" else 4)
    assert run.result.status == "failed" and step.status == "failed" and "'Status: Open', not 'Status: Resolved'" in (step.actual or "")


@pytest.mark.parametrize(
    ("editor", "step", "said"),
    [
        (FakeEditor(ignore={"replace"}), 2, "did not take the edit (it was sent once)"),
        (FakeEditor(after={"replace": lambda editor: setattr(editor, "text", (editor.text or "") + "!")}), 2, "changed in another way"),
        (FakeEditor(ignore={"save"}), 3, "does not hold what the editor shows"),
        (FakeEditor(ignore={"close"}), 4, "did not close"),
        (FakeEditor(after={"launch": lambda editor: setattr(editor, "text", "other")}), 1, "does not show the prepared document"),
        (FakeEditor(after={"save": lambda editor: editor.path.write_bytes(b"{\\rtf1}")}), 3, "rich text"),  # type: ignore[union-attr]
    ],
    ids=["edit-ignored", "edit-elsewhere", "save-ignored", "close-ignored", "other-text", "rich-text"],
)
def test_an_action_that_did_not_do_its_work_never_passes(tmp_path: Path, editor: FakeEditor, step: int, said: str) -> None:
    run = Run(tmp_path, editor)

    assert run.result.status in ("failed", "error") and run.step(step).status in ("failed", "error")
    assert said in (run.step(step).actual or "")


@pytest.mark.parametrize("found", [0, 2])
def test_the_text_to_replace_must_be_there_exactly_once(tmp_path: Path, found: int) -> None:
    project = tmp_path / "project" / ".hercules" / "desktop" / "fixtures"
    project.mkdir(parents=True)
    (project / "odd.json").write_text(json.dumps({"before": "Status: Open\n" * found + "x\n", "approved": "x\n"}))
    run = Run(tmp_path, FakeEditor(), fixture="odd")

    assert run.step(2).status == "failed" and f"{found} times" in (run.step(2).actual or "") and "replace" not in run.sent


@pytest.mark.parametrize("hides", [True, False])
@pytest.mark.parametrize("before", ["a\n", "a\n\n", "\n"])
def test_a_line_is_appended_after_whatever_the_document_ends_with(tmp_path: Path, hides: bool, before: str) -> None:
    folder = tmp_path / "project" / ".hercules" / "desktop" / "fixtures"
    folder.mkdir(parents=True)
    (folder / "end.json").write_text(json.dumps({"before": before, "approved": f"{before}{LINE}\n"}))
    run = Run(tmp_path, FakeEditor(hides_final_newline=hides), text=HANDOVER, answer=HANDOVER_READING, fixture="end", platform="linux" if hides else "windows")
    assert run.result.status == "passed", run.result.summary_text()


# ---------------------------------------------------------------------- writes are never repeated


@pytest.mark.parametrize("call", ["replace", "save", "close"])
def test_a_write_whose_answer_is_lost_is_looked_at_not_sent_again(tmp_path: Path, call: str) -> None:
    run = Run(tmp_path, FakeEditor(uncertain={call}))

    assert run.result.status == "passed", run.result.summary_text()
    assert run.editor.calls.count(call) == (2 if call == "close" else 1)  # the second close is the run's own tidying
    assert "unknown" in [entry["outcome"] for entry in run.record["dispatches"]]


def test_an_append_whose_answer_is_lost_adds_one_line(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(uncertain={"replace"}), text=HANDOVER, answer=HANDOVER_READING, fixture="ticket-handover")
    assert run.result.status == "passed" and run.editor.calls.count("replace") == 1


@pytest.mark.parametrize(("times", "passes"), [(2, True), (3, False)])
def test_a_stale_look_is_taken_again_at_most_twice(tmp_path: Path, times: int, passes: bool) -> None:
    run = Run(tmp_path, FakeEditor(stale={"replace": times}))

    assert (run.result.status == "passed") is passes and run.editor.calls.count("replace") == int(passes)


# ---------------------------------------------------------------------- takeover and Stop


def _set(**values: Any) -> Any:
    return lambda editor: [setattr(editor, name, value) for name, value in values.items()]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (_set(front=False), "another window has the focus"),
        (_set(document="/home/tester/notes.txt"), "another document is in front"),
        (_set(modal="Save Changes?"), "an unexpected dialog opened (Save Changes?)"),
        (_set(locked=True), "the desktop was locked"),
        (_set(alive=False), "the editor ended"),
        (_set(document=None), "no longer open"),
    ],
    ids=["focus", "tab", "dialog", "lock", "ended", "closed"],
)
def test_a_takeover_stops_everything_even_when_the_window_comes_back(tmp_path: Path, change: Any, said: str) -> None:
    editor = FakeEditor()

    def take_over(editor: FakeEditor) -> None:
        change(editor)
        editor.after.clear()

        def give_back(editor: FakeEditor) -> None:
            if editor.looks > give_back.at + 3:  # type: ignore[attr-defined]
                _set(front=True, document=str(editor.path), modal=None, locked=False, alive=True)(editor)

        give_back.at = editor.looks  # type: ignore[attr-defined]
        editor.before["observe"] = give_back

    editor.after["replace"] = take_over
    run = Run(tmp_path, editor)

    assert run.result.status == "failed" and run.step(2).status == "blocked" and said in (run.step(2).actual or "")
    assert run.sent == ["open", "replace"] and "save" not in editor.calls and "close" not in editor.calls
    assert run.record["left_open"] is None if said == "the editor ended" else any("left open" in hint for hint in run.result.hints)
    assert next((run.dir / "desktop").glob("*.txt")).read_text() == TICKET_BEFORE  # nothing reached the file


def test_a_permission_taken_back_is_a_takeover(tmp_path: Path) -> None:
    def revoke(editor: FakeEditor) -> None:
        def refuse(_: FakeEditor) -> None:
            raise AccessLost("the Accessibility permission was taken back")

        editor.before["observe"] = refuse

    run = Run(tmp_path, FakeEditor(after={"replace": revoke}))

    assert run.result.status == "failed" and run.step(2).status == "blocked" and "permission was taken back" in (run.step(2).actual or "")
    assert run.sent == ["open", "replace"] and run.record["left_open"]


@pytest.mark.parametrize("when", ["replace", "save"])
def test_stop_cancels_the_run_and_nothing_more_is_sent(tmp_path: Path, when: str) -> None:
    editor = FakeEditor()

    def press_stop_after(grant: DesktopGrant) -> None:
        editor.after[when] = lambda _: grant.gate.stop("stopped by the tester (Stop)")

    run = Run(tmp_path, editor, ready=press_stop_after)

    assert run.result.status == "cancelled" and run.sent[-1] == when and run.record["by_tester"] is True
    assert run.record["left_open"] and run.record["acknowledged_ms"] < 1000
    assert not run.grant.lock.held


def test_stop_works_while_the_model_is_thinking(tmp_path: Path) -> None:
    model = ScriptedReader(None)

    def press_stop_while_reading(grant: DesktopGrant) -> None:
        async def think() -> Any:
            grant.gate.stop("stopped by the tester (Stop)")
            await asyncio.sleep(30)

        model.answers = [think]

    run = Run(tmp_path, FakeEditor(), answer=model, ready=press_stop_while_reading)

    assert run.result.status == "cancelled" and run.result.duration_s < 2 and run.editor.calls == ["detach"]
    assert run.record["acknowledged_ms"] < 1000 and run.record["dispatches"] == []


def test_stop_while_the_editor_opens_says_where_the_document_is(tmp_path: Path) -> None:
    editor = FakeEditor()

    def stop_while_opening(grant: DesktopGrant) -> None:
        def launched(_: FakeEditor) -> None:
            grant.gate.stop("stopped by the tester (Stop)")
            time.sleep(0.5)  # the editor is slow to answer; the run has been cancelled meanwhile

        editor.after["launch"] = launched

    run = Run(tmp_path, editor, ready=stop_while_opening)

    assert run.result.status == "cancelled" and run.record["left_open"] and any("left open" in hint for hint in run.result.hints)
    assert (run.dir / "desktop" / "editor").is_dir()  # the editor is still using it


def test_the_tester_is_told_where_the_stop_control_is(tmp_path: Path) -> None:
    told: list[str] = []
    Run(tmp_path, FakeEditor(), ready=lambda grant: setattr(grant, "tell", told.append))
    assert told == ["To stop: a fake button, or Ctrl+C here."]


def test_an_editor_that_dies_while_it_opens_is_an_error_at_once(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(after={"launch": _set(alive=False)}), limits=replace(FAST, open_s=30.0))

    assert run.result.status == "error" and "ended before it showed the document" in (run.step(1).actual or "") and run.result.duration_s < 5
    assert run.record["left_open"] is None and not any("left open" in hint for hint in run.result.hints)


def test_a_document_with_unsaved_changes_is_never_closed(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(ignore={"save"}))

    assert "close" not in run.editor.calls and run.record["left_open"] == str(next((run.dir / "desktop").glob("*.txt")))


# ---------------------------------------------------------------------- before the run


def test_a_second_run_is_refused_without_any_input(tmp_path: Path) -> None:
    other = DesktopLock(tmp_path / "lock")
    other.acquire("r_other")
    run = Run(tmp_path, FakeEditor())
    other.release()

    assert run.result.status == "error" and "r_other" in run.result.hints[0] and run.editor.calls == ["detach"] and run.model.requests == []


def test_a_missing_permission_is_named_with_its_fix_and_nothing_is_sent(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(problems=(Check("permission", False, "no Accessibility permission", "turn it on in System Settings"),)))

    assert run.result.status == "error" and "no Accessibility permission (turn it on in System Settings)" in run.result.hints[0]
    assert run.editor.calls == ["detach"] and run.model.requests == [] and run.grant.screens == []  # type: ignore[attr-defined]


def test_ctrl_c_before_the_start_screen_never_shows_it(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(), ready=lambda grant: grant.gate.stop("stopped by the tester (Ctrl+C)"))
    assert run.result.status == "cancelled" and run.grant.screens == [] and run.editor.calls == []  # type: ignore[attr-defined]


def test_the_tester_says_no(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(), agrees=False)
    assert run.result.status == "cancelled" and run.editor.calls == ["detach"] and run.model.requests == []


def test_the_start_screen_comes_before_the_model_and_says_where_steps_go(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor())
    screen = run.grant.screens[0]  # type: ignore[attr-defined]
    assert screen.model == "a scripted model" and screen.folder == str(run.dir / "desktop") and screen.fixture == "ticket"


def test_a_case_that_cannot_run_is_refused_before_the_editor_opens(tmp_path: Path) -> None:
    answer = reading(*[(list(item.operations), list(item.checks)) for item in TICKET_READING.steps[:5]], ([], [check("editor", "approved")]))
    run = Run(tmp_path, FakeEditor(), answer=ScriptedReader(answer))
    assert run.result.status == "error" and "check that the saved file has the expected text" in run.result.hints[0] and run.editor.calls == ["detach"]


# ---------------------------------------------------------------------- privacy and evidence


def _everything(folder: Path) -> str:
    return "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in folder.rglob("*") if path.is_file())


def test_nothing_on_the_screen_reaches_the_model_or_an_artifact(tmp_path: Path) -> None:
    editor = FakeEditor(after={"save": _set(document=f"/home/tester/{SENTINEL}.txt", text=SENTINEL)})
    run = Run(tmp_path, editor)

    assert run.result.status == "failed"
    asked = json.dumps(run.model.requests)
    assert SENTINEL not in asked and "Owner: Support" not in asked and str(tmp_path) not in asked
    assert SENTINEL not in _everything(run.dir) and SENTINEL not in json.dumps([dict(event.data) for event in run.events.events], default=str)


@pytest.mark.parametrize(
    ("hooks", "category"),
    [({"after": {"close": _restore}}, "unclassified"), ({"after": {"replace": lambda editor: setattr(editor, "front", False)}}, "environment")],
    ids=["failed-check", "takeover"],
)
def test_a_failure_that_quotes_the_document_is_not_sent_to_a_model(tmp_path: Path, hooks: dict[str, Any], category: str) -> None:
    class Nobody:
        engine = "stub"

        async def decide(self, request: Any, *, purpose: str) -> Any:
            raise AssertionError(f"a model was asked ({purpose})")

    run = Run(tmp_path, FakeEditor(**hooks), decider=Nobody())

    assert run.result.status == "failed" and run.result.failure is not None and run.result.failure.category == category
    assert "not sent to a model" in " ".join(run.result.failure.signals)


def test_an_outcome_only_a_model_can_judge_sends_the_runs_document_and_no_image(tmp_path: Path) -> None:
    text = TICKET + "    And the ticket reads as finished work\n"
    answer = TICKET_READING.and_then(StepAnswer(checks=[check("editor", "meaning")]))

    class Judge:
        engine = "stub"

        def __init__(self, probability: float) -> None:
            self.probability, self.requests = probability, []

        async def decide(self, request: Any, *, purpose: str) -> Any:
            self.requests.append(request)
            decision = await StubDecider().decide(request, purpose=purpose)
            return decision.model_copy(update={"answers": {key: NoulAnswer(noul=self.probability) for key in request.questions}})

    for probability, status in ((0.95, "passed"), (0.5, "unverified"), (0.05, "failed")):
        decider = Judge(probability)
        run = Run(tmp_path / status, FakeEditor(), text=text, answer=ScriptedReader(answer), decider=decider)
        assert run.step(7).status == status, run.result.summary_text()
        assert "Status: Resolved" in str(decider.requests[0].state) and "screenshot" not in decider.requests[0].state


def test_a_secret_is_typed_but_never_sent_or_written_down(tmp_path: Path) -> None:
    case = compile_feature(TICKET.replace('"Status: Resolved"', '"Status: {{pin}}"'), test_data={"pin": SecretRef(secret="DESK_PIN")})
    case = case.model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor"}})})
    answers = TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: Open", "Status: {{pin}}")]))
    model, editor = ScriptedReader(answers), FakeEditor()
    settings = Settings.load(tmp_path / "p", env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
    ctx = RunContext.create(settings)
    deps = RunDeps(decider=StubDecider(), interpreter=Interpreter(model), env={"DESK_PIN": "fake-pin-889133"}, desktop=grant_for(editor, tmp_path / "lock"))  # type: ignore[arg-type]
    result = asyncio.run(run_case(case, ctx, deps))
    run_dir = ctx.paths.run_dir(ctx.run_id)

    assert result.steps[1].status == "passed" and result.status == "failed"  # the approved text has no pin
    assert "fake-pin-889133" in editor.saved  # it was typed and saved; the closed document is masked like all other evidence
    evidence = "\n".join(path.read_text(errors="replace") for path in run_dir.rglob("*") if path.is_file())
    assert "fake-pin-889133" not in evidence and "fake-pin-889133" not in json.dumps(model.requests)


@pytest.mark.parametrize("secret", ["fake'pa\\ss-77\"x", "fakekey-" + "k" * 300, "fake\tpin\u200b99"], ids=["quotes", "long", "unusual"])
def test_a_secret_is_masked_before_a_line_is_quoted_or_cut(tmp_path: Path, secret: str) -> None:
    case = compile_feature(TICKET.replace('"Status: Resolved"', '"Status: {{pin}}"'), test_data={"pin": SecretRef(secret="DESK_PIN")})
    case = case.model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor"}})})
    model = ScriptedReader(TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: Open", "Status: {{pin}}")])))
    settings = Settings.load(tmp_path / "p", env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
    deps = RunDeps(decider=StubDecider(), interpreter=Interpreter(model), env={"DESK_PIN": secret}, desktop=grant_for(FakeEditor(), tmp_path / "lock"))  # type: ignore[arg-type]
    result = asyncio.run(run_case(case, RunContext.create(settings), deps))

    (failed,) = [step for step in result.steps if step.status == "failed"]
    assert "line 2 is 'Status: ******'" in (failed.actual or "") and "fake" not in result.model_dump_json()


def test_a_secret_is_masked_when_the_case_itself_closes_the_document(tmp_path: Path) -> None:
    text = TICKET.replace('"Status: Resolved"', '"Status: {{pin}}"')
    text = text.replace("the editor shows the complete approved ticket", 'the editor shows "Ticket: TZ-1042"')
    text = text.replace("the saved file matches the complete approved ticket", 'the saved file has "Owner: Support"').rstrip() + "\n    When I close the document\n"
    case = compile_feature(text, test_data={"pin": SecretRef(secret="DESK_PIN")})
    case = case.model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor"}})})
    answers = (
        TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: Open", "Status: {{pin}}")]))
        .but(5, StepAnswer(checks=[check("editor", "contains", "Ticket: TZ-1042")]))
        .but(6, StepAnswer(checks=[check("file", "contains", "Owner: Support")]))
        .and_then(StepAnswer(operations=[op("close")]))
    )
    editor = FakeEditor()
    settings = Settings.load(tmp_path / "p", env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
    ctx = RunContext.create(settings)
    deps = RunDeps(decider=StubDecider(), interpreter=Interpreter(ScriptedReader(answers)), env={"DESK_PIN": "fake-pin-889133"}, desktop=grant_for(editor, tmp_path / "lock"))  # type: ignore[arg-type]
    result = asyncio.run(run_case(case, ctx, deps))

    document = next((ctx.paths.run_dir(ctx.run_id) / "desktop").glob("*.txt")).read_text()
    assert result.status == "passed" and editor.calls.count("close") == 2 and "fake-pin-889133" in editor.saved, result.summary_text()
    assert "Status: ******" in document and "fake-pin-889133" not in document


@pytest.mark.parametrize("late", [False, True], ids=["the edit shows at once", "the edit shows only later"])
def test_losing_the_focus_right_after_an_edit_stops_the_run_even_when_it_comes_back(tmp_path: Path, late: bool) -> None:
    def leave(editor: FakeEditor) -> None:
        editor.front, editor.unreadable, away = False, late, editor.looks + 1

        def back(editor: FakeEditor) -> None:
            if editor.looks >= away:  # one look has no focus, the next one has it again and shows the edited text
                editor.front, editor.unreadable = True, False

        editor.before["observe"] = back

    run = Run(tmp_path, FakeEditor(after={"replace": leave}))
    assert run.result.status == "failed" and run.step(2).status == "blocked"
    assert "after the edit, another window has the focus" in (run.step(2).actual or "")
    assert "save" not in run.editor.calls and "close" not in run.editor.calls


def _dialog_at(look: int) -> Any:
    """A dialog that is there for one look only, counted from the document's first opening or its reopening."""

    def start(editor: FakeEditor) -> None:
        at = editor.looks + look

        def dialog(editor: FakeEditor) -> None:
            editor.modal = "Open" if editor.looks + 1 == at else None

        editor.before["observe"] = dialog

    return start


def test_a_dialog_seen_during_a_check_stops_the_run_even_when_it_goes_away(tmp_path: Path) -> None:
    reopened = _dialog_at(3)  # 1: the document shows; 2: the step's evidence; 3: the check
    run = Run(tmp_path, FakeEditor(after={"launch": lambda editor: reopened(editor) if editor.calls.count("launch") == 2 else None}))
    assert run.result.status == "failed" and run.step(5).status == "blocked"
    assert "during the check, an unexpected dialog opened (Open)" in (run.step(5).actual or "") and run.sent == ["open", "replace", "save", "close", "reopen"]


def test_a_dialog_seen_while_evidence_is_written_stops_the_run_too(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor(after={"launch": _dialog_at(2)}))
    assert run.result.status == "failed" and run.step(1).status == "blocked" and "after the step, an unexpected dialog opened (Open)" in (run.step(1).actual or "")
    assert run.sent == ["open"]


@pytest.mark.parametrize("after", ["replace", "save"])
def test_an_edit_undone_in_the_editor_and_on_disk_is_not_saved_or_closed(tmp_path: Path, after: str) -> None:
    """The editor and the file agree, and every remaining check holds for the old text too."""
    text = TICKET.replace("the editor shows the complete approved ticket", 'the editor shows "Ticket: TZ-1042"').replace(
        "the saved file matches the complete approved ticket", 'the saved file has "Owner: Support"'
    )
    answer = TICKET_READING.but(5, StepAnswer(checks=[check("editor", "contains", "Ticket: TZ-1042")])).but(6, StepAnswer(checks=[check("file", "contains", "Owner: Support")]))

    def undo(editor: FakeEditor) -> None:
        at = editor.looks + (2 if after == "replace" else 1)  # the edit's own look, the step's evidence, and then this

        def undone(editor: FakeEditor) -> None:
            if editor.looks == at:
                _restore(editor)
                editor.text = TICKET_BEFORE.removesuffix("\n")
                editor.before.clear()

        editor.before["observe"] = undone

    run = Run(tmp_path, FakeEditor(after={after: undo}), text=text, answer=answer)
    step = run.step(3 if after == "replace" else 4)
    assert run.result.status == "failed" and step.status == "failed", run.result.summary_text()
    assert "line 2 is 'Status: Open', not 'Status: Resolved'" in (step.actual or "")


def test_access_lost_after_the_last_step_fails_the_run(tmp_path: Path) -> None:
    whole = FakeEditor()
    assert Run(tmp_path / "whole", whole).result.status == "passed"

    def lost(editor: FakeEditor) -> None:
        if editor.looks + 1 == last:
            raise AccessLost("the permission was taken back")

    for last in range(whole.looks, 0, -1):
        run = Run(tmp_path / str(last), FakeEditor(before={"observe": lost}))
        if run.step(6).status != "passed":
            break
    assert run.result.status == "failed" and run.step(6).status == "blocked" and "after the step, the permission was taken back" in (run.step(6).actual or "")


def test_a_dialog_seen_after_the_last_step_fails_the_run(tmp_path: Path) -> None:
    looks = FakeEditor()
    assert Run(tmp_path / "one", looks).result.status == "passed"

    def dialog(editor: FakeEditor) -> None:
        editor.modal = "Open" if editor.calls.count("launch") == 2 and editor.looks + 1 == last else None

    for last in range(looks.looks, 0, -1):  # the last look of the run that is not for closing the document
        run = Run(tmp_path / str(last), FakeEditor(before={"observe": dialog}))
        if run.step(6).status != "passed":
            break
    assert run.result.status == "failed" and run.step(6).status == "blocked" and "after the step, an unexpected dialog" in (run.step(6).actual or "")


@pytest.mark.parametrize("gone", [{"front": False}, {"modal": "Welcome"}], ids=["focus", "dialog"])
def test_an_editor_that_just_started_may_lose_the_focus_for_a_moment(tmp_path: Path, gone: dict[str, Any]) -> None:
    """TextEdit does, right after it first shows the document. The first action waits until it has settled."""

    def start(editor: FakeEditor) -> None:
        at = editor.looks + 3

        def flicker(editor: FakeEditor) -> None:
            _set(front=True, modal=None)(editor)
            if editor.looks + 1 == at:
                _set(**gone)(editor)

        editor.before["observe"] = flicker

    steady = replace(FAST, steady_s=0.05, open_s=2.0)
    assert Run(tmp_path / "steady", FakeEditor(after={"launch": start}), limits=steady).result.status == "passed"
    assert Run(tmp_path / "at once", FakeEditor(after={"launch": start})).result.status == "failed"


def test_an_adapter_that_finds_another_window_in_front_ends_the_run_and_is_not_asked_again(tmp_path: Path) -> None:
    def gone(editor: FakeEditor) -> None:
        editor.before.clear()  # a second try would work
        raise NotInFront("another window has the focus")

    run = Run(tmp_path, FakeEditor(before={"save": gone}))
    assert run.result.status == "failed" and run.step(3).status == "blocked"
    assert "nothing was sent for 'save': another window has the focus" in (run.step(3).actual or "") and "save" not in run.editor.calls


def _run_with(tmp_path: Path, text: str, answer: Any, *, test_data: dict[str, Any], env: dict[str, str] | None = None) -> Any:
    case = compile_feature(text, test_data=test_data)
    case = case.model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor"}})})
    settings = Settings.load(tmp_path / "p", env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
    deps = RunDeps(decider=StubDecider(), interpreter=Interpreter(ScriptedReader(answer)), env=env or {}, desktop=grant_for(FakeEditor(), tmp_path / "lock"))  # type: ignore[arg-type]
    return asyncio.run(run_case(case, RunContext.create(settings), deps))


@pytest.mark.parametrize(("value", "env"), [("", {}), (SecretRef(secret="DESK_REF"), {"DESK_REF": ""})], ids=["test data", "a secret that is not set up"])
@pytest.mark.parametrize("where", ["editor", "file"])
def test_a_check_for_a_value_that_is_empty_never_passes(tmp_path: Path, value: Any, env: dict[str, str], where: str) -> None:
    number, old = (5, "the editor shows the complete approved ticket") if where == "editor" else (6, "the saved file matches the complete approved ticket")
    text = TICKET.replace(old, f'the {where} has "{{{{ref}}}}"')
    result = _run_with(tmp_path, text, TICKET_READING.but(number, StepAnswer(checks=[check(where, "contains", "{{ref}}")])), test_data={"ref": value}, env=env)
    assert result.status == "error" and "'{{ref}}' has no value" in (result.steps[number - 1].actual or ""), result.summary_text()


def test_rules_for_a_steps_texts_hold_for_their_values_too(tmp_path: Path) -> None:
    same = TICKET.replace('"Status: Resolved"', '"{{now}}"')
    result = _run_with(tmp_path / "same", same, TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: Open", "{{now}}")])), test_data={"now": "Status: Open"})
    assert result.status == "error" and "nothing would change" in (result.steps[1].actual or "")

    lines = TICKET.replace('I replace "Status: Open" with "Status: Resolved"', 'I add the line "{{note}}"')
    assert lines != TICKET
    result = _run_with(tmp_path / "lines", lines, TICKET_READING.but(2, StepAnswer(operations=[op("append", None, "{{note}}")])), test_data={"note": "one\ntwo"})
    assert result.status == "error" and "append one line at a time" in (result.steps[1].actual or "")


def test_the_spec_names_the_test_data_a_desktop_step_uses(tmp_path: Path) -> None:
    text = TICKET.replace('"Status: Resolved"', '"Status: {{state}}"').replace("the saved file matches the complete approved ticket", 'the saved file has "{{pin}}"')
    answer = TICKET_READING.but(2, StepAnswer(operations=[op("replace", "Status: Open", "Status: {{state}}")])).but(6, StepAnswer(checks=[check("file", "contains", "{{pin}}")]))
    result = _run_with(tmp_path, text, answer, test_data={"state": "Resolved", "pin": SecretRef(secret="DESK_PIN"), "unused": "x"}, env={"DESK_PIN": "Owner"})
    assert result.status == "passed", result.summary_text()
    assert {name: (entry.kind, entry.env) for name, entry in result.automation.data.items()} == {"state": ("value", None), "pin": ("secret", "DESK_PIN")}


def test_a_save_that_was_not_needed_is_not_recorded_as_sent(tmp_path: Path) -> None:
    class SavedAlready(FakeEditor):
        def save(self, seen: Any, allowed: Any) -> bool:
            super().save(seen, allowed)  # as TextEdit does by itself
            return False

    run = Run(tmp_path, SavedAlready())
    (save,) = [entry for entry in run.record["dispatches"] if entry["operation"] == "save"]
    assert run.result.status == "passed" and save["outcome"] == "not_needed" and "saved already" in (run.step(3).actual or "")


def test_a_document_left_open_keeps_its_secret_and_is_never_served(tmp_path: Path) -> None:
    from testzeus_hercules.daemon.evidence import resolve_evidence

    run = Run(tmp_path, FakeEditor(after={"save": _set(front=False)}))
    document = next((run.dir / "desktop").glob("*.txt"))
    assert run.record["left_open"] == str(document)
    assert resolve_evidence(run.dir.parent, run.dir.name, f"desktop/{document.name}") is None
    for spelling in ("Desktop", "DESKTOP", "desktop."):  # the same folder on Windows and macOS
        assert resolve_evidence(run.dir.parent, run.dir.name, f"{spelling}/{document.name}") is None
    assert resolve_evidence(run.dir.parent, run.dir.name, "desktop.json") == run.dir / "desktop.json"


def test_the_automation_record_is_typed_versioned_and_exports_only_as_the_spec(tmp_path: Path) -> None:
    run = Run(tmp_path, FakeEditor())
    spec = run.result.automation

    assert spec is not None and spec.version == 2 and spec.desktop == {"profile": "native-editor", "fixture": "ticket"} and spec.browser is False
    assert [item.kind for step in spec.steps if step.desktop for item in step.desktop.operations] == ["open", "replace", "save", "close", "reopen"]
    for fmt in ("playwright-ts", "playwright-py", "appium-py"):
        with pytest.raises(ExportError, match="desktop"):
            export_run(run.result, fmt)  # type: ignore[arg-type]
    assert json.loads(export_run(run.result, "spec").code)["version"] == 2


# ---------------------------------------------------------------------- who may start one


def _command(tmp_path: Path, *, env: dict[str, str] | None = None, deps: RunCommandDeps | None = None) -> tuple[int, str]:
    project = tmp_path / "project"
    (project / ".hercules" / "envs").mkdir(parents=True, exist_ok=True)
    (project / ".hercules" / "envs" / "desktop-editor.json").write_text('{"name": "desktop-editor", "desktop": {"profile": "native-editor"}}')
    case = project / "ticket.feature"
    case.write_text(TICKET, encoding="utf-8")
    out = io.StringIO()
    environ = {"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_TELEMETRY": "0", "HERCULES_DESKTOP": "1", **(env or {})}
    code = run_command(RunOptions(case_path=case, project_dir=project, decider="stub"), env=environ, deps=deps, out=out, err=out)
    return code, out.getvalue()


def test_hercules_run_refuses_while_the_preview_is_off(tmp_path: Path) -> None:
    code, text = _command(tmp_path, env={"HERCULES_DESKTOP": "0"})
    assert code == 2 and "HERCULES_DESKTOP=1" in text and not (tmp_path / "project" / ".hercules" / "runs").exists()


def test_hercules_run_refuses_without_a_tester_at_the_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    code, text = _command(tmp_path)
    assert code == 2 and "with the tester present" in text


def test_a_worker_refuses_even_with_a_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Terminal("\n"))
    code, text = _command(tmp_path, deps=RunCommandDeps(events=ListEventSink()))
    assert code == 2 and "with the tester present" in text


def test_a_run_without_a_grant_refuses_a_desktop_case(tmp_path: Path) -> None:
    settings = Settings.load(tmp_path, env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
    case = compile_feature(TICKET).model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor"}})})
    result = asyncio.run(run_case(case, RunContext.create(settings), RunDeps(decider=StubDecider(), interpreter=Interpreter(ScriptedReader(TICKET_READING)))))  # type: ignore[arg-type]
    assert result.status == "error" and "with the tester present" in result.hints[0]


WINDOWS = """
import asyncio, multiprocessing, os, platform, shutil, signal, sqlite3, subprocess, sys, tempfile, uuid  # before they are changed
class Missing:
    def find_spec(self, name, path=None, target=None):
        if name in ("fcntl", "pwd", "grp", "termios", "resource", "pty"):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
sys.meta_path.insert(0, Missing())
for name in ("SIGKILL", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2"):
    hasattr(signal, name) and delattr(signal, name)
for name in ("killpg", "getpgid", "setsid", "getuid", "geteuid", "O_NOFOLLOW", "fork"):
    hasattr(os, name) and delattr(os, name)
"""


def test_the_interactive_entry_point_needs_nothing_windows_lacks(tmp_path: Path) -> None:
    """``hercules run`` up to a finished desktop run, without the modules, signals and calls Windows does not have."""
    script = WINDOWS + f"""
sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r})
import types
played = types.ModuleType("msvcrt")
played.LK_NBLCK, played.locking = 2, lambda *_: None
sys.modules["msvcrt"] = played
import testzeus_hercules.cli.main, testzeus_hercules.cli.run, testzeus_hercules.cli.doctor, testzeus_hercules.desktop.start
from pathlib import Path
from tests.v2.test_desktop_run import FakeEditor, Run
run = Run(Path({str(tmp_path)!r}), FakeEditor(hides_final_newline=False), platform="windows")
print(run.result.status, run.record["platform"])
"""
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert done.stdout.split() == ["passed", "windows"], done.stderr[-3000:]


def test_hercules_plan_refuses_a_desktop_case(tmp_path: Path) -> None:
    from testzeus_hercules.cli.plan_cmd import PlanCommandOptions, plan_command

    _command(tmp_path, env={"HERCULES_DESKTOP": "0"})
    out, project = io.StringIO(), tmp_path / "project"
    env = {"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_TELEMETRY": "0"}
    code = plan_command(PlanCommandOptions(case_path=project / "ticket.feature", project_dir=project), env=env, out=out, err=out)
    assert code == 2 and "no browser plan" in out.getvalue()
