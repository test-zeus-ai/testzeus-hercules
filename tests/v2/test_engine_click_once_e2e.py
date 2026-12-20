"""End-to-end (#245): a click is applied once, in real headless Chromium.

On ``checkin.html`` the first "Check in" counts, then keeps the page busy past the click's time limit; on
``checkin_fetch.html`` it keeps the page busy, then counts only when its request comes back (the effect arrives late).
Either way Playwright reports a click that reached the page as failed. The engine must not click again (by recovering
onto the same button, or by re-reading the step on the page with the click missing from what was done): one click per
step, so the readings after step 1 and step 2 are 1 and 2, in that order.

On ``checkin_overlay.html`` a loading cover receives the first click, which times out before it is sent while the page
changes (the cover goes): that click never reached the page, so it is tried again and counts once.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Sequence

import pytest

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
    Given I open "/{page}"
    When I click the "Check in" button
    Then I should see "Check-ins: 1"
    When I click the "Check in" button again
    Then I should see "Check-ins: 2"
"""
NOTE = "counted as done and not repeated"


class ClickUntilDone(ScriptedInterpreter):
    """A model asked what a step still needs: the click when what was done has no click on "Check in", else nothing."""

    async def remaining(self, text: str, done: Sequence[str], **kwargs: Any) -> Any:
        await super().remaining(text, done, **kwargs)
        if any("Check in" in item for item in done):
            return ()
        return (clicks("Check in", role="button").model_copy(update={"source": "page"}),)


def run_checkin(tmp_path: Path, page: str) -> tuple[RunResult, Path]:
    chromium = require_chromium()
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    settings = Settings.load(project, env={"HERCULES_HOME": str(tmp_path / "home")})
    telemetry = TelemetryClient(settings, HerculesPaths.from_settings(settings), transport=RecordingTransport())
    ctx = RunContext.create(settings, telemetry=telemetry)
    interpreter = ClickUntilDone(
        {
            f'I open "/{page}"': opens(f"/{page}"),
            'I click the "Check in" button': clicks("Check in", role="button"),
            'I click the "Check in" button again': clicks("Check in", role="button"),
            'I should see "Check-ins: 1"': sees("Check-ins: 1"),
            'I should see "Check-ins: 2"': sees("Check-ins: 2"),
        },
    )
    with serve_fixtures() as base_url:
        case = compile_feature(SCENARIO.format(page=page), base_url=base_url)
        deps = RunDeps(
            decider=LabelDecider(),
            interpreter=interpreter,
            perceiver=DomPerceiver(),
            limits=StepLimits(action_timeout_ms=500, miss_wait_s=0.1),
            env={"HERCULES_CHROMIUM": chromium},
        )
        result = asyncio.run(run_case(case, ctx, deps))
    return result, ctx.paths.run_dir(ctx.run_id)


def _decisions(run_dir: Path, step: int) -> list[Any]:
    return [json.loads(line) for line in (run_dir / "steps" / str(step) / "decisions.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("page", ["checkin.html", "checkin_fetch.html"])
def test_a_click_that_lands_with_an_error_is_not_repeated(tmp_path: Path, page: str) -> None:
    result, run_dir = run_checkin(tmp_path, page)

    assert [step.status for step in result.steps] == ["passed"] * 5, result.summary_text()
    assert result.status == "passed"
    # The first click is noted: it was sent to the page and reported an error, so it was counted as done.
    assert any(NOTE in note for note in result.steps[1].notes), result.steps[1].notes
    assert len(_decisions(run_dir, 2)) == 1, "the button was chosen (and clicked) once"


def test_a_click_that_failed_before_it_was_sent_is_tried_again(tmp_path: Path) -> None:
    result, _ = run_checkin(tmp_path, "checkin_overlay.html")

    assert [step.status for step in result.steps] == ["passed"] * 5, result.summary_text()
    assert not any(NOTE in note for note in result.steps[1].notes), "a click the cover received never counts as done"
