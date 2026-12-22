"""Running exported tests: a pytest-playwright stand-in, the exported Python file under pytest, and type checks.

pytest-playwright is not a Hercules dependency. When it is not installed, :func:`run_exported_python`
writes a ``conftest.py`` next to the exported file that provides the ``playwright`` and ``page`` fixtures
it would (the installed ``playwright`` package, headless Chromium), so the exported file runs unchanged.

TypeScript exports are type-checked against ``@playwright/test`` with the ``tsc`` command from ``tests/typescript``
(``npm ci --ignore-scripts`` there installs both). Without it those checks are skipped, except where
``HERCULES_TEST_REQUIRE_TYPESCRIPT`` is set, as CI does: there a missing compiler is an error, never a quiet skip.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
NODE_MODULES = REPO / "tests" / "typescript" / "node_modules"
_TSC = NODE_MODULES / "typescript" / "bin" / "tsc"

CONFTEST = '''\
"""Stand-in for pytest-playwright's fixtures (written by the Hercules export tests)."""

import os

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def playwright():
    with sync_playwright() as instance:
        yield instance


@pytest.fixture(scope="session")
def browser(playwright):
    launched = playwright.chromium.launch(executable_path=os.environ.get("HERCULES_EXPORT_CHROMIUM") or None, headless=True)
    yield launched
    launched.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    yield context.new_page()
    context.close()
'''


def has_pytest_playwright() -> bool:
    return importlib.util.find_spec("pytest_playwright") is not None


def run_exported_python(code: str, directory: Path, *, env: dict[str, str], chromium: str | None, filename: str = "test_exported.py") -> subprocess.CompletedProcess[str]:
    """Run an exported pytest-playwright file with pytest in its own process; returns the completed process."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_text(code, encoding="utf-8")
    (directory / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    if not has_pytest_playwright():
        (directory / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    environment = {key: value for key, value in os.environ.items() if not key.startswith(("HERCULES_", "PYTEST_"))}
    environment.update(env)
    if chromium:
        environment["HERCULES_EXPORT_CHROMIUM"] = chromium
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", "-c", str(directory / "pytest.ini"), "--rootdir", str(directory), str(directory / filename)]
    return subprocess.run(command, cwd=directory, env=environment, capture_output=True, text=True, timeout=300)


def node() -> str | None:
    return shutil.which("node")


def has_typescript() -> bool:
    """Whether TypeScript can be checked here; an error when it cannot but ``HERCULES_TEST_REQUIRE_TYPESCRIPT`` is set."""
    ready = node() is not None and _TSC.is_file() and (NODE_MODULES / "@playwright" / "test" / "package.json").is_file()
    if not ready and os.environ.get("HERCULES_TEST_REQUIRE_TYPESCRIPT"):
        raise RuntimeError("TypeScript checks are required here: install Node.js and run `npm ci --ignore-scripts` in tests/typescript")
    return ready


needs_typescript = pytest.mark.skipif(not has_typescript(), reason="run `npm ci --ignore-scripts` in tests/typescript to check TypeScript exports")


def _link_node_modules(directory: Path) -> None:
    link = directory / "node_modules"
    if not link.exists():
        link.symlink_to(NODE_MODULES, target_is_directory=True)


def _tsc(directory: Path, filename: str, options: dict[str, Any]) -> str:
    _link_node_modules(directory)
    config = {"compilerOptions": {"target": "ES2022", "module": "commonjs", "lib": ["ES2022", "DOM"], "types": ["node"], "skipLibCheck": True, **options}, "files": [filename]}
    (directory / "tsconfig.json").write_text(json.dumps(config), encoding="utf-8")
    command = [node() or "node", str(_TSC), "-p", str(directory / "tsconfig.json"), "--pretty", "false"]
    done = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=300)
    output = (done.stdout + done.stderr).strip()
    return output or ("" if done.returncode == 0 else f"tsc exited with {done.returncode}")


def typescript_errors(code: str, directory: Path) -> str:
    """What ``tsc`` reports for ``code``, a Playwright Test file, in strict mode ("" when it is valid)."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "exported.spec.ts").write_text(code, encoding="utf-8")
    return _tsc(directory, "exported.spec.ts", {"strict": True, "noEmit": True})


def compile_typescript(source: Path) -> Path:
    """The JavaScript ``tsc`` writes for ``source`` (its syntax is checked, its types are not)."""
    problems = _tsc(source.parent, source.name, {"noCheck": True, "outDir": "out"})
    assert problems == "", problems
    return source.parent / "out" / f"{source.stem}.js"


def run_exported_typescript(code: str, directory: Path, *, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run an exported Playwright Test file that needs no browser (API steps only) with the real test runner."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "exported.spec.ts").write_text(code, encoding="utf-8")
    _link_node_modules(directory)
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HERCULES_")}
    command = [node() or "node", str(NODE_MODULES / "@playwright" / "test" / "cli.js"), "test", "--reporter=line", "--workers=1"]
    return subprocess.run(command, cwd=directory, env={**environment, **env}, capture_output=True, text=True, timeout=300)
