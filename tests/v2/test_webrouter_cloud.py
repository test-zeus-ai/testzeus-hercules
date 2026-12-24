"""WebRouter as a cloud: web tests in a Chromium session opened through WebRouter, connected over CDP.

Everything here runs offline with no keys: the check opens no session, and the end-to-end tests use WebRouter's
``local`` backend, which launches Playwright's own Chromium on this machine and loads a ``data:`` page.
"""

from __future__ import annotations

import asyncio
import importlib
import io
import json
import os
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from tests.v2.engine_fixtures.browser import require_chromium
from tests.v2.test_export_render import result as web_result

from testzeus_hercules.cases.browser_options import BrowserOptions, ProxySettings
from testzeus_hercules.cli import cloud_cmd
from testzeus_hercules.cli.main import build_parser
from testzeus_hercules.clouds import check as check_module
from testzeus_hercules.clouds import runner as runner_module
from testzeus_hercules.clouds.bundle import WEBROUTER_MIN_VERSION, WEBROUTER_SESSION_TIMEOUT_S, WebOptions, connect_conftest, web_bundle
from testzeus_hercules.clouds.check import check_credentials
from testzeus_hercules.clouds.credentials import (
    CloudCredentials,
    CredentialError,
    clouds_file,
    find_credentials,
    save_credentials,
    with_cloud_credentials,
)
from testzeus_hercules.clouds.devices import DeviceFetchError, fetch_devices
from testzeus_hercules.clouds.mobile import appium_export_for_cloud
from testzeus_hercules.clouds.registry import APP_CLOUD_IDS, CLOUD_IDS, CLOUDS, WEBROUTER_BACKENDS
from testzeus_hercules.clouds.runner import CloudRunError, CloudRuns, MobileOptions
from testzeus_hercules.daemon.clouds import CloudRunCreate
from testzeus_hercules.export.common import ExportError
from testzeus_hercules.kernel.settings import Settings

BACKEND_ENV = "WEBROUTER_BROWSER"
KEY_ENV = "WEBROUTER_BROWSER_KEY"
NAMES = (BACKEND_ENV, KEY_ENV)
KEY = "wr_s3cr3t-key/with+chars"


def _settings(tmp_path: Path, **env: str) -> Settings:
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return Settings.load(project, env={"HERCULES_HOME": str(tmp_path / "home"), **env})


