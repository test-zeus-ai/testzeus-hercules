"""A fake desktop: a text editor in memory behind the provider interface, with switches for every fault a test injects."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from testzeus_hercules.desktop.contracts import Check, Control, Observation, Probe, StaleObservation, UncertainDispatch
from testzeus_hercules.desktop.gate import DispatchGate
from testzeus_hercules.desktop.grant import DesktopGrant, StartScreen
from testzeus_hercules.desktop.lock import DesktopLock
from testzeus_hercules.desktop.profiles import EditorProfile, Platform, resolve_profile
from testzeus_hercules.desktop.reading import ActionAnswer, CheckAnswer, CheckSpec, Operation
from testzeus_hercules.desktop.session import DesktopLimits

FAST = DesktopLimits(action_s=0.4, open_s=0.4, settle_s=0.01, stable_s=0.02, steady_s=0, in_flight_s=1.0)
Hook = Callable[["FakeEditor"], None]


@dataclass
class FakeEditor:
    """One document at a time. ``before[call]`` runs just before that call does its work, ``after[call]`` just after."""

    hides_final_newline: bool = True
    path: Path | None = None
    text: str | None = None
    front: bool = True
    alive: bool = False
    document: str | None = None
    modal: str | None = None
    locked: bool = False
    ambiguous: str | None = None
    unreadable: bool = False
    problems: tuple[Check, ...] = ()
    ignore: set[str] = field(default_factory=set)  # calls that are accepted and do nothing
    stale: dict[str, int] = field(default_factory=dict)  # calls that report a stale look this many times
    uncertain: set[str] = field(default_factory=set)  # calls that work, but whose answer is lost
    before: dict[str, Hook] = field(default_factory=dict)
    after: dict[str, Hook] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    looks: int = 0
    saved: str = ""  # what was saved last

    def _call(self, name: str, work: Callable[[], None]) -> None:
        if name in self.before:
            self.before[name](self)
        if self.stale.get(name, 0) > 0:
            self.stale[name] -= 1
            raise StaleObservation(name)
        self.calls.append(name)
        if name not in self.ignore:
            work()
        if name in self.after:
            self.after[name](self)
        if name in self.uncertain:
            raise UncertainDispatch(name)

    def probe(self) -> Probe:
        return Probe("Fake OS 1", "1.0", "fake", (Check("editor", True, "Fake Editor 1.0"), *self.problems))

    def launch(self, path: Path, private_dir: Path) -> None:
        def work() -> None:
            text = path.read_text(encoding="utf-8")
            self.path, self.alive, self.document = path, True, str(path)
            self.text = text.removesuffix("\n") if self.hides_final_newline else text

        self._call("launch", work)

    def observe(self) -> Observation:
        if "observe" in self.before:
            self.before["observe"](self)
        self.looks += 1
        return Observation(
            snapshot=self.looks,
            alive=self.alive,
            pid=42,
            window="w1",
            document=self.document,
            foreground=self.front,
            modal=self.modal,
            locked=self.locked,
            ambiguous=self.ambiguous,
            text=None if self.unreadable else self.text,
            controls=(Control("window", "Fake Editor", ("save", "close")), Control("text box", "")),
        )

    def replace(self, seen: Observation, start: int, end: int, text: str, allowed: Callable[[], bool]) -> None:
        def work() -> None:
            assert self.text is not None
            self.text = self.text[:start] + text + self.text[end:]

        self._call("replace", work)

    def save(self, seen: Observation, allowed: Callable[[], bool]) -> bool:
        def work() -> None:
            assert self.path is not None and self.text is not None
            self.saved = self.text + ("\n" if self.hides_final_newline else "")
            self.path.write_text(self.saved, encoding="utf-8")

        self._call("save", work)
        return True

    def close_document(self, seen: Observation, allowed: Callable[[], bool]) -> None:
        def work() -> None:
            self.alive, self.document, self.text = False, None, None

        self._call("close", work)

    def closed(self) -> bool:
        return not self.alive

    def detach(self) -> None:
        self.calls.append("detach")


class FakeStop:
    def __init__(self) -> None:
        self.press: Callable[[str], None] | None = None
        self.hidden = False

    def show(self, on_stop: Callable[[str], None]) -> str:
        self.press = on_stop
        return "a fake button"

    def hide(self) -> None:
        self.hidden = True


def grant_for(editor: Any, lock: Path, *, agrees: bool = True, limits: DesktopLimits = FAST, profile: EditorProfile | None = None, platform: Platform = "linux") -> DesktopGrant:
    screens: list[StartScreen] = []

    def confirm(screen: StartScreen) -> bool:
        screens.append(screen)
        return agrees

    grant = DesktopGrant(
        provider=editor,
        profile=profile or resolve_profile("native-editor", platform),
        lock=DesktopLock(lock),
        stop=FakeStop(),
        confirm=confirm,
        gate=DispatchGate(),
        model="a scripted model",
        limits=limits,
    )
    grant.screens = screens  # type: ignore[attr-defined]
    return grant


def op(kind: str, old: str | None = None, text: str | None = None) -> Operation:
    return Operation(kind=kind, old=old, text=text)  # type: ignore[arg-type]


def check(where: str, match: str, text: str | None = None, count: int | None = None) -> CheckSpec:
    return CheckSpec(where=where, match=match, text=text, count=count)  # type: ignore[arg-type]


@dataclass(frozen=True)
class StepAnswer:
    """What the model answers about one step: what it does, and what it expects."""

    operations: list[Operation] = field(default_factory=list)
    checks: list[CheckSpec] = field(default_factory=list)
    unsupported: str | None = None


@dataclass(frozen=True)
class CaseAnswers:
    """The model's answer for each step of a case."""

    steps: tuple[StepAnswer, ...]

    def but(self, number: int, answer: StepAnswer) -> CaseAnswers:
        return CaseAnswers(tuple(answer if at == number else item for at, item in enumerate(self.steps, start=1)))

    def and_then(self, answer: StepAnswer) -> CaseAnswers:
        return CaseAnswers((*self.steps, answer))


