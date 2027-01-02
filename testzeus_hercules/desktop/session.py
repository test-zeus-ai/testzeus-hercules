"""One desktop run: look, guard, act once, verify.

Each step's typed operations (see :mod:`~testzeus_hercules.desktop.reading`) run in order. For each one:

1. **look**: a fresh observation of the run's document;
2. **guard**: the same process, window and document, in front, with no dialog and the session unlocked. Anything
   else is a takeover: the gate shuts, and the run must be started again, even when the window comes back. A check
   only reads, so it needs the document but not the focus;
3. **act**: one dispatch, on the same thread as the look, straight after it. A stale look is taken again at most
   twice within ten seconds. An action that was sent is never sent again;
4. **verify**: look again until the action's own outcome shows: the edited text, the saved file, the closed or
   reopened document. An outcome that cannot be seen is ``unverified``, never a pass.

Then the step's checks compare the editor's text and the file, read separately, with what the case expects.

Nothing of the document goes to a model, except for an outcome only a model can judge (``meaning``). No screenshot
is ever taken. Evidence per step: ``observation.txt`` (the controls, never the whole tree), ``assertions.json``
(expected and actual) and ``decisions.jsonl``; for the run, ``desktop.json`` (the machine, the editor, the hashes of
the case's data, every dispatch and what was left open).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Sequence, TypeVar

from testzeus_hercules.cases.automation import DesktopAction, DesktopCheck
from testzeus_hercules.cases.models import Step, StepStatus
from testzeus_hercules.decide.engine import DecisionEngine
from testzeus_hercules.desktop.contracts import AccessLost, DesktopError, DesktopProvider, DesktopSetupError, NotInFront, Observation, Probe, StaleObservation, UncertainDispatch, UnsupportedControl
from testzeus_hercules.desktop.fixtures import Fixture
from testzeus_hercules.desktop.gate import DispatchGate, GateShut
from testzeus_hercules.desktop.profiles import EditorProfile, profile_hash
from testzeus_hercules.desktop.reading import READING_PURPOSE, CheckSpec, DesktopReading, Operation, read_case
from testzeus_hercules.desktop.runfile import FileState, FileTampered, FileUnreadable, NotPlainText, RunFile
from testzeus_hercules.engine.automation import value_template
from testzeus_hercules.engine.data import CaseData, MissingSecretError
from testzeus_hercules.engine.evidence import EvidenceStore
from testzeus_hercules.engine.masking import masked_json
from testzeus_hercules.engine.judge import SEMANTIC_PURPOSE, judge
from testzeus_hercules.engine.ports import IntentLLM
from testzeus_hercules.engine.verify import LedgerEntry
from testzeus_hercules.kernel.run_context import EventSink, NullEventSink

logger = logging.getLogger(__name__)

T = TypeVar("T")
RECORD_FILE = "desktop.json"
_EXCERPT = 160
SAME_TEXT = "the texts are the same"


@dataclass(frozen=True)
class DesktopLimits:
    """How long the session waits. None of these count the model's time."""

    action_s: float = 10.0
    open_s: float = 30.0
    settle_s: float = 0.15
    stable_s: float = 0.4
    steady_s: float = 0.6  # an editor that just started may lose the focus to itself for a moment
    stale_retries: int = 2
    in_flight_s: float = 5.0


@dataclass(frozen=True)
class DesktopOutcome:
    status: StepStatus
    actual: str | None
    ledger: tuple[LedgerEntry, ...] = ()
    evidence: tuple[str, ...] = ()
    error_class: str | None = None
    actions: int = 0
    decisions: int = 0
    operations: tuple[DesktopAction, ...] = ()
    checks: tuple[DesktopCheck, ...] = ()


class _StepEnd(Exception):
    def __init__(self, status: StepStatus, message: str, error_class: str) -> None:
        super().__init__(message)
        self.status, self.message, self.error_class = status, message, error_class


@dataclass
class _Work:
    index: int
    done: list[str] = field(default_factory=list)
    operations: list[DesktopAction] = field(default_factory=list)
    checks: list[DesktopCheck] = field(default_factory=list)
    ledger: list[LedgerEntry] = field(default_factory=list)
    assertions: list[dict[str, Any]] = field(default_factory=list)
    decisions: int = 0
    actions: int = 0


