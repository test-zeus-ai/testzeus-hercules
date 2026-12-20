"""End-to-end (#245): a click that lands but reports an error is never repeated.

The page's first "Check in" keeps the page busy past the click's time limit after counting the check-in, so Playwright
reports the click as failed although it landed. The engine must not click again (by recovering onto the same button, or
by re-reading the step on the page with the click missing from what was done): one click per step, so the readings after
step 1 and step 2 are 1 and 2, in that order.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Sequence

from testzeus_hercules.cases.gherkin import compile_feature
from testzeus_hercules.cases.models import RunResult
from testzeus_hercules.engine.run_graph import RunDeps, run_case
from testzeus_hercules.engine.step_graph import StepLimits
from testzeus_hercules.kernel.paths import HerculesPaths
from testzeus_hercules.kernel.run_context import RunContext
from testzeus_hercules.kernel.settings import Settings
from testzeus_hercules.kernel.telemetry import RecordingTransport, TelemetryClient

from tests.v2.engine_fixtures.browser import require_chromium, serve_fixtures
from tests.v2.engine_fixtures.fakes import DomPerceiver, LabelDecider, ScriptedInterpreter, clicks, opens, sees

SCENARIO = """\
Feature: Check in
  Scenario: Each click counts once
    Given I open "/checkin.html"
    When I click the "Check in" button
    Then I should see "Check-ins: 1"
    When I click the "Check in" button again
    Then I should see "Check-ins: 2"
"""


class ClickUntilDone(ScriptedInterpreter):
    """A model asked what a step still needs: the click when what was done has no click on "Check in", else nothing."""

    async def remaining(self, text: str, done: Sequence[str], **kwargs: Any) -> Any:
        await super().remaining(text, done, **kwargs)
        if any("Check in" in item for item in done):
            return ()
        return (clicks("Check in", role="button").model_copy(update={"source": "page"}),)


def run_checkin(tmp_path: Path) -> tuple[RunResult, Path, ClickUntilDone]:
    chromium = require_chromium()
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    settings = Settings.load(project, env={"HERCULES_HOME": str(tmp_path / "home")})
    telemetry = TelemetryClient(settings, HerculesPaths.from_settings(settings), transport=RecordingTransport())
    ctx = RunContext.create(settings, telemetry=telemetry)
    interpreter = ClickUntilDone(
        {
            'I open "/checkin.html"': opens("/checkin.html"),
            'I click the "Check in" button': clicks("Check in", role="button"),
            'I click the "Check in" button again': clicks("Check in", role="button"),
            'I should see "Check-ins: 1"': sees("Check-ins: 1"),
            'I should see "Check-ins: 2"': sees("Check-ins: 2"),
        },
    )
    with serve_fixtures() as base_url:
        case = compile_feature(SCENARIO, base_url=base_url)
        deps = RunDeps(
            decider=LabelDecider(),
            interpreter=interpreter,
            perceiver=DomPerceiver(),
            limits=StepLimits(action_timeout_ms=500, miss_wait_s=0.1),
            env={"HERCULES_CHROMIUM": chromium},
        )
        result = asyncio.run(run_case(case, ctx, deps))
    return result, ctx.paths.run_dir(ctx.run_id), interpreter


def test_a_click_that_lands_with_an_error_is_not_repeated(tmp_path: Path) -> None:
    result, run_dir, _ = run_checkin(tmp_path)

    assert [step.status for step in result.steps] == ["passed"] * 5, result.summary_text()
    assert result.status == "passed"
    # The first click is noted: it reported an error, the page changed, so it was counted as done and not repeated.
    first = result.steps[1]
    assert any("not repeated" in note for note in first.notes), first.notes
    clicks_done = [json.loads(line) for line in (run_dir / "steps" / "2" / "decisions.jsonl").read_text().splitlines()]
    assert len(clicks_done) == 1, "the button was chosen (and clicked) once"