def reading(*steps: tuple[list[Operation], list[CheckSpec]]) -> CaseAnswers:
    return CaseAnswers(tuple(StepAnswer(operations=operations, checks=checks) for operations, checks in steps))


TICKET_BEFORE = "Ticket: TZ-1042\nStatus: Open\nOwner: Support\n"
TICKET = """@env:desktop-editor
Feature: Support handover
  Scenario: A closed ticket stays closed
    Given I open the prepared ticket in the native text editor
    When I replace "Status: Open" with "Status: Resolved"
    And I save the document
    And I close the document and reopen the same file
    Then the editor shows the complete approved ticket
    And the saved file matches the complete approved ticket
"""
TICKET_READING = reading(
    ([op("open")], []),
    ([op("replace", "Status: Open", "Status: Resolved")], []),
    ([op("save")], []),
    ([op("close"), op("reopen")], []),
    ([], [check("editor", "approved")]),
    ([], [check("file", "approved")]),
)
LINE = "Handover: Zoë → Support ✓"
HANDOVER = f"""@env:desktop-handover
Feature: Support handover
  Scenario: A handover line is added once
    Given I open the prepared ticket in the native text editor
    When I add the line "{LINE}" at the end
    And I save the document twice
    And I close the document and reopen the same file
    Then the editor shows "{LINE}" exactly once
    And the saved file contains "{LINE}" exactly once
    And the saved file matches the complete approved ticket
"""
HANDOVER_READING = reading(
    ([op("open")], []),
    ([op("append", text=LINE)], []),
    ([op("save"), op("save")], []),
    ([op("close"), op("reopen")], []),
    ([], [check("editor", "contains", LINE, 1)]),
    ([], [check("file", "contains", LINE, 1)]),
    ([], [check("file", "approved")]),
)


class ScriptedReader:
    """The run's model: answers each step from the answers it was given (the next ones when it is asked again), and keeps
    every request it was sent."""

    model_id = "scripted"
    accepts_images = True

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []
        self.asked: dict[int, int] = {}

    async def complete(self, *, system: str, user: str, schema: Any, images: Any = ()) -> Any:
        self.requests.append({"system": system, "user": user, "schema": schema.__name__, "images": len(images)})
        number = int(re.findall(r"^Read step (\d+):$", user, re.MULTILINE)[-1])
        answer = self.answers[min(self.asked.get(number, 0), len(self.answers) - 1)]
        self.asked[number] = self.asked.get(number, 0) + 1
        if isinstance(answer, BaseException):
            raise answer
        if not isinstance(answer, CaseAnswers):
            return await answer()
        step = answer.steps[number - 1]
        return CheckAnswer(checks=step.checks) if schema is CheckAnswer else ActionAnswer(operations=step.operations, unsupported=step.unsupported)