def takeover(seen: Observation, document: str) -> str | None:
    """Why the run no longer owns what is in front of it, or None when it does."""
    if not seen.alive:
        return "the editor ended"
    if seen.locked:
        return "the desktop was locked"
    if seen.modal is not None:
        return f"an unexpected dialog opened ({seen.modal[:80] or 'untitled'})"
    if seen.ambiguous is not None:
        return f"the run's document could not be told apart ({seen.ambiguous})"
    if seen.document != document:
        return "another document is in front in the run's window" if seen.document else "the run's document is no longer open"
    if not seen.foreground:
        return "another window has the focus"
    return None


class DesktopSession:
    def __init__(
        self,
        *,
        provider: DesktopProvider,
        profile: EditorProfile,
        fixture: Fixture,
        fixture_name: str,
        gate: DispatchGate,
        data: CaseData,
        evidence: EvidenceStore,
        decider: DecisionEngine,
        llm: IntentLLM | None,
        events: EventSink | None = None,
        limits: DesktopLimits = DesktopLimits(),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.provider, self.profile, self.gate = provider, profile, gate
        self.fixture, self.fixture_name = fixture, fixture_name
        self.data, self.evidence, self.decider, self.llm = data, evidence, decider, llm
        self.events = events or NullEventSink()
        self.limits = limits
        self.probed: Probe | None = None
        self.reading: DesktopReading | None = None
        self.file: RunFile | None = None
        self.left_open: str | None = None
        self.case_sha256: str | None = None
        self._sleep = sleep
        self._started = time.monotonic()
        self._open = False
        self._finished = False
        # What the run knows the file to hold: the text last confirmed in it, and an edit the editor may save by itself.
        self._known: tuple[str, ...] = ()
        # What the editor should show: the text the run opened, with its own edits.
        self._expected = ""
        # One thread for the whole run: Windows' and macOS' interfaces belong to the thread that made them, and a look
        # and the action it allows are never split by another call.
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop")

    # ------------------------------------------------------------------ before any input

    async def probe(self) -> Probe:
        """Look at the machine; :class:`DesktopSetupError` names what is missing and how to put it right."""
        probed = await self._call(self.provider.probe)
        self.probed = probed
        if probed.problems:
            raise DesktopSetupError("; ".join(f"{check.detail}{f' ({check.fix})' if check.fix else ''}" for check in probed.problems))
        return probed

    async def read(self, steps: Sequence[Step]) -> None:
        """Read the case with the model (:class:`~testzeus_hercules.desktop.reading.ReadingError` when it cannot run)."""
        canonical = json.dumps([step.model_dump(mode="json", exclude_none=True) for step in steps], sort_keys=True, ensure_ascii=False)
        self.case_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.reading = await read_case(steps, self.llm, self.data.redact)
        for item in self.reading.steps:
            record = {"purpose": READING_PURPOSE, "engine": "llm", "reading": item.record()}
            self.evidence.append_decision(item.step, record)

    def seed(self) -> RunFile:
        """Write the document the run starts from, in the run's own folder. From here on only the editor writes to it."""
        self.file = RunFile.create(self.evidence.run_dir, self.fixture_name, self.fixture.before)
        self._known, self._expected = (self.fixture.before,), self._shown(self.fixture.before)
        return self.file

    # ------------------------------------------------------------------ a step

    async def run(self, index: int, step: Step) -> DesktopOutcome:
        assert self.reading is not None
        work, reading = _Work(index), self.reading.step(index)
        end: _StepEnd | None = None
        try:
            for operation in reading.operations:
                await self._operate(work, operation)
            for check in reading.checks:
                await self._check(work, check, step)
        except _StepEnd as ended:
            end = ended
        except asyncio.CancelledError:  # stopped, or out of time: whatever is queued must not run later
            self.gate.shut("the step was interrupted")
            raise
        problem = await self._save(work)
        outcome = self._outcome(work, end)
        if problem is None:
            return outcome
        taken = self._taken_over(f"after the step, {problem}")
        return self._outcome(work, taken) if outcome.status == "passed" else outcome  # a step that failed keeps its own reason

    def _outcome(self, work: _Work, end: _StepEnd | None) -> DesktopOutcome:
        failed = next((entry for entry in work.ledger if entry.verdict == "failed"), None)
        unsure = next((entry for entry in work.ledger if entry.verdict == "unverified"), None)
        status: StepStatus = "passed"
        actual, error_class = "; ".join(work.done) or None, None
        if end is not None:
            status, actual, error_class = end.status, end.message, end.error_class
        elif failed is not None:
            status, actual, error_class = "failed", f"expected {failed.expected}; {failed.actual}", "AssertionFailed"
        elif unsure is not None:
            status, actual = "unverified", f"not confirmed: {unsure.expected} ({unsure.actual})"
        return DesktopOutcome(
            status=status,
            actual=self.data.redact(actual) if actual else None,
            ledger=tuple(work.ledger),
            evidence=self._evidence_uris(work.index),
            error_class=error_class,
            actions=work.actions,
            decisions=work.decisions,
            operations=tuple(work.operations),
            checks=tuple(work.checks),
        )

    # ------------------------------------------------------------------ operations

    async def _operate(self, work: _Work, operation: Operation) -> None:
        kind = operation.kind
        began = time.monotonic()
        try:
            if kind in ("open", "reopen"):
                done = await self._open_document(work, kind)
            elif kind in ("replace", "append"):
                done = await self._edit(work, operation)
            elif kind == "save":
                done = await self._save_document(work)
            else:
                done = await self._close_document(work)
        except _StepEnd as ended:
            work.operations.append(self._action_record(operation, ended.status))
            raise
        work.done.append(done)
        work.operations.append(self._action_record(operation, "passed"))
        self.events.emit("action", step=work.index, action=kind, ok=True)
        self.evidence.append_decision(work.index, {"purpose": "desktop_operation", "engine": "plan", "operation": kind, "result": done, "wall_ms": int((time.monotonic() - began) * 1000)})

    def _action_record(self, operation: Operation, status: StepStatus) -> DesktopAction:
        old = value_template(operation.old, None, self.data)[0] if operation.old else None
        text = value_template(operation.text, None, self.data)[0] if operation.text else None
        return DesktopAction(kind=operation.kind, old=old, text=text, status=status)

    async def _open_document(self, work: _Work, kind: str) -> str:
        if kind == "reopen":
            self._check_unchanged(self._file_or_none())
        path, private = self._run_file.path, self._run_file.folder / "editor"
        private.mkdir(mode=0o700, exist_ok=True)

        def launch() -> None:
            self._open = True  # from here on it may be open, also when the run is stopped before the editor answers
            try:
                self.provider.launch(path, private)
            except DesktopSetupError:
                self._open = False
                raise

        await self._send(work, kind, lambda _: launch, guarded=False)

        def ready(seen: Observation) -> bool:
            # An editor may show an empty page while it loads. The document has loaded once the editor shows what is on
            # disk: a check that a text is absent would pass on an empty page.
            if takeover(seen, self._document) is not None or seen.text is None:
                return False
            if kind == "open":
                return seen.text == self._shown(self.fixture.before)
            state = self._file_or_none()
            return state is not None and self._same(seen.text, state.text)

        since: float | None = None

        def steady(seen: Observation) -> bool:
            """The document has loaded and stayed in front for a moment. Until then nothing is a takeover yet."""
            nonlocal since
            if not ready(seen):
                since = None
                return not seen.alive
            since = time.monotonic() if since is None else since
            return time.monotonic() - since >= self.limits.steady_s

        seen = await self._wait(steady, self.limits.open_s)
        if not seen.alive:
            raise _StepEnd("error", f"{self.profile.app_name} ended before it showed the document", "EditorEnded")
        if ready(seen):
            if kind == "reopen":  # what the editor loaded, not only what was there before it did
                self._check_unchanged(self._file_or_none())
            return f"{'opened' if kind == 'open' else 'reopened'} the document in {self.profile.app_name}"
        problem = takeover(seen, self._document)
        if problem is not None:
            raise self._taken_over(f"{self.profile.app_name} did not come to the front with the run's document: {problem}")
        if seen.text is None:
            raise _StepEnd("unverified", "the document opened, but its text could not be read", "MissingObservation")
        if kind == "reopen":
            state = self._file_or_none()
            problem = self._difference(self._shown(state.text), seen.text) if state is not None else "the file could not be read"
            raise _StepEnd("failed", f"the reopened editor does not show what is on disk: {problem}", "NotLoaded")
        raise _StepEnd("error", "the editor does not show the prepared document's text (was something typed into it?)", "WrongInitialText")

    async def _edit(self, work: _Work, operation: Operation) -> str:
        new = self._resolve(operation.text or "")
        # The reading refuses these too, but it sees only the template: a value may hold anything.
        if operation.kind == "append" and "\n" in new:
            raise _StepEnd("error", f"{operation.text!r} has more than one line; append one line at a time", "ManyLines")
        if operation.kind == "replace" and new == self._resolve(operation.old or ""):
            raise _StepEnd("error", f"{operation.old!r} and {operation.text!r} are the same text, so nothing would change", "NothingToChange")
        before = planned = ""

        def plan(seen: Observation) -> Callable[[], None]:
            nonlocal before, planned
            if seen.text is None:
                raise _StepEnd("unverified", "the document's text could not be read, so nothing was changed", "MissingObservation")
            self._check_intact(seen.text)
            start, end, text = self._span(seen.text, operation, new)
            before, planned = seen.text, seen.text[:start] + text + seen.text[end:]
            return lambda: self.provider.replace(seen, start, end, text, self._allowed)

        await self._send(work, operation.kind, plan)
        seen = await self._wait(lambda look: look.text == planned or takeover(look, self._document) is not None, self.limits.action_s)
        problem = takeover(seen, self._document)
        if seen.text == planned:
            self._expected = planned
            self._known = (*self._known, f"{planned}\n" if self.profile.hides_final_newline else planned)
            self._note(work, "edit", "the document changed only where the step says", "it did", "passed", "the editor's text, read again")
        if problem is not None:  # also when the edit arrived: a takeover ends the run, even if the window comes back
            raise self._taken_over(f"after the edit, {problem}")
        if seen.text == planned:
            return f"{'replaced' if operation.kind == 'replace' else 'added'} the text"
        if seen.text is None:
            raise _StepEnd("unverified", "the text was sent, but the document could not be read again", "MissingObservation")
        if seen.text == before:
            raise _StepEnd("failed", "the editor did not take the edit (it was sent once)", "NoEffect")
        raise _StepEnd("failed", f"the document changed in another way: {self._difference(planned, seen.text)}", "WrongEdit")

    def _span(self, text: str, operation: Operation, new: str) -> tuple[int, int, str]:
        if operation.kind == "append":
            at = len(text)
            if self.profile.hides_final_newline:  # the text always ends one newline early, also after a blank line
                return at, at, f"\n{new}"
            return at, at, f"{new}\n" if text.endswith("\n") else f"\n{new}\n"
        old = self._resolve(operation.old or "")
        found = occurrences(old, text)
        if found != 1:
            raise _StepEnd("failed", f"{self.data.redact(old)!r} is in the document {found} times; it must be there exactly once", "AmbiguousText" if found else "TextNotFound")
        start = text.index(old)
        return start, start + len(old), new

    async def _save_document(self, work: _Work) -> str:
        shown = ""

        def plan(seen: Observation) -> Callable[[], bool]:
            nonlocal shown
            if seen.text is None:
                raise _StepEnd("unverified", "the document's text could not be read before saving", "MissingObservation")
            self._check_intact(seen.text)
            shown = seen.text
            return lambda: self.provider.save(seen, self._allowed)

        pressed = await self._send(work, "save", plan)
        deadline = time.monotonic() + self.limits.action_s
        last: FileState | None = None
        since = time.monotonic()
        while True:
            state = self._file_or_none()
            if state != last:
                last, since = state, time.monotonic()
            if state is not None and self._same(shown, state.text) and time.monotonic() - since >= self.limits.stable_s:
                break
            if time.monotonic() >= deadline:
                problem = takeover(await self._look(), self._document)
                if problem is not None:
                    raise self._taken_over(f"the save was not confirmed: {problem}")
                raise _StepEnd("failed", "the saved file does not hold what the editor shows", "SaveNotConfirmed")
            await self._sleep(self.limits.settle_s)
        self._known = (state.text,)
        self._note(work, "save", "the file holds what the editor showed", "it does, and it stopped changing", "passed", "the file, read separately")
        return "saved the document" if pressed else "the document was saved already"

    async def _close_document(self, work: _Work) -> str:
        def plan(seen: Observation) -> Callable[[], None]:
            state = self._file_or_none()
            if seen.text is None or state is None or not self._same(seen.text, state.text):
                raise _StepEnd("failed", "the document has changes that are not saved, so it was left open", "UnsavedChanges")
            self._check_intact(seen.text)
            self._check_unchanged(state)
            self._known = (state.text,)
            return lambda: self.provider.close_document(seen, self._allowed)

        await self._send(work, "close", plan)
        deadline = time.monotonic() + self.limits.action_s
        while not await self._call(self.provider.closed):
            if time.monotonic() >= deadline:
                problem = takeover(await self._look(), self._document)
                if problem is not None:
                    raise self._taken_over(f"the document did not close: {problem}")
                raise _StepEnd("failed", "the document did not close", "NoEffect")
            await self._sleep(self.limits.settle_s)
        self._open = False
        return "closed the document"

    # ------------------------------------------------------------------ dispatching

    async def _send(self, work: _Work, operation: str, plan: Callable[[Observation], Callable[[], bool | None]], *, guarded: bool = True) -> bool:
        """Look, guard and act in one go on the desktop thread; take a stale look again, never an action.

        ``plan`` turns the look into the action to send; whatever it refuses, it refuses before the gate. False: there was
        nothing to send."""
        deadline = time.monotonic() + self.limits.action_s

        def once() -> bool:
            if self.gate.is_shut:
                raise GateShut(self.gate.reason)
            seen = self.provider.observe() if guarded else Observation(snapshot=0, alive=False)
            problem = takeover(seen, self._document) if guarded else None
            if problem is not None:
                raise self._taken_over(f"nothing was sent for {operation!r}: {problem}")
            return self.gate.dispatch(work.index, operation, plan(seen)).outcome != "not_needed"

        for attempt in range(self.limits.stale_retries + 1):
            try:
                sent = await self._call(once)
                work.actions += sent
                return sent
            except NotInFront as exc:
                raise self._taken_over(f"nothing was sent for {operation!r}: {exc}") from None
            except StaleObservation as exc:
                if attempt == self.limits.stale_retries or time.monotonic() >= deadline:
                    raise _StepEnd("failed", f"the document kept changing, so nothing was sent ({exc})", "StaleObservation") from None
                await self._sleep(self.limits.settle_s)
            except UncertainDispatch as exc:
                # Sent, outcome unknown: the operation's own check looks at what happened. It is not sent again.
                work.actions += 1
                logger.info("desktop %s: %s", operation, exc)
                return True
            except GateShut as exc:
                self.gate.acknowledge()
                raise _StepEnd("blocked", f"stopped before {operation!r}: {exc}", "Stopped") from None
            except AccessLost as exc:
                raise self._taken_over(f"nothing was sent for {operation!r}: {exc}") from None
            except UnsupportedControl as exc:
                raise _StepEnd("error", str(exc), "UnsupportedControl") from None
            except DesktopError as exc:
                raise _StepEnd("error", str(exc), type(exc).__name__) from None
        raise AssertionError("unreachable")

    def _allowed(self) -> bool:
        """Whether an action that is being prepared may still be sent."""
        return not self.gate.is_shut

    def _taken_over(self, message: str) -> _StepEnd:
        self.gate.shut(message)
        self.gate.acknowledge()
        return _StepEnd("blocked", f"{message}. The run stopped; start it again", "Takeover")

    async def _call(self, work: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._thread, work)

    async def _look(self) -> Observation:
        for attempt in range(self.limits.stale_retries + 1):
            try:
                return await self._call(self.provider.observe)
            except StaleObservation as exc:
                if attempt == self.limits.stale_retries:
                    raise _StepEnd("unverified", f"the document could not be read: {exc}", "MissingObservation") from None
                await self._sleep(self.limits.settle_s)
            except AccessLost as exc:
                raise self._taken_over(str(exc)) from None
            except DesktopError as exc:
                raise _StepEnd("unverified", f"the document could not be read: {exc}", "MissingObservation") from None
        raise AssertionError("unreachable")

    async def _wait(self, done: Callable[[Observation], bool], limit_s: float) -> Observation:
        """Look until ``done`` holds or the time is up; the last look. Only looks: nothing is sent."""
        deadline = time.monotonic() + limit_s
        while True:
            seen = await self._look()
            if done(seen) or time.monotonic() >= deadline:
                return seen
            if self.gate.is_shut:
                self.gate.acknowledge()
                raise _StepEnd("blocked", f"stopped: {self.gate.reason}", "Stopped")
            await self._sleep(self.limits.settle_s)

    # ------------------------------------------------------------------ checks

    async def _check(self, work: _Work, check: CheckSpec, step: Step) -> None:
        if check.match == "meaning":
            await self._judged(work, step)
            return
        expected = self.fixture.approved if check.match == "approved" else self._resolve(check.text or "")
        verdict, actual = await (self._editor_check(check, expected) if check.where == "editor" else self._file_check(check, expected))
        self._note(work, f"{check.where}_{check.match}", self._describe(check), actual, verdict, "the editor's text" if check.where == "editor" else "the file, read separately")
        template = value_template(check.text, None, self.data)[0] if check.text else None
        work.checks.append(DesktopCheck(where=check.where, match=check.match, text=template, count=check.count, verdict=verdict))  # type: ignore[arg-type]

    async def _editor_check(self, check: CheckSpec, expected: str) -> tuple[str, str]:
        wanted = self._shown(expected) if check.match == "approved" else expected

        def holds(seen: Observation) -> bool:
            return seen.text is not None and _holds(check, wanted, seen.text)

        # Reading needs no focus, but it must be the run's own document.
        seen = await self._wait(lambda look: self._owned(look) is not None or holds(look), min(self.limits.action_s, 5.0))
        problem = self._owned(seen)
        if problem is not None:
            raise self._taken_over(f"during the check, {problem}")
        if seen.text is None:
            return "unverified", "the editor's text could not be read"
        return ("passed", "it does") if holds(seen) else ("failed", self._mismatch(check, wanted, seen.text))

    def _owned(self, seen: Observation) -> str | None:
        return takeover(replace(seen, foreground=True), self._document)

    async def _file_check(self, check: CheckSpec, expected: str) -> tuple[str, str]:
        try:
            text = self._run_file.read().text
        except FileUnreadable as exc:
            return "unverified", str(exc)
        except (FileTampered, NotPlainText) as exc:
            return "failed", str(exc)
        if not _holds(check, expected, text):
            return "failed", self._mismatch(check, expected, text)
        if text not in self._known:  # true of the file, and still not what the run saved
            return "failed", f"it does, but the file changed after it was saved: {self._difference(self._known[0], text)}"
        return "passed", "it does"

    def _mismatch(self, check: CheckSpec, expected: str, text: str) -> str:
        if check.match == "approved":
            return self._difference(expected, text)
        found = occurrences(expected, text)
        return f"the text is there {found} times" if found else "the text is not there"

    async def _judged(self, work: _Work, step: Step) -> None:
        """An outcome no typed check can express: the decider judges it on the text of the run's own document."""
        expectation = self.data.redact(step.expected or step.action)
        seen = await self._look()
        problem = self._owned(seen)
        if problem is not None:
            raise self._taken_over(f"during the check, {problem}")
        verdict, actual = "unverified", "not judged: its text could not be read"
        if seen.text is not None:
            try:
                judgement = await judge(
                    self.decider,
                    [expectation],
                    purpose=SEMANTIC_PURPOSE,
                    task="A step of a desktop test has run. Judge whether the document open in the text editor now shows that the expected outcome holds.",
                    url="desktop://document",
                    title=self.profile.app_name,
                    page_text=self.data.redact(seen.text),
                )
                work.decisions += 1
                verdict, actual = judgement.verdicts[0], f"judged on the document (p={judgement.probabilities[0]:.2f})"
            except Exception as exc:  # the judge is a model: when it cannot answer, the outcome is not confirmed
                actual = f"not judged ({type(exc).__name__})"
        self._note(work, "semantic", expectation, actual, verdict, "a model", source="llm")
        work.checks.append(DesktopCheck(where="editor", match="meaning", text=value_template(step.expected or step.action, None, self.data)[0], verdict=verdict))  # type: ignore[arg-type]

    def _describe(self, check: CheckSpec) -> str:
        subject = "the editor shows" if check.where == "editor" else "the saved file holds"
        if check.match == "approved":
            return f"{subject} exactly the approved text"
        text = repr(self.data.redact(check.text or ""))
        if check.match == "absent":
            return f"{subject} no {text}"
        return f"{subject} {text}" + (f" exactly {check.count} time(s)" if check.count is not None else "")

    def _note(self, work: _Work, check: str, expected: str, actual: str, verdict: str, method: str, *, source: str = "deterministic") -> None:
        expected, actual = self.data.redact(expected), self.data.redact(actual)
        work.ledger.append(LedgerEntry(step=work.index, check=check, expected=expected, actual=actual, verdict=verdict, source=source))  # type: ignore[arg-type]
        work.assertions.append({"check": check, "expected": expected, "actual": actual, "verdict": verdict, "method": method, "at_s": round(time.monotonic() - self._started, 3)})

    # ------------------------------------------------------------------ small things

    @property
    def _run_file(self) -> RunFile:
        if self.file is None:
            raise DesktopError("the run's document was not prepared")
        return self.file

    @property
    def _document(self) -> str:
        return str(self._run_file.path)

    def _resolve(self, text: str) -> str:
        """The text a step types or looks for, with its values. An empty one would be found in every document."""
        try:
            value = self.data.resolve(text)
        except MissingSecretError as exc:
            raise _StepEnd("error", str(exc), "MissingSecret") from None
        if not value:
            raise _StepEnd("error", f"{text!r} has no value, so it can be neither typed nor looked for", "EmptyValue")
        return value

    def _difference(self, expected: str, actual: str) -> str:
        """Where two texts differ, with secrets masked first: quoting or cutting a line changes a secret so that it is
        not found any more."""
        masked = difference(self.data.redact(expected), self.data.redact(actual))
        return masked if masked != SAME_TEXT or expected == actual else "the texts differ only in a hidden value"

    def _shown(self, text: str) -> str:
        """``text`` of a file as this editor shows it."""
        return text.removesuffix("\n") if self.profile.hides_final_newline else text

    def _same(self, shown: str, saved: str) -> bool:
        return shown == self._shown(saved)

    def _file_or_none(self) -> FileState | None:
        try:
            return self._run_file.read()
        except FileUnreadable:  # being replaced by the editor: read again
            return None
        except (FileTampered, NotPlainText) as exc:
            raise _StepEnd("failed", str(exc), type(exc).__name__) from None

    def _check_intact(self, shown: str) -> None:
        """Refuse to act on a document that is not as the run left it: an edit that was undone must not be saved as done."""
        if shown != self._expected:
            raise _StepEnd("failed", f"the document changed since the run's last action: {self._difference(self._expected, shown)}", "DocumentChanged")

    def _check_unchanged(self, state: FileState | None) -> None:
        """Refuse to go on with a file that no longer holds what was confirmed in it: whatever it holds now, the edit did not survive."""
        if state is not None and state.text not in self._known:
            raise _StepEnd("failed", f"the file no longer holds what was saved: {self._difference(self._known[0], state.text)}", "FileChanged")

    async def _save(self, work: _Work) -> str | None:
        """Write the step's evidence. Returns what the look for it found in the way of the run's document, if anything."""
        first = next((item["check"] for item in work.assertions if item["verdict"] != "passed"), None)
        self.evidence.save_json(work.index, "assertions.json", {"assertions": work.assertions, "first_failing": first})
        problem = None
        if not self._open or self.gate.is_shut:
            return None
        try:
            seen = await self._call(self.provider.observe)
            problem = self._owned(seen)
            lines = [f"# {self.profile.app_name} · look {seen.snapshot} · {'in front' if seen.foreground else 'not in front'} · {len(seen.controls)} controls"]
            lines += [f'{control.role} "{control.name}"' + (f" | {', '.join(control.actions)}" if control.actions else "") for control in seen.controls]
            (self.evidence.step_dir(work.index) / "observation.txt").write_text(self.data.redact("\n".join(lines)) + "\n", encoding="utf-8")
        except AccessLost as exc:
            problem = str(exc)
        except DesktopError as exc:  # evidence only; the step's result stands without it
            logger.info("no observation for step %s (%s)", work.index, type(exc).__name__)
        return problem

    def _evidence_uris(self, index: int) -> tuple[str, ...]:
        directory = self.evidence.step_dir(index)
        return tuple(self.evidence.uri(index, name) for name in ("assertions.json", "observation.txt", "decisions.jsonl") if (directory / name).is_file())

    # ------------------------------------------------------------------ the end

    async def finish(self) -> list[str]:
        """Close the run's document when that is safe, else say where it was left; then write ``desktop.json``.

        Nothing is dispatched once the gate is shut, and a document with unsaved changes is never closed.
        """
        if self._finished:
            return []
        self._finished = True
        notes: list[str] = []
        if self.gate.is_shut:
            self.gate.acknowledge()
        if self._open and self.file is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._tidy()), self.limits.in_flight_s + self.limits.action_s)
            except Exception as exc:  # cleaning up never changes the result
                logger.info("the desktop document was left open (%s)", type(exc).__name__)
            if self._open and not await self._ended():
                self.left_open = str(self.file.path)
                notes.append(f"the test document was left open in {self.profile.app_name}: {self.left_open}")
        if self.file is not None and not self._open:  # closed just now, or by the case's own last step
            self.file.mask(self.data.redact)
        self.gate.shut("the run ended")
        self._write_record()
        self._let_go()
        return notes

    async def _ended(self) -> bool:
        """Whether the document is closed after all (the tester closed it, or the editor ended). Only looks."""
        try:
            self._open = not await asyncio.wait_for(self._call(self.provider.closed), self.limits.in_flight_s)
        except Exception as exc:  # not known: say where the document is rather than nothing
            logger.info("the desktop document may be open (%s)", type(exc).__name__)
        return not self._open

    async def _tidy(self) -> None:
        await self._call(lambda: None)  # an action on its way finishes first
        if not self.gate.is_shut:
            await self._close_document(_Work(0))

    def _let_go(self) -> None:
        def detach() -> None:
            with suppress(Exception):
                self.provider.detach()

        with suppress(RuntimeError):
            self._thread.submit(detach)
        self._thread.shutdown(wait=False)
        if not self._open and self.file is not None:
            shutil.rmtree(self.file.folder / "editor", ignore_errors=True)

    def _write_record(self) -> None:
        probed = self.probed
        record = {
            "platform": self.profile.platform,
            "editor": {"app": self.profile.app_id, "name": self.profile.app_name, "version": probed.editor_version if probed else None},
            "os_build": probed.os_build if probed else None,
            "driver": probed.driver if probed else None,
            "case_sha256": self.case_sha256,
            "profile_sha256": profile_hash(self.profile),
            "fixture": {"name": self.fixture_name, "before_sha256": self.fixture.digest("before"), "approved_sha256": self.fixture.digest("approved")},
            "document": str(self.file.path) if self.file is not None else None,
            "left_open": self.left_open,
            "reading": self.reading.records() if self.reading is not None else None,
            "screenshots": 0,
            **self.gate.record(),
        }
        self.evidence.run_dir.mkdir(parents=True, exist_ok=True)
        (self.evidence.run_dir / RECORD_FILE).write_text(masked_json(record, self.data.redact, indent=2) + "\n", encoding="utf-8")


