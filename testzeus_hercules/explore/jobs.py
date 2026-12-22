"""What the coordinator hands an explorer or a reproducer run, and the files they write back.

Kept apart from :mod:`~testzeus_hercules.explore.explorer` and :mod:`~testzeus_hercules.explore.reproduce`, which do the
work and load the whole run engine: the daemon plans sessions from these alone, so it must stay light to import.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from testzeus_hercules.explore.missions import RUBRIC
from testzeus_hercules.explore.models import Charter, Clue, EnvironmentInfo, Promise, Scope, Turn

__all__ = ["EXPLORE_DIR", "FINDING_FILE", "ExploreJob", "ReproJob", "read_jsonl"]

EXPLORE_DIR = "explore"
FINDING_FILE = "finding.json"


class ExploreJob(BaseModel):
    """What one explorer run is asked to do (written by the coordinator, read by the worker)."""

    model_config = ConfigDict(extra="forbid")

    session: str
    charter: Charter
    mission: str
    levers: list[str]
    scope: Scope = Field(default_factory=Scope)
    base_url: str
    start_url: str
    promises: list[Promise] = Field(default_factory=list)
    baseline: list[str] = Field(default_factory=list)
    tried: list[list[str]] = Field(default_factory=list, description="(state, element, lever, variant) the session already tried")
    judge: bool = True
    judge_bar: float = 0.9
    ask_before_forbidden: bool = False
    replay: list[Turn] = Field(default_factory=list, description="reproducer jobs: the turns to replay instead of exploring")
    save_state_to: str | None = Field(default=None, description="setup jobs: write the storage state the case's steps reach to this file (mode 0600)")


class ReproJob(BaseModel):
    """What one reproducer run is asked to do."""

    model_config = ConfigDict(extra="forbid")

    session: str
    clue: Clue
    runs: int = 3
    base_url: str
    start_url: str
    scope: Scope = Field(default_factory=Scope)
    promises: list[Promise] = Field(default_factory=list)
    mission: str = ""
    rubric: dict[str, str] = Field(default_factory=lambda: dict(RUBRIC))
    environment: EnvironmentInfo = Field(default_factory=EnvironmentInfo)
    setup: list[Turn] = Field(default_factory=list, description="the start case's recorded steps: each replay signs in afresh instead of reusing a session")
    history: list[Turn] = Field(default_factory=list, description="the session's earlier moves (other charters, same signed-in session): tried in front of the clue's own moves when those alone miss")
    # Proposed cases wait outside the project's cases until a person keeps them (see explore/cases.py).
    cases_dir: str = ".hercules/explore/cases"
    minimize_runs: int = 15


def read_jsonl(path: Path, model: type[BaseModel]) -> list[Any]:
    """Records of ``model`` from a JSON-lines file (a missing file is empty; a bad line is skipped)."""
    if not path.is_file():
        return []
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            with contextlib.suppress(ValueError):
                found.append(model.model_validate_json(line))
    return found