def _no_network(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("the WebRouter check must not make a network call")


# --------------------------------------------------------------------------- the registry and credentials


def test_webrouter_is_a_web_only_cloud_kept_off_the_integrations_screen() -> None:
    info = CLOUDS["webrouter"]

    assert "webrouter" in CLOUD_IDS and "webrouter" not in APP_CLOUD_IDS
    assert info.web_mode == "connect" and not info.mobile and not info.in_app and not info.identity_secret
    assert info.keyless == ("local",)
    with pytest.raises(ValidationError, match="command line only"):
        CloudRunCreate(cloud="webrouter")


def test_the_local_backend_needs_no_key(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    local = find_credentials("webrouter", settings, {BACKEND_ENV: "local"})
    steel = find_credentials("webrouter", settings, {BACKEND_ENV: "steel"})
    keyed = find_credentials("webrouter", settings, {BACKEND_ENV: "steel", KEY_ENV: KEY})

    assert (local.found, local.source, local.username, local.access_key) == (True, "env", "local", None)
    assert not steel.found, "a cloud backend needs its key"
    assert keyed.found and KEY not in repr(keyed)


def test_a_backend_is_saved_with_its_key_and_local_without_one(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    save_credentials("webrouter", settings, "steel", KEY)
    assert f"{KEY_ENV}='{KEY}'" in clouds_file(settings.home_dir).read_text(encoding="utf-8")
    save_credentials("webrouter", settings, "local", "")

    text = clouds_file(settings.home_dir).read_text(encoding="utf-8")
    found = find_credentials("webrouter", settings, {})
    assert f"{BACKEND_ENV}='local'" in text and KEY not in text, "the key of the backend before is dropped"
    assert (found.found, found.source, found.username) == (True, "file", "local")
    assert with_cloud_credentials({}, settings) == {BACKEND_ENV: "local"}
    with pytest.raises(CredentialError):
        save_credentials("webrouter", settings, "steel", "")
    with pytest.raises(CredentialError, match="must be one of"):
        save_credentials("webrouter", settings, "chrome", KEY)


def test_the_check_opens_no_session(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    def check(env: dict[str, str]) -> Any:
        return asyncio.run(check_credentials("webrouter", find_credentials("webrouter", settings, env), settings, _no_network))

    local, steel, missing = check({BACKEND_ENV: "local"}), check({BACKEND_ENV: "steel", KEY_ENV: KEY}), check({})

    assert local.ok and "local backend needs no key" in local.message
    assert steel.ok and "not verified here, so no billed session starts" in steel.message and KEY not in steel.message
    assert not missing.ok and BACKEND_ENV in missing.message


def test_the_check_names_the_extra_when_webrouter_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(tmp_path)
    real = check_module.importlib.util.find_spec
    monkeypatch.setattr(check_module.importlib.util, "find_spec", lambda name, *args: None if name == "web_router" else real(name, *args))

    result = asyncio.run(check_credentials("webrouter", find_credentials("webrouter", settings, {BACKEND_ENV: "local"}), settings, _no_network))

    assert not result.ok and "testzeus-hercules[webrouter]" in result.message


def test_native_app_runs_and_device_lists_are_refused() -> None:
    with pytest.raises(ExportError, match="web tests only"):
        appium_export_for_cloud(web_result(), "webrouter")
    credentials = CloudCredentials("webrouter", BACKEND_ENV, KEY_ENV, "env", "steel", KEY)
    with pytest.raises(DeviceFetchError, match="no device list"):
        asyncio.run(fetch_devices("webrouter", credentials, _no_network))


# --------------------------------------------------------------------------- the command line


def _cli(argv: list[str], tmp_path: Path, stdin: str = "", env: dict[str, str] | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    args = build_parser().parse_args(argv + ["--project", str(tmp_path)])
    environment = {"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_TELEMETRY": "0", **(env or {})}
    code = cloud_cmd.run_cloud_command(args, env=environment, out=out, err=err, stdin=io.StringIO(stdin))
    return code, out.getvalue(), err.getvalue()


def test_connect_takes_a_backend_and_a_key_only_a_cloud_backend_needs(tmp_path: Path) -> None:
    code, out, err = _cli(["cloud", "connect", "webrouter", "--backend", "local"], tmp_path)
    assert code == 0, err
    assert "local backend needs no key" in out
    code, _, err = _cli(["cloud", "connect", "webrouter", "--backend", "steel"], tmp_path)
    assert code == 2 and "pipe the access key" in err
    code, _, err = _cli(["cloud", "connect", "webrouter", "--username", "me"], tmp_path, KEY + "\n")
    assert code == 2 and "takes --backend" in err
    code, _, err = _cli(["cloud", "connect", "browserstack", "--backend", "local"], tmp_path, KEY + "\n")
    assert code == 2 and "for WebRouter only" in err
    with pytest.raises(SystemExit):
        build_parser().parse_args(["cloud", "devices", "webrouter"])


@pytest.mark.parametrize("cloud, backend", [("webrouter", "steel"), ("browserstack", None)])
def test_launch_refuses_hosted_backends_before_any_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cloud: str, backend: str | None) -> None:
    monkeypatch.setattr(check_module, "check_credentials", _no_network)
    monkeypatch.setattr(runner_module, "check_local_webrouter", _no_network)
    env = {BACKEND_ENV: backend, KEY_ENV: KEY} if backend else {}

    code, out, _ = _cli(["cloud", "check", cloud, "--launch"], tmp_path, env=env)

    assert code == 1 and "--launch requires the WebRouter local backend" in out
    assert KEY not in out


@pytest.mark.parametrize("bad_executable", [False, True])
def test_launch_checks_cdp_and_releases_the_local_session(tmp_path: Path, short_temp: Path, bad_executable: bool) -> None:
    env = {
        BACKEND_ENV: "local",
        "CHROME_PATH": str(tmp_path / "missing-browser") if bad_executable else require_chromium(),
        "HOME": str(tmp_path),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TMPDIR": str(short_temp),
        "PW_TEST_CONNECT_WS_ENDPOINT": "ws://127.0.0.1:0/unused",
        KEY_ENV: KEY,
    }

    code, out, _ = _cli(["cloud", "check", "webrouter", "--launch"], tmp_path, env=env)

    assert code == int(bad_executable)
    assert ("could not launch local Chromium" if bad_executable else "Playwright connected over CDP") in out
    assert KEY not in out
    assert list(short_temp.glob("web-router-local-*")) == []


def test_cloud_list_shows_webrouter_as_web_only(tmp_path: Path) -> None:
    code, out, _ = _cli(["cloud", "list"], tmp_path, env={BACKEND_ENV: "local"})

    assert code == 0 and "WebRouter" in out and "with the local backend" in out and "not supported" in out


# --------------------------------------------------------------------------- the project


def test_the_project_opens_a_webrouter_session_over_cdp() -> None:
    bundle = web_bundle(web_result(), "webrouter", WebOptions())

    assert bundle.mode == "connect" and set(bundle.files) == {bundle.test_path, "conftest.py", "requirements.txt", "README.md"}
    for path, text in bundle.files.items():
        if path.endswith(".py"):
            compile(text, path, "exec")
    conftest = bundle.files["conftest.py"]
    assert "connect_over_cdp(cdp_url)" in conftest and "_connect(playwright, backend, session.cdp_url)" in conftest and "use_environment=False" in conftest and "router.close()" in conftest
    assert BACKEND_ENV in conftest and KEY_ENV in conftest
    assert f"webrouter>={WEBROUTER_MIN_VERSION}" in bundle.files["requirements.txt"]
    assert "Chromium only" in bundle.files["README.md"] and "depends on the backend" in bundle.files["README.md"]


@pytest.mark.parametrize("browser", ["edge", "firefox", "webkit"])
def test_webrouter_runs_chromium_only(browser: str) -> None:
    with pytest.raises(ExportError, match="Chromium"):
        web_bundle(web_result(), "webrouter", WebOptions(browser))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("options", "named"),
    [
        (BrowserOptions(proxy=ProxySettings(server="http://proxy.test:3128")), "proxy"),
        (BrowserOptions(args=["--lang=de"]), "args"),
        (BrowserOptions(launch_extra={"timeout": 60000}), "timeout"),
    ],
)
def test_launch_options_webrouter_cannot_take_are_refused_not_dropped(options: BrowserOptions, named: str) -> None:
    run = web_result()
    assert run.automation is not None
    run = run.model_copy(update={"automation": run.automation.model_copy(update={"browser_options": options})})

    with pytest.raises(ExportError, match=f"launch options \\({named}\\)"):
        web_bundle(run, "webrouter", WebOptions())


def _conftest_module(monkeypatch: pytest.MonkeyPatch, web_router: Any) -> dict[str, Any]:
    monkeypatch.setitem(sys.modules, "web_router", web_router)
    namespace: dict[str, Any] = {"__name__": "webrouter_conftest"}
    exec(compile(connect_conftest("webrouter", WebOptions(), NAMES, "build"), "conftest.py", "exec"), namespace)  # noqa: S102 - the generated file
    return namespace


def test_the_conftest_names_the_extra_when_webrouter_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    conftest = _conftest_module(monkeypatch, None)  # None in sys.modules makes the import fail

    with pytest.raises(RuntimeError, match=r"pip install 'testzeus-hercules\[webrouter\]'"):
        conftest["_router"]()


def test_the_conftest_takes_the_key_from_its_own_variable_only(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, Any]] = []
    fake = types.ModuleType("web_router")
    fake.WebRouter = lambda **kwargs: built.append(kwargs) or "router"  # type: ignore[attr-defined]
    conftest = _conftest_module(monkeypatch, fake)
    monkeypatch.setenv("STEEL_API_KEY", "another-key")

    monkeypatch.setenv(BACKEND_ENV, "steel")
    monkeypatch.setenv(KEY_ENV, KEY)
    assert conftest["_router"]() == ("steel", "router")
    monkeypatch.setenv(BACKEND_ENV, "local")
    monkeypatch.setenv("CHROME_PATH", "/opt/chromium")
    assert conftest["_router"]() == ("local", "router")

    assert built == [
        {"provider_config": {"steel": {"api_key": KEY}}, "use_environment": False},
        {"provider_config": {"local": {"executable_path": "/opt/chromium"}}, "use_environment": False},
    ]


@pytest.mark.parametrize("backend", WEBROUTER_BACKENDS)
def test_every_session_is_opened_with_the_time_limit_its_backend_takes(monkeypatch: pytest.MonkeyPatch, backend: str) -> None:
    opened: list[dict[str, Any]] = []
    conftest = _conftest_module(monkeypatch, types.ModuleType("web_router"))
    router = types.SimpleNamespace(open_browser=lambda **kwargs: opened.append(kwargs))

    conftest["_open"](router, backend)

    limit = "idle_timeout" if backend == "kernel" else "timeout"
    assert opened == [{"provider": backend, limit: WEBROUTER_SESSION_TIMEOUT_S}]


@pytest.mark.parametrize("backend", [name for name in WEBROUTER_BACKENDS if name != "local"])
def test_the_installed_webrouter_takes_what_the_conftest_asks_each_backend_for(monkeypatch: pytest.MonkeyPatch, backend: str) -> None:
    """The real WebRouter, stopped at the first request: an option the backend does not take is refused before that."""
    sent: list[httpx.Request] = []

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ConnectError("no network in this test")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    conftest = _conftest_module(monkeypatch, importlib.import_module("web_router"))
    monkeypatch.setenv(BACKEND_ENV, backend)
    monkeypatch.setenv(KEY_ENV, KEY)
    name, router = conftest["_router"]()

    with pytest.raises(RuntimeError, match="no network in this test"):
        conftest["_open"](router, name)

    assert sent, "WebRouter refused the options before it sent anything"
    if backend == "kernel":
        assert json.loads(sent[0].content)["timeout_seconds"] == WEBROUTER_SESSION_TIMEOUT_S


def test_a_failed_cdp_connection_names_no_address(monkeypatch: pytest.MonkeyPatch) -> None:
    conftest = _conftest_module(monkeypatch, types.ModuleType("web_router"))
    token_url = "wss://cdp.backend.test/session?token=tok-SESSION-SECRET"

    class Chromium:
        def connect_over_cdp(self, url: str) -> None:
            raise RuntimeError(f"BrowserType.connect_over_cdp: connect ECONNREFUSED {url}\nCall log:\n  - <ws connecting> {url}")

    with pytest.raises(RuntimeError) as raised:
        conftest["_connect"](types.SimpleNamespace(chromium=Chromium()), "steel", token_url)

    assert "tok-SESSION-SECRET" not in str(raised.value) and "browser over CDP" in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__, "the original error, which names the address, is not chained"


FAKE_WEB_ROUTER = """
class _Session:
    cdp_url = "ws://127.0.0.1:9/devtools/browser?token=tok-SESSION-SECRET"
    live_view_url = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class WebRouter:
    def __init__(self, **kwargs):
        pass

    def open_browser(self, **kwargs):
        return _Session()

    def close(self):
        pass
"""


@pytest.mark.skipif(sys.platform == "win32", reason="nothing listens on port 9 on the test machines, POSIX only")
def test_pytest_output_never_shows_a_sessions_cdp_address(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    (project / "web_router").mkdir()
    (project / "web_router" / "__init__.py").write_text(FAKE_WEB_ROUTER, encoding="utf-8")
    (project / "conftest.py").write_text(connect_conftest("webrouter", WebOptions(), NAMES, "hercules-e2e"), encoding="utf-8")
    (project / "tests" / "test_e2e.py").write_text("def test_opens(page):\n    pass\n", encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path), BACKEND_ENV: "steel", KEY_ENV: KEY, "PYTHONDONTWRITEBYTECODE": "1"}

    finished = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=long", "tests"], cwd=project, env=env, capture_output=True, text=True, timeout=120)
    output = finished.stdout + finished.stderr

    assert finished.returncode != 0 and "browser over CDP" in output, output[-3000:]
    assert "tok-SESSION-SECRET" not in output


# --------------------------------------------------------------------------- the runner


def test_only_the_key_is_masked_in_a_webrouter_runs_output() -> None:
    masks = runner_module._masks(CloudCredentials("webrouter", BACKEND_ENV, KEY_ENV, "env", "steel", KEY))

    assert KEY in masks and "steel" not in masks


def test_a_run_needs_the_webrouter_extra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module.importlib.util, "find_spec", lambda name, *args: None)
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, {BACKEND_ENV: "local"}, settings.project_dir)

    with pytest.raises(CloudRunError, match=r"testzeus-hercules\[webrouter\]"):
        runs.prepare(web_result(), "webrouter", WebOptions(), MobileOptions())