def _holds(check: CheckSpec, expected: str, text: str) -> bool:
    if check.match == "approved":
        return text == expected
    if check.match == "absent":
        return expected not in text
    found = occurrences(expected, text)
    return found == check.count if check.count is not None else found > 0


def occurrences(wanted: str, text: str) -> int:
    """How many times ``wanted`` is in ``text``, overlapping ones included ("aa" is in "aaa" twice)."""
    found, at = 0, text.find(wanted)
    while at != -1:
        found, at = found + 1, text.find(wanted, at + 1)
    return found


def difference(expected: str, actual: str) -> str:
    """Where two texts first differ, in words a tester can act on."""
    wanted, got = expected.split("\n"), actual.split("\n")
    for number, (left, right) in enumerate(zip(wanted, got), start=1):
        if left != right:
            return f"line {number} is {_excerpt(right)}, not {_excerpt(left)}"
    if len(wanted) == len(got):
        return SAME_TEXT
    shorter = "ends early" if len(got) < len(wanted) else "goes on"
    line = (wanted if len(got) < len(wanted) else got)[min(len(wanted), len(got))]
    return f"the text {shorter} after line {min(len(wanted), len(got))}" + (f" ({_excerpt(line)})" if line else " (the final newline differs)")


def _excerpt(text: str) -> str:
    return repr(text if len(text) <= _EXCERPT else text[:_EXCERPT] + "…")


__all__ = ["RECORD_FILE", "DesktopLimits", "DesktopOutcome", "DesktopSession", "difference", "takeover"]
