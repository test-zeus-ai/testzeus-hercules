"""What the long-running daemon loads: it only plans and supervises, so the run engine stays out of its process."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from testzeus_hercules.daemon.store import RunStore

# The run engine's stack. Each run is its own worker process and loads these there.
ENGINE_STACK = ("langgraph", "langchain_core", "langsmith", "sqlalchemy", "playwright")


def _loaded(code: str) -> list[str]:
    """The engine-stack packages loaded after ``code`` ran in a fresh interpreter."""
    probe = f"import json, sys\n{code}\nprint(json.dumps([name for name in {ENGINE_STACK!r} if name in sys.modules]))\n"
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return list(json.loads(done.stdout.strip().splitlines()[-1]))


@pytest.mark.parametrize(
    "code",
    [
        "import testzeus_hercules.daemon.app",
        # What the daemon imports only when asked must not bring the engine in either: it would stall every request.
        "import testzeus_hercules.engine.data, testzeus_hercules.engine.factory, testzeus_hercules.engine.plan, testzeus_hercules.engine.plan_run, testzeus_hercules.export",
        "import testzeus_hercules.cli.case_file, testzeus_hercules.cli.deciders, testzeus_hercules.cli.doctor, testzeus_hercules.cases.devices, testzeus_hercules.daemon.dashboard",
        "import testzeus_hercules.explore.coordinator, testzeus_hercules.explore.report, testzeus_hercules.explore.reverify, testzeus_hercules.clouds.runner, testzeus_hercules.clouds.mobile",
    ],
)
def test_the_daemon_does_not_load_the_run_engine(code: str) -> None:
    assert _loaded(code) == []


def test_a_session_loads_its_start_case_without_the_run_engine(tmp_path: Path) -> None:
    (tmp_path / "login.feature").write_text("Feature: Shop\n  Scenario: Sign in\n    When I sign in\n    Then I see my orders\n", encoding="utf-8")
    code = (
        "from pathlib import Path\nfrom types import SimpleNamespace\n"
        "from testzeus_hercules.explore.coordinator import Session\n"
        f"session = SimpleNamespace(spec=SimpleNamespace(start_case='login.feature'), project_dir=Path({str(tmp_path)!r}))\n"
        "session._inside_project = lambda name: Session._inside_project(session, name)\n"
        "assert Session._start_case(session).title == 'Sign in'"
    )
    assert _loaded(code) == []


def test_a_run_worker_loads_sqlalchemy_only_for_a_sql_step() -> None:
    assert "sqlalchemy" not in _loaded("import testzeus_hercules.engine.service")


def test_the_moved_names_are_still_where_they_were() -> None:
    from testzeus_hercules.cli import case_file, run
    from testzeus_hercules.explore import explorer, jobs, reproduce

    assert explorer.ExploreJob is jobs.ExploreJob and explorer.read_jsonl is jobs.read_jsonl and explorer.EXPLORE_DIR == jobs.EXPLORE_DIR == "explore"
    assert reproduce.ReproJob is jobs.ReproJob and reproduce.FINDING_FILE == jobs.FINDING_FILE == "finding.json"
    assert run.load_case is case_file.load_case and run.CaseLoadError is case_file.CaseLoadError


def test_the_run_list_reads_an_index_and_keeps_its_order(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    for name in ("r_a", "r_b", "r_c", "r_d"):
        store.create_run(name, case={"id": name, "title": name, "steps": []}, options={})
    # Two runs of the same millisecond: the later one created is listed first.
    with sqlite3.connect(store.path) as db:
        db.executemany(
            "UPDATE runs SET created_at = ? WHERE id = ?",
            [("2026-01-01T00:00:00.000+00:00", "r_d"), ("2026-01-02T00:00:00.000+00:00", "r_a"), ("2026-01-02T00:00:00.000+00:00", "r_b"), ("2026-01-03T00:00:00.000+00:00", "r_c")],
        )
        plan = " ".join(str(row) for row in db.execute("EXPLAIN QUERY PLAN SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT 50"))
    assert [run["id"] for run in store.list_runs()] == ["r_c", "r_b", "r_a", "r_d"]
    assert [run["id"] for run in store.run_times("2026-01-02")] == ["r_a", "r_b", "r_c"]
    store.close()
    assert "runs_created" in plan and "TEMP B-TREE" not in plan


def test_a_database_from_an_earlier_version_gets_the_index_and_keeps_its_runs(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    first = RunStore(path)
    first.create_run("r_old", case={"id": "c", "title": "Old", "steps": []}, options={})
    first.close()
    with sqlite3.connect(path) as db:
        db.execute("DROP INDEX IF EXISTS runs_created")
    again = RunStore(path)
    assert [run["id"] for run in again.list_runs()] == ["r_old"]
    again.close()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'runs_created'").fetchone()