def test_a_run_records_the_os_its_browser_really_runs_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    env = {item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env}
    settings = _settings(tmp_path)

    def recorded(backend: dict[str, str], os_name: str) -> Any:
        runs = CloudRuns(tmp_path / "cloud-runs", settings, {**env, **backend}, settings.project_dir)
        return runs.prepare(web_result(), "webrouter", WebOptions("chromium", os_name), MobileOptions())[0].options["os"]  # type: ignore[arg-type]

    host = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    assert recorded({BACKEND_ENV: "local"}, "windows") == host, "the local backend runs this machine's Chromium, whatever --os says"
    assert recorded({BACKEND_ENV: "steel", KEY_ENV: KEY}, "macos") is None, "a cloud backend picks its own OS"


def test_the_local_backend_runs_under_the_local_egress_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    env = {item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env}
    settings = _settings(tmp_path)
    (settings.project_dir / ".hercules").mkdir(exist_ok=True)
    (settings.project_dir / ".hercules" / "config.yaml").write_text("egress:\n  policy: local\n", encoding="utf-8")
    settings = _settings(tmp_path)
    assert settings.egress.policy == "local"

    def prepare(backend: dict[str, str]) -> Any:
        return CloudRuns(tmp_path / "cloud-runs", settings, {**env, **backend}, settings.project_dir).prepare(web_result(), "webrouter", WebOptions(), MobileOptions())

    assert prepare({BACKEND_ENV: "local"})[0].cloud == "webrouter", "a Chromium on this machine sends nothing to a cloud"
    with pytest.raises(CloudRunError, match="egress policy 'local' forbids"):
        prepare({BACKEND_ENV: "steel", KEY_ENV: KEY})


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script stands in for Python")
@pytest.mark.parametrize(("backend", "kept"), [({BACKEND_ENV: "local"}, True), ({BACKEND_ENV: "steel", KEY_ENV: KEY}, False)])
def test_the_local_backend_keeps_what_a_browser_here_needs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: dict[str, str], kept: bool) -> None:
    seen = tmp_path / "env"
    script = tmp_path / "python"
    script.write_text(f"#!/bin/sh\n/usr/bin/env > {seen}\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    env = {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/opt/chromium/lib", "CHROME_PATH": "/opt/chromium/chrome", **backend}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    async def go() -> None:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                return

    asyncio.run(go())
    passed = seen.read_text()
    assert ("LD_LIBRARY_PATH=/opt/chromium/lib" in passed) is kept
    assert ("CHROME_PATH=/opt/chromium/chrome" in passed) is kept


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_run_past_its_time_limit_is_asked_to_stop_before_it_is_killed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = tmp_path / "stopped"
    script = tmp_path / "python"
    script.write_text(f"#!/bin/sh\ntrap 'echo teardown > {stopped}; exit 143' TERM\necho started\n/bin/sleep 30 &\nwait\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module, "RUN_TIMEOUT_S", 1)
    env = {"PATH": "/usr/bin:/bin", BACKEND_ENV: "local"}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    async def go() -> Any:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                break
        return runs.get(record.id)

    record = asyncio.run(go())

    assert record is not None and record.status == "failed"
    assert stopped.read_text().strip() == "teardown", "the test gets SIGTERM first, so its fixtures can release the session"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_run_past_its_time_limit_fails_even_if_it_exits_cleanly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "python"
    script.write_text("#!/bin/sh\ntrap 'exit 0' TERM\necho started\n/bin/sleep 30 &\nwait\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module, "RUN_TIMEOUT_S", 1)
    env = {"PATH": "/usr/bin:/bin", BACKEND_ENV: "local"}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    async def go() -> Any:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                break
        return runs.get(record.id)

    record = asyncio.run(go())

    assert record is not None and record.status == "failed", "the run did not finish in time, whatever its exit code"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_stopped_runs_output_is_read_while_its_teardown_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    released = tmp_path / "released"
    script = tmp_path / "python"
    # On SIGTERM the test's teardown prints 4 MB before it releases its session: far more than a pipe holds.
    script.write_text(
        f"#!/bin/sh\ntrap '/usr/bin/yes teardown | /usr/bin/head -c 4194304; echo done > {released}; exit 143' TERM\necho started\n/bin/sleep 30 &\nwait\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module, "RUN_TIMEOUT_S", 1)
    env = {"PATH": "/usr/bin:/bin", BACKEND_ENV: "local"}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    async def go() -> None:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        for _ in range(300):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                return

    asyncio.run(go())

    assert released.exists(), "the teardown blocked on a full pipe and was killed before it released the session"


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script stands in for the test")
def test_no_test_starts_when_its_log_cannot_be_written(tmp_path: Path) -> None:
    started = tmp_path / "started"
    script = tmp_path / "test.sh"
    script.write_text(f"#!/bin/sh\necho $$ > {started}\n/bin/sleep 30\n", encoding="utf-8")
    script.chmod(0o755)
    unwritable = tmp_path / "output.log"
    unwritable.mkdir()  # a folder where the log should be: opening it fails
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, {}, settings.project_dir)

    with pytest.raises(OSError):
        asyncio.run(runs._execute("r1", [str(script)], tmp_path, {"PATH": "/usr/bin:/bin"}, unwritable, []))

    time.sleep(0.3)
    assert not started.exists(), "the test started although its run could not be tracked"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_a_stopped_run_leaves_no_process_that_ignored_sigterm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pid_file = tmp_path / "helper.pid"
    script = tmp_path / "python"
    # The test ends on SIGTERM, but a helper it started ignores SIGTERM and would outlive the run.
    script.write_text(
        f"#!/bin/sh\n(trap '' TERM; echo $$ > /dev/null; exec /bin/sh -c 'echo $$ > {pid_file}; trap \"\" TERM; while :; do /bin/sleep 1; done') &\n"
        "trap 'exit 143' TERM\necho started\n/bin/sleep 30 &\nwait\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module, "RUN_TIMEOUT_S", 1)
    env = {"PATH": "/usr/bin:/bin", BACKEND_ENV: "local"}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    async def go() -> None:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        for _ in range(300):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                return

    asyncio.run(go())
    helper = int(pid_file.read_text().strip())
    for _ in range(40):
        try:
            os.kill(helper, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(helper, signal.SIGKILL)
    pytest.fail("a process of the stopped run that ignored SIGTERM was left running")


# --------------------------------------------------------------------------- end to end, offline: the local backend

PASSING_THEN_FAILING = """
import os
from pathlib import Path


def test_fails_in_the_webrouter_browser(page):
    page.goto("data:text/html,<h1>offline</h1>")
    Path(os.environ["MARK_DIR"], "opened").write_text(page.inner_text("h1"))
    assert page.inner_text("h1") == "something else"
"""

STOPPED_MID_TEST = """
import os
import time
from pathlib import Path


def test_is_stopped_mid_test(page):
    page.goto("data:text/html,<h1>offline</h1>")
    Path(os.environ["MARK_DIR"], "opened").write_text(page.inner_text("h1"))
    time.sleep(60)
"""


# Counts the session's browser folders when pytest's session ends: after fixture teardown, before the interpreter's
# exit handlers run, so a release that only happened at exit would not count.
RECORD_AT_SESSION_END = """
import os
from pathlib import Path

import pytest


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    left = [path.name for path in Path(os.environ["TMPDIR"]).iterdir() if path.name.startswith("web-router-local-")]
    Path(os.environ["MARK_DIR"], "left-at-session-end").write_text(str(len(left)))
"""


@pytest.fixture
def short_temp() -> Any:
    # Chromium puts its singleton socket under TMPDIR, and a Unix socket path holds about 107 bytes: under pytest's
    # long tmp_path the browser aborts on Linux before DevTools listens. So the browser gets a short TMPDIR of its own.
    temp = Path(tempfile.mkdtemp(prefix="wr-", dir="/tmp"))
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


def _local_project(tmp_path: Path, temp: Path, test_code: str) -> tuple[Path, dict[str, str], Path, Path]:
    project, marks = tmp_path / "project", tmp_path / "marks"
    for folder in (project / "tests", marks, tmp_path / "home"):
        folder.mkdir(parents=True)
    (project / "conftest.py").write_text(connect_conftest("webrouter", WebOptions(), NAMES, "hercules-e2e"), encoding="utf-8")
    (project / "tests" / "test_e2e.py").write_text(test_code, encoding="utf-8")
    (project / "tests" / "conftest.py").write_text(RECORD_AT_SESSION_END, encoding="utf-8")
    # No keys at all: an empty home, the local backend, and Playwright's Chromium.
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(temp),
        BACKEND_ENV: "local",
        "CHROME_PATH": require_chromium(),
        "MARK_DIR": str(marks),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return project, env, temp, marks


def _command() -> list[str]:
    return [sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", "tests"]


def _assert_released(temp: Path, marks: Path) -> None:
    assert (marks / "left-at-session-end").read_text() == "0", "the session was not released by the time pytest's session ended"
    leftovers = sorted(path.name for path in temp.iterdir() if path.name.startswith("web-router-local-"))
    assert leftovers == [], "the WebRouter session's browser folder outlived the test run"
    processes = subprocess.run(["ps", "-A", "-ww", "-o", "args="], capture_output=True, text=True, check=True).stdout
    assert str(temp) not in processes, "the WebRouter session's browser outlived the test run"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals and process listing")
def test_a_failing_test_releases_its_webrouter_session(tmp_path: Path, short_temp: Path) -> None:
    project, env, temp, marks = _local_project(tmp_path, short_temp, PASSING_THEN_FAILING)

    finished = subprocess.run(_command(), cwd=project, env=env, capture_output=True, text=True, timeout=180)

    assert finished.returncode == 1, finished.stdout + finished.stderr
    assert (marks / "opened").read_text() == "offline", "the test ran in the WebRouter browser"
    assert "1 failed" in finished.stdout
    _assert_released(temp, marks)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals and process listing")
def test_a_stopped_test_releases_its_webrouter_session(tmp_path: Path, short_temp: Path) -> None:
    project, env, temp, marks = _local_project(tmp_path, short_temp, STOPPED_MID_TEST)
    process = subprocess.Popen(_command(), cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        deadline = time.monotonic() + 120
        while not (marks / "opened").exists():
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail("the test never opened its page: " + (process.stdout.read() if process.stdout else ""))
            time.sleep(0.1)
        # SIGTERM is what the Hercules runner sends first. Only pytest gets it here, so the browser stops because the
        # session is released, not because the signal reached it too.
        os.kill(process.pid, signal.SIGTERM)
        output, _ = process.communicate(timeout=60)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()

    assert process.returncode != 0 and "KeyboardInterrupt" in output, output
    _assert_released(temp, marks)


# --------------------------------------------------------------------------- hardening from the 2.1.0 release review


def _start_and_wait(runs: CloudRuns, cancel_after: float | None = None) -> Any:
    async def go() -> Any:
        record = runs.start(web_result(), "webrouter", WebOptions(), MobileOptions())
        if cancel_after is not None:
            await asyncio.sleep(cancel_after)
            await runs.cancel(record.id)
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not runs.is_active(record.id):
                break
        return record

    return asyncio.run(go())


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_cancelled_run_whose_teardown_hangs_is_killed_after_the_grace_period(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pid_file = tmp_path / "test.pid"
    script = tmp_path / "python"
    # A teardown that never returns (the backend does not answer the release): the test ignores SIGTERM.
    script.write_text(f"#!/bin/sh\necho $$ > {pid_file}\ntrap '' TERM\nwhile :; do /bin/sleep 0.1; done\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    monkeypatch.setattr(runner_module, "STOP_GRACE_S", 0.3)
    env = {"PATH": "/usr/bin:/bin", BACKEND_ENV: "local"}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    record = _start_and_wait(runs, cancel_after=0.5)

    test = int(pid_file.read_text().strip())
    for _ in range(40):
        try:
            os.kill(test, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(test, signal.SIGKILL)
        pytest.fail("a cancelled run whose teardown hung kept running past the grace period")
    final = runs.get(record.id)
    assert final is not None and final.status == "cancelled"


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script stands in for Python")
@pytest.mark.parametrize(("backend", "kept"), [({BACKEND_ENV: "local"}, False), ({BACKEND_ENV: "steel", KEY_ENV: KEY}, True)])
def test_the_local_backend_never_gets_the_playwright_server_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: dict[str, str], kept: bool) -> None:
    seen = tmp_path / "env"
    script = tmp_path / "python"
    script.write_text(f"#!/bin/sh\n/usr/bin/env > {seen}\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(runner_module.sys, "executable", str(script))
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    env = {"PATH": "/usr/bin:/bin", "HERCULES_CLOUD_WS_ENDPOINT": "ws://elsewhere.test:3000/", **backend}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    _start_and_wait(runs)

    assert ("HERCULES_CLOUD_WS_ENDPOINT=ws://elsewhere.test:3000/" in seen.read_text()) is kept


@pytest.mark.parametrize(
    ("printed", "kept"),
    [
        ("https://live.backend.test/sessions/abc", "https://live.backend.test/sessions/abc"),
        ("http://127.0.0.1:8080/farm/run/1", "http://127.0.0.1:8080/farm/run/1"),
        ("javascript:alert(document.cookie)", None),
        ("data:text/html,<script>1</script>", None),
        ("https://user:pass@live.backend.test/s", None),
        ("wss://cdp.backend.test/session?token=x", None),
        ("https://", None),
    ],
)
def test_only_a_plain_web_link_is_kept_as_a_session_link(printed: str, kept: str | None) -> None:
    assert runner_module._session_url(f"{runner_module.SESSION_MARKER}{printed}\n") == kept


def test_a_backend_that_is_not_a_webrouter_browser_backend_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "requirements", lambda kind, mode: None)
    env = {BACKEND_ENV: "auto", KEY_ENV: KEY}
    env.update({item.name: "value" for item in web_bundle(web_result(), "webrouter", WebOptions()).env})
    settings = _settings(tmp_path)
    runs = CloudRuns(tmp_path / "cloud-runs", settings, env, settings.project_dir)

    with pytest.raises(CloudRunError, match="must name a WebRouter browser backend"):
        runs.prepare(web_result(), "webrouter", WebOptions(), MobileOptions())


def test_the_conftest_hands_the_key_only_to_a_known_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("web_router")
    fake.WebRouter = lambda **kwargs: pytest.fail("a router was built for an unknown backend")  # type: ignore[attr-defined]
    conftest = _conftest_module(monkeypatch, fake)
    monkeypatch.setenv(BACKEND_ENV, "auto")
    monkeypatch.setenv(KEY_ENV, KEY)

    with pytest.raises(RuntimeError, match="must be one of"):
        conftest["_router"]()


def test_a_session_that_fails_to_open_names_no_address(monkeypatch: pytest.MonkeyPatch) -> None:
    conftest = _conftest_module(monkeypatch, types.ModuleType("web_router"))

    class Router:
        def open_browser(self, **kwargs: Any) -> None:
            raise RuntimeError("POST https://api.backend.test/v1/sessions?apiKey=k-SECRET failed: 402\nbody: {connectUrl: wss://x?signingKey=SIGN}")

    with pytest.raises(RuntimeError) as raised:
        conftest["_open"](Router(), "browserbase")

    assert "k-SECRET" not in str(raised.value) and "SIGN" not in str(raised.value) and "could not open a browserbase browser session" in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_the_exported_requirements_cap_webrouter_at_the_reviewed_release() -> None:
    from testzeus_hercules.clouds.bundle import WEBROUTER_BELOW_VERSION

    requirements = web_bundle(web_result(), "webrouter", WebOptions()).files["requirements.txt"]

    assert f"webrouter>={WEBROUTER_MIN_VERSION},<{WEBROUTER_BELOW_VERSION}\n" in requirements
    extra = next(
        item
        for item in __import__("tomllib").loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())["project"]["optional-dependencies"]["webrouter"]
        if item.startswith("webrouter")
    )
    assert extra == f"webrouter>={WEBROUTER_MIN_VERSION},<{WEBROUTER_BELOW_VERSION}"
    assert "webrouter" not in web_bundle(web_result(), "browserstack", WebOptions()).files["requirements.txt"]
