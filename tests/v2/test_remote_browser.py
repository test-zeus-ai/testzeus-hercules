"""A run's browser on a remote Chromium over CDP (HERCULES_CDP_ENDPOINT, or v1's CDP_ENDPOINT_URL), e.g. Browser Use."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, AsyncIterator

import pytest

from testzeus_hercules.engine.browser_launch import BrowserLaunch, BrowserSetupError
from testzeus_hercules.engine.remote_browser import CDP_ENDPOINT_ENV, CDP_ENDPOINT_V1_ENV, cdp_endpoint, connect_remote, egress_problem, endpoint_label
from testzeus_hercules.engine.run_graph import PlaywrightLauncher, RunDeps, run_case
from testzeus_hercules.engine.step_graph import StepLimits
from testzeus_hercules.kernel.paths import HerculesPaths
from testzeus_hercules.kernel.run_context import ListEventSink, RunContext
from testzeus_hercules.kernel.settings import Settings
from testzeus_hercules.kernel.telemetry import RecordingTransport, TelemetryClient

from tests.v2.engine_fixtures.browser import require_chromium
from tests.v2.engine_fixtures.fakes import FakeActions, FakePage, FakePerceiver, LabelDecider, ScriptedInterpreter
from tests.v2.test_engine_run_graph import READINGS, login_case

BROWSER_USE = "wss://connect.browser-use.com?apiKey=bu_s3cret&proxyCountryCode=us"


# --------------------------------------------------------------------------- the address


def test_the_v2_name_wins_and_the_v1_name_still_works() -> None:
    assert cdp_endpoint({}) is None
    assert cdp_endpoint({CDP_ENDPOINT_ENV: "  "}) is None
    assert cdp_endpoint({CDP_ENDPOINT_V1_ENV: BROWSER_USE}) == BROWSER_USE
    assert cdp_endpoint({CDP_ENDPOINT_ENV: "ws://127.0.0.1:9222", CDP_ENDPOINT_V1_ENV: BROWSER_USE}) == "ws://127.0.0.1:9222"


def test_the_launcher_connects_only_when_an_address_is_set() -> None:
    assert RunDeps(decider=LabelDecider(), env={}).resolve_launcher().remote is False
    launcher = RunDeps(decider=LabelDecider(), env={CDP_ENDPOINT_V1_ENV: BROWSER_USE}).resolve_launcher()
    assert launcher.remote is True and launcher.cdp_endpoint == BROWSER_USE


@pytest.mark.parametrize(
    ("endpoint", "label"),
    [
        (BROWSER_USE, "wss://connect.browser-use.com"),
        ("wss://user:pa55@cdp.example.com/devtools/browser/abc?token=t0k", "wss://cdp.example.com"),
        ("http://[::1", "?://?"),
    ],
)
def test_the_label_names_only_scheme_and_host(endpoint: str, label: str) -> None:
    assert endpoint_label(endpoint) == label


@pytest.mark.parametrize(
    ("endpoint", "policy", "local_hosts", "allowed"),
    [
        (BROWSER_USE, "hybrid", (), True),
        (BROWSER_USE, "hybrid-text", (), True),
        (BROWSER_USE, "local", (), False),
        ("ws://127.0.0.1:9222/devtools/browser/x", "local", (), True),
        ("http://localhost:9222", "local", (), True),
        ("ws://chrome-box:9222", "local", ("chrome-box",), True),
    ],
)
def test_the_local_egress_policy_allows_only_a_browser_on_this_machine(endpoint: str, policy: str, local_hosts: tuple[str, ...], allowed: bool) -> None:
    problem = egress_problem(endpoint, policy, local_hosts)
    assert (problem is None) is allowed
    if problem is not None:
        assert "bu_s3cret" not in problem and "connect.browser-use.com" in problem


# --------------------------------------------------------------------------- connecting


class _Chromium:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def connect_over_cdp(self, endpoint: str, **kwargs: Any) -> str:
        self.calls.append((endpoint, kwargs))
        if self.error is not None:
            raise self.error
        return "browser"


class _Playwright:
    def __init__(self, error: Exception | None = None) -> None:
        self.chromium = _Chromium(error)


def _connect(endpoint: str, setup: BrowserLaunch, playwright: _Playwright | None = None) -> Any:
    return asyncio.run(connect_remote(playwright or _Playwright(), endpoint, setup))


def test_a_failed_connection_names_the_host_never_the_key() -> None:
    playwright = _Playwright(RuntimeError(f"WebSocket error: {BROWSER_USE} 401 Unauthorized"))
    with pytest.raises(BrowserSetupError) as caught:
        _connect(BROWSER_USE, BrowserLaunch("chromium", {"headless": True}), playwright)
    message = str(caught.value)
    assert "bu_s3cret" not in message and "wss://connect.browser-use.com" in message and "RuntimeError" in message
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_the_connection_uses_the_address_as_given() -> None:
    playwright = _Playwright()
    assert _connect(BROWSER_USE, BrowserLaunch("chromium", {"headless": True, "executable_path": "/opt/chromium"}), playwright) == "browser"
    assert playwright.chromium.calls[0][0] == BROWSER_USE


@pytest.mark.parametrize(
    ("endpoint", "setup", "message"),
    [
        ("ftp://host/x", BrowserLaunch("chromium"), "ws://, wss://, http:// or https://"),
        ("not an address", BrowserLaunch("chromium"), "ws://, wss://, http:// or https://"),
        (BROWSER_USE, BrowserLaunch("firefox"), "Chromium only"),
        (BROWSER_USE, BrowserLaunch("chromium", {"headless": True, "args": ["--x"], "proxy": {"server": "p"}}), "args, proxy"),
        (BROWSER_USE, BrowserLaunch("chromium", {"channel": "chrome"}), "channel"),
    ],
)
def test_what_a_remote_browser_cannot_do_is_refused_before_connecting(endpoint: str, setup: BrowserLaunch, message: str) -> None:
    playwright = _Playwright()
    with pytest.raises(BrowserSetupError, match=message):
        _connect(endpoint, setup, playwright)
    assert playwright.chromium.calls == []


# --------------------------------------------------------------------------- in a run


class _RemoteLauncher:
    """Stands in for PlaywrightLauncher with an address set."""

    remote = True

    def __init__(self, endpoint: str) -> None:
        self.cdp_endpoint = endpoint
        self.opened = 0

    @contextlib.asynccontextmanager
    async def open(self, *, viewport: tuple[int, int], headless: bool, **_: Any) -> AsyncIterator[Any]:
        self.opened += 1
        yield FakePage(url="about:blank")


def _run(tmp_path: Path, launcher: _RemoteLauncher, egress: str) -> Any:
    project = tmp_path / "project"
    project.mkdir(parents=True, exist_ok=True)
    settings = Settings.load(project, env={"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_EGRESS": egress})
    telemetry = TelemetryClient(settings, HerculesPaths.from_settings(settings), transport=RecordingTransport())
    ctx = RunContext.create(settings, run_id="r_remote_1", events=ListEventSink(), telemetry=telemetry)
    deps = RunDeps(
        decider=LabelDecider(),
        interpreter=ScriptedInterpreter(READINGS),
        perceiver=FakePerceiver(),
        launcher=launcher,
        actions=FakeActions(text="Welcome, alice"),
        env={"APP_PW": "pw"},
        limits=StepLimits(assert_timeout_ms=10),
    )
    return asyncio.run(run_case(login_case(), ctx, deps)), ctx


def test_a_run_under_the_local_policy_does_not_reach_a_remote_browser(tmp_path: Path) -> None:
    launcher = _RemoteLauncher(BROWSER_USE)
    result, _ = _run(tmp_path, launcher, "local")
    assert launcher.opened == 0
    assert result.status == "error"
    text = result.model_dump_json()
    assert "egress policy 'local' forbids a remote browser" in text and "bu_s3cret" not in text


def test_a_run_on_a_remote_browser_records_no_local_browser_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from testzeus_hercules.engine import run_graph

    recorded: list[Any] = []

    async def record(page: Any, run_dir: Path) -> None:
        recorded.append(page)

    monkeypatch.setattr(run_graph, "record_browser", record)
    launcher = _RemoteLauncher(BROWSER_USE)
    result, ctx = _run(tmp_path, launcher, "hybrid")
    assert launcher.opened == 1 and result.status == "passed"
    assert recorded == [], "a remote browser's process id would name an unrelated process on this machine"
    assert not any("bu_s3cret" in path.read_text(errors="ignore") for path in ctx.paths.run_dir(ctx.run_id).rglob("*") if path.is_file())


# --------------------------------------------------------------------------- end to end, against a real Chromium


@pytest.fixture
def chromium_over_cdp() -> Iterator[str]:
    """A headless Chromium listening for CDP on loopback; yields its ws:// address. Not Hercules' to stop."""
    executable = require_chromium()
    # A short folder: Chromium's singleton socket goes under it, and a long path aborts Chromium on Linux.
    folder = Path(tempfile.mkdtemp(prefix="cdp-", dir="/tmp"))
    process = subprocess.Popen(
        [executable, "--headless=new", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={folder}", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        port_file, deadline = folder / "DevToolsActivePort", time.monotonic() + 30
        while not port_file.exists() or len(port_file.read_text().splitlines()) < 2:
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail("Chromium did not start listening for CDP")
            time.sleep(0.05)
        port, path = port_file.read_text().splitlines()[:2]
        yield f"ws://127.0.0.1:{port}{path}"
        assert process.poll() is None, "Hercules stopped a browser it did not start"
    finally:
        process.kill()
        process.wait()
        shutil.rmtree(folder, ignore_errors=True)


def test_a_run_drives_a_remote_chromium_and_records_its_video(chromium_over_cdp: str, tmp_path: Path) -> None:
    video_dir = tmp_path / "video"

    async def go() -> str:
        launcher = PlaywrightLauncher(env={}, cdp_endpoint=chromium_over_cdp)
        async with launcher.open(viewport=(800, 600), headless=True, video_dir=video_dir) as page:
            await page.set_content("<h1>hello from a remote browser</h1>")
            await page.wait_for_timeout(300)
            viewport = page.viewport_size
            assert viewport == {"width": 800, "height": 600}
            return await page.inner_text("h1")

    assert asyncio.run(go()) == "hello from a remote browser"
    assert [path.suffix for path in video_dir.iterdir()] == [".webm"], "the run's video is recorded on this machine"
