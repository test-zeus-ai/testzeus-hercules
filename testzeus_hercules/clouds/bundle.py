"""A ready-to-run test project for one cloud, made from a passed run's export.

Web runs on Hearth, BrowserStack and TestMu AI (``connect``): the pytest-playwright export, a ``conftest.py`` whose
``browser`` fixture connects to the cloud's browser over a WebSocket and marks the session passed or failed,
``requirements.txt``, the cloud's own runner config for CI (``browserstack.yml`` for the BrowserStack SDK,
``hyperexecute.yaml`` for TestMu HyperExecute; Hearth needs none: the conftest is the whole integration) and a README.
A Hearth conftest connects to ``<HEARTH_URL>/playwright/<engine>`` with the key as a bearer header (and ``?pool=`` when
``HEARTH_POOL`` is set).

Web runs on WebRouter (``connect``) use the same project with a ``browser`` fixture that opens a session on the WebRouter
backend in ``WEBROUTER_BROWSER`` (``local`` launches a Chromium on this machine, with no key) and connects to it over
CDP. The session is released when the test run ends, passed, failed or stopped (the runner's SIGTERM ends the run as an
interrupt, so the fixture's teardown still runs). WebRouter runs Chromium only.

Web runs on Sauce Labs (``saucectl``): the Playwright Test (TypeScript) export, ``package.json``,
``playwright.config.ts``, ``.sauce/config.yml`` and a README; ``saucectl run`` uploads the project and runs it
in Sauce's cloud.

Native app runs: the Appium export for the chosen cloud, ``requirements.txt`` and a README.

Credentials are never written into any file: every file reads them from environment variables.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field, replace
from importlib import metadata
from pathlib import Path
from typing import Literal

from testzeus_hercules.cases.browser_options import BrowserOptions, engine_of
from testzeus_hercules.cases.models import RunResult
from testzeus_hercules.clouds.credentials import HEARTH_POOL_ENV
from testzeus_hercules.clouds.registry import WEBROUTER_BACKENDS, CloudId, cloud_info
from testzeus_hercules.export import export_run
from testzeus_hercules.export.common import EnvVar, ExportError, ExportResult, safe_id, uploads_download

Browser = Literal["chrome", "edge", "chromium", "firefox", "webkit"]
OsName = Literal["windows", "macos"]
BROWSERS: tuple[Browser, ...] = ("chrome", "edge", "chromium", "firefox", "webkit")
# The cloud browser for a run's own browser (a Chromium run defaults to Chrome, as before).
_FOR_RUN: dict[str, Browser] = {"chromium": "chrome", "chrome": "chrome", "msedge": "edge", "firefox": "firefox", "webkit": "webkit"}
# The Playwright browser type that drives each cloud browser.
ENGINES: dict[str, str] = {"chrome": "chromium", "edge": "chromium", "chromium": "chromium", "firefox": "firefox", "webkit": "webkit"}
OS_NAMES: tuple[OsName, ...] = ("windows", "macos")
# Read by the connect conftest; "0" leaves the browser to pytest-playwright (under the BrowserStack SDK or HyperExecute).
CONNECT_ENV = "HERCULES_CLOUD_CONNECT"
BROWSER_ENV = "HERCULES_CLOUD_BROWSER"
OS_ENV = "HERCULES_CLOUD_OS"
BUILD_ENV = "HERCULES_CLOUD_BUILD"
# A Playwright server to connect to instead of the cloud's (a self-hosted grid, or a local server in tests).
WS_ENDPOINT_ENV = "HERCULES_CLOUD_WS_ENDPOINT"
# The connect conftest prints this marker with the cloud's session link, for the Hercules runner to pick up.
SESSION_MARKER = "HERCULES_CLOUD_SESSION_URL="
# The oldest WebRouter the WebRouter conftest works with.
WEBROUTER_MIN_VERSION = "0.17"
# The newest WebRouter minor release that was reviewed: a later one is opted into by raising this, never picked up silently.
WEBROUTER_BELOW_VERSION = "0.21"
# The longest a WebRouter backend keeps a session: the runner's own limit for a cloud run (30 minutes), so a session
# the test could not release (the process was killed) still ends on its own. On Kernel it starts when the last
# client disconnects: WebRouter takes only an idle limit there.
WEBROUTER_SESSION_TIMEOUT_S = 30 * 60

_BROWSERSTACK_BROWSER = {"chrome": "chrome", "edge": "edge", "chromium": "playwright-chromium", "firefox": "playwright-firefox", "webkit": "playwright-webkit"}
_BROWSERSTACK_OS = {"windows": ("Windows", "11"), "macos": ("OS X", "Sonoma")}
_TESTMU_BROWSER = {"chrome": "Chrome", "edge": "MicrosoftEdge", "chromium": "pw-chromium", "firefox": "pw-firefox", "webkit": "pw-webkit"}
_TESTMU_OS = {"windows": "Windows 11", "macos": "MacOS Sonoma"}
_SAUCE_OS = {"windows": "Windows 11", "macos": "macOS 13"}


@dataclass(frozen=True)
class WebOptions:
    browser: Browser | None = None  # None: the run's own browser (Chrome for a Chromium run)
    os: OsName = "windows"

    def for_run(self, result: RunResult) -> WebOptions:
        """These options with the browser filled in from the run, checked against the browser the run used."""
        spec = result.automation
        used = (spec.browser_name if spec is not None else None) or "chromium"
        browser = self.browser or _FOR_RUN.get(used, "chrome")
        engine = engine_of(used)
        if engine != "chromium" and ENGINES[browser] != engine:
            raise ExportError(f"run {result.run_id} ran in {engine.capitalize()}: run it on the cloud in {engine} (its test sets {engine} options), not {browser}")
        if engine == "chromium" and ENGINES[browser] != "chromium":
            raise ExportError(f"run {result.run_id} ran in Chromium ({used}): choose chrome, edge or chromium on the cloud, or run the case in {browser} first")
        return WebOptions(browser, self.os)


@dataclass(frozen=True)
class MobileOptions:
    device: str | None = None
    platform_version: str | None = None


@dataclass(frozen=True)
class Bundle:
    """The project's files (path -> text), how the Hercules runner starts it, and what it needs from the environment."""

    cloud: CloudId
    kind: Literal["web", "mobile"]
    mode: Literal["connect", "saucectl", "appium"]
    files: dict[str, str | bytes]
    export: ExportResult
    test_path: str
    env: tuple[EnvVar, ...] = field(default_factory=tuple)
    web: WebOptions | None = None  # a web project's browser and OS, with the browser filled in from the run

    def zip_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, text in sorted(self.files.items()):
                archive.writestr(path, text)
        return buffer.getvalue()


def playwright_version() -> str:
    try:
        return metadata.version("playwright")
    except metadata.PackageNotFoundError:
        return "1.49.0"


def build_label(result: RunResult) -> str:
    return f"hercules-{safe_id(result.case_id)}"


def credential_env(cloud: CloudId) -> tuple[str, str]:
    """The default variables holding the cloud's user name and access key (``mobile.<cloud>`` in the settings)."""
    from testzeus_hercules.kernel.settings import MobileSettings

    config = getattr(MobileSettings(), cloud)
    return config.username_env, config.access_key_env


def _webrouter_lost_launch_options(options: BrowserOptions | None) -> list[str]:
    """The run's browser launch options a WebRouter session cannot take (it opens the browser itself)."""
    if options is None:
        return []
    lost = [name for name, value in (("proxy", options.proxy), ("args", options.args), ("firefox_user_prefs", options.firefox_user_prefs)) if value]
    return lost + sorted(options.launch_extra)


def web_bundle(
    result: RunResult,
    cloud: CloudId,
    options: WebOptions,
    *,
    credentials: tuple[str, str] | None = None,
    allow_failed: bool = False,
    sauce_region: str = "us-west-1",
    project_dir: Path | None = None,
) -> Bundle:
    """The web project for ``cloud``. ``credentials``: the names of the variables holding the user name and key;
    ``project_dir``: where the run's auth state file (``browser_options.storage_state``) is, to put it in the project."""
    if result.automation is not None and result.automation.app is not None:
        raise ExportError(f"run {result.run_id} tested a native app: run it on a cloud as a native app test, not in a cloud browser")
    options = options.for_run(result)
    if cloud == "hearth" and options.browser == "edge":
        raise ExportError("Hearth runs Playwright in Chromium, Firefox or WebKit, not Edge; choose chrome (the same Chromium), chromium, firefox or webkit")
    if cloud == "webrouter" and options.browser not in ("chrome", "chromium"):
        raise ExportError(f"WebRouter runs Chromium only, not {options.browser}; choose chrome or chromium (the same Chromium)")
    if cloud == "webrouter" and result.automation is not None and (lost := _webrouter_lost_launch_options(result.automation.browser_options)):
        raise ExportError(
            f"WebRouter opens its own browser, so the run's launch options ({', '.join(lost)}) cannot be passed on; " "run it without them, or on a cloud that launches the browser itself"
        )
    names = credentials or credential_env(cloud)
    auth = {**_auth_files(result, project_dir), **_upload_files(result, project_dir)}
    if cloud_info(cloud).web_mode == "saucectl":
        if options.browser == "edge":
            raise ExportError("Sauce Labs runs Playwright tests in Chromium, Chrome, Firefox or WebKit, not Edge; choose chrome or chromium")
        exported = export_run(result, "playwright-ts", allow_failed=allow_failed, target_dir="tests")
        bundle = _sauce_bundle(result, exported, options, names, sauce_region)
        return replace(bundle, files={**bundle.files, **auth}, web=options)
    exported = export_run(result, "playwright-py", allow_failed=allow_failed, target_dir="tests")
    files = {
        **auth,
        exported.filename: exported.code,
        "conftest.py": connect_conftest(cloud, options, names, build_label(result)),
        "requirements.txt": f"pytest>=8\npytest-playwright>=0.5\nplaywright=={playwright_version()}\n"
        + (f"webrouter>={WEBROUTER_MIN_VERSION},<{WEBROUTER_BELOW_VERSION}\n" if cloud == "webrouter" else ""),
    }
    if cloud == "browserstack":
        files["browserstack.yml"] = _browserstack_yml(options, names, build_label(result))
    elif cloud == "testmu":
        files["hyperexecute.yaml"] = _hyperexecute_yaml(options, names, build_label(result))
    files["README.md"] = _web_readme(cloud, exported, names) + (_AUTH_NOTE if auth else "")
    return Bundle(cloud, "web", "connect", files, exported, exported.filename, exported.env, web=options)


_AUTH_NOTE = "\n## Signed-in state\n\nThe project holds the auth state file the run started with (cookies and local storage): keep it private, and refresh it when the session expires.\n"


def _auth_files(result: RunResult, project_dir: Path | None) -> dict[str, str]:
    """The run's auth state file, at the same path in the cloud project as in this one."""
    spec = result.automation
    state = spec.browser_options.storage_state if spec is not None and spec.browser_options is not None else None
    if state is None:
        return {}
    if project_dir is None:
        raise ExportError(f"run {result.run_id} starts signed in ({state}): the cloud project needs that file; build it from the project folder")
    root = project_dir.resolve()
    path = (root / state).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ExportError(f"the run's auth state file {state} is not in the project any more; save it again before running on a cloud")
    return {state: path.read_text(encoding="utf-8")}


def _upload_files(result: RunResult, project_dir: Path | None) -> dict[str, str | bytes]:
    """The files the run's upload steps attached, at the same paths in the cloud project as in this one."""
    spec = result.automation
    wanted = sorted({path for step in (spec.steps if spec is not None else []) for action in step.actions if action.kind == "upload" and not uploads_download(action) for path in action.files or []})
    if not wanted:
        return {}
    if project_dir is None:
        raise ExportError(f"run {result.run_id} uploads {', '.join(wanted)}: the cloud project needs those files; build it from the project folder")
    root = project_dir.resolve()
    found: dict[str, str | bytes] = {}
    for relative in wanted:
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ExportError(f"the file {relative} that the run uploaded is not in the project any more; add it again before running on a cloud")
        found[relative] = path.read_bytes()
    return found


def connect_conftest(cloud: CloudId, options: WebOptions, names: tuple[str, str], build: str) -> str:
    """A conftest.py that runs this folder's Playwright tests in the cloud's browser."""
    name = cloud_info(cloud).name
    user, key = names
    if cloud == "webrouter":
        needs = f"""Needs {user} in the environment: the WebRouter browser backend (local, steel, browserbase, hyperbrowser, anchor or
kernel; default local, a Chromium on this machine), and {key}, that backend's key (not for local). WebRouter
runs Chromium only. The session is released when the tests end, pass, fail or are stopped. Set {CONNECT_ENV}=0
to use a browser pytest-playwright launches, or {WS_ENDPOINT_ENV} to the address of a Playwright server."""
    else:
        needs = f"""Needs {user} and {key} in the environment{" (the farm's address and the team's key; HEARTH_POOL names a pool)" if cloud == "hearth" else ""}. Choose the browser and OS with {BROWSER_ENV}
(chrome, edge, chromium, firefox or webkit) and {OS_ENV} (windows or macos). Set {CONNECT_ENV}=0 to use a local browser
(or the one a cloud runner such as the BrowserStack SDK or HyperExecute provides), or {WS_ENDPOINT_ENV}
to the address of another Playwright server."""
    header = f'''"""Runs this folder's Playwright tests in a {name} browser.

{needs}
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from importlib.metadata import version

import pytest

BROWSER = os.environ.get("{BROWSER_ENV}", "{options.browser or "chrome"}")
ENGINE = {ENGINES!r}.get(BROWSER, "chromium")
OS_NAME = os.environ.get("{OS_ENV}", "{options.os}")
BUILD = os.environ.get("{BUILD_ENV}", "{build}")
CONNECT = os.environ.get("{CONNECT_ENV}", "1") != "0"
WS_ENDPOINT = os.environ.get("{WS_ENDPOINT_ENV}")
'''
    if cloud == "hearth":
        endpoint = f"""

def _endpoint(name: str) -> str:
    farm = os.environ["{user}"].strip().rstrip("/")
    query = {{"pool": os.environ["{HEARTH_POOL_ENV}"]}} if os.environ.get("{HEARTH_POOL_ENV}") else {{}}
    return re.sub(r"^http", "ws", farm, count=1) + "/playwright/" + ENGINE + ("?" + urllib.parse.urlencode(query) if query else "")


def _connect_options() -> dict:
    # x-hearth-name names the session after the case, so the farm lists it, and this test finds it, by that name.
    return {{"headers": {{"Authorization": "Bearer " + os.environ["{key}"], "x-hearth-name": BUILD}}}}


def _session_link() -> str:
    # The farm's page for this session (found by its name, newest first), else the farm's own page.
    farm = os.environ["{user}"].strip().rstrip("/")
    try:
        request = urllib.request.Request(farm + "/api/sessions?limit=1&name=" + urllib.parse.quote(BUILD), headers={{"Authorization": "Bearer " + os.environ["{key}"]}})
        with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310 - the farm's own address
            found = json.load(answer)
        return farm + "/sessions/" + urllib.parse.quote(found[0]["id"]) if found else farm + "/"
    except Exception:  # the link is a convenience; never fail the test for it
        return farm + "/"


def _status_script(passed: bool, reason: str) -> str:
    return ""


# A Hearth session needs no status call: it ends done when the browser closes, and its page is the farm's.
DETAILS_SCRIPT = ""
"""
    elif cloud == "browserstack":
        endpoint = f"""

def _endpoint(name: str) -> str:
    os_name, os_version = {_BROWSERSTACK_OS!r}[OS_NAME]
    caps = {{
        "browser": {_BROWSERSTACK_BROWSER!r}[BROWSER],
        "os": os_name,
        "os_version": os_version,
        "name": name,
        "build": BUILD,
        "project": "Hercules",
        "browserstack.username": os.environ["{user}"],
        "browserstack.accessKey": os.environ["{key}"],
        "client.playwrightVersion": version("playwright"),
    }}
    return "wss://cdp.browserstack.com/playwright?caps=" + urllib.parse.quote(json.dumps(caps))


def _status_script(passed: bool, reason: str) -> str:
    arguments = {{"status": "passed" if passed else "failed", "reason": reason[:250]}}
    return "browserstack_executor: " + json.dumps({{"action": "setSessionStatus", "arguments": arguments}})


DETAILS_SCRIPT = "browserstack_executor: " + json.dumps({{"action": "getSessionDetails"}})
"""
    elif cloud == "webrouter":
        endpoint = f"""
import signal

# WebRouter's backends run Chromium only.
ENGINE = "chromium"
BACKENDS = {WEBROUTER_BACKENDS!r}
# The longest the backend keeps the session, so one this test could not release (the process was killed) still ends.
SESSION_TIMEOUT_S = {WEBROUTER_SESSION_TIMEOUT_S}
# WebRouter takes only an idle limit for Kernel, and refuses `timeout`.
LIMIT_OPTION = {{"kernel": "idle_timeout"}}
WEBROUTER_MISSING = (
    "this project opens its browser through WebRouter, which is not installed: "
    "pip install -r requirements.txt, or pip install 'testzeus-hercules[webrouter]'"
)
# The session's watch-only page, when the backend has one (never its CDP or control address: those are credentials).
_LINK = ""


def _router():
    \"\"\"The backend named in {user} and a WebRouter that takes its key from {key} only, never from other variables.\"\"\"
    try:
        from web_router import WebRouter
    except ImportError:
        raise RuntimeError(WEBROUTER_MISSING) from None
    backend = os.environ.get("{user}", "").strip() or "local"
    if backend not in BACKENDS:
        # The key goes to the backend named here: never to one this project was not made for.
        raise RuntimeError(f"{user} must be one of {{', '.join(BACKENDS)}}, not {{backend!r}}")
    key = os.environ.get("{key}", "").strip()
    config = {{}}
    if backend == "local":
        if os.environ.get("CHROME_PATH"):
            config["local"] = {{"executable_path": os.environ["CHROME_PATH"]}}
    elif key:
        config[backend] = {{"api_key": key}}
    return backend, WebRouter(provider_config=config or None, use_environment=False)


def _interrupt(signum, frame):
    # The Hercules runner stops a test with SIGTERM: end it as an interrupt, so pytest still tears the session down.
    raise KeyboardInterrupt


# Any address in an error: a session's CDP address can carry its own token, which no log may keep.
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\\s<>]+")


def _connect(playwright, backend: str, cdp_url: str):
    __tracebackhide__ = True  # pytest prints a frame's arguments, and this one holds the address
    try:
        return playwright.chromium.connect_over_cdp(cdp_url)
    except Exception as error:
        first = (str(error).strip().splitlines() or [type(error).__name__])[0]
        # A new error without the original (from None): Playwright's own message and call log name the address.
        raise RuntimeError(f"could not connect to the {{backend}} session's browser over CDP: " + _ADDRESS.sub("<address>", first)) from None


def _open(router, backend: str):
    __tracebackhide__ = True  # as in _connect: the backend's answer can name the session's addresses
    try:
        return router.open_browser(provider=backend, **{{LIMIT_OPTION.get(backend, "timeout"): SESSION_TIMEOUT_S}})
    except Exception as error:
        first = (str(error).strip().splitlines() or [type(error).__name__])[0]
        raise RuntimeError(f"could not open a {{backend}} browser session: " + _ADDRESS.sub("<address>", first)) from None


def _session_link() -> str:
    return _LINK


def _status_script(passed: bool, reason: str) -> str:
    return ""


DETAILS_SCRIPT = ""
"""
    else:
        endpoint = f"""

def _endpoint(name: str) -> str:
    caps = {{
        "browserName": {_TESTMU_BROWSER!r}[BROWSER],
        "browserVersion": "latest",
        "LT:Options": {{
            "platform": {_TESTMU_OS!r}[OS_NAME],
            "build": BUILD,
            "name": name,
            "user": os.environ["{user}"],
            "accessKey": os.environ["{key}"],
            "network": True,
            "video": True,
            "console": True,
            "playwrightClientVersion": version("playwright"),
        }},
    }}
    return "wss://cdp.lambdatest.com/playwright?capabilities=" + urllib.parse.quote(json.dumps(caps))


def _status_script(passed: bool, reason: str) -> str:
    arguments = {{"status": "passed" if passed else "failed", "remark": reason[:250]}}
    return "lambdatest_action: " + json.dumps({{"action": "setTestStatus", "arguments": arguments}})


DETAILS_SCRIPT = "lambdatest_action: " + json.dumps({{"action": "getTestDetails"}})
"""
    if cloud not in ("hearth", "webrouter"):
        endpoint += """

def _connect_options() -> dict:
    return {}


def _session_link() -> str:
    return ""
"""
    if cloud == "webrouter":
        browser_fixture = f'''

@pytest.fixture(scope="session")
def browser(playwright, launch_browser):
    """A browser on the WebRouter backend (one session per test run), released however the run ends; a local one when {CONNECT_ENV}=0."""
    global _LINK
    if not CONNECT:
        browser = launch_browser()
        yield browser
        browser.close()
        return
    if WS_ENDPOINT:
        browser = playwright.chromium.connect(WS_ENDPOINT)
        yield browser
        browser.close()
        return
    backend, router = _router()
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        with _open(router, backend) as session:
            _LINK = session.live_view_url or ""
            browser = _connect(playwright, backend, session.cdp_url)
            try:
                yield browser
            finally:
                try:
                    browser.close()
                except Exception:  # the session is released below either way
                    pass
    finally:
        try:
            router.close()
        finally:
            signal.signal(signal.SIGTERM, previous)
'''
    else:
        browser_fixture = f'''

@pytest.fixture(scope="session")
def browser(playwright, launch_browser):
    """The cloud's browser (one session per test run), or a local one when {CONNECT_ENV}=0."""
    if not CONNECT:
        browser = launch_browser()
        yield browser
        browser.close()
        return
    browser = getattr(playwright, ENGINE).connect(WS_ENDPOINT or _endpoint(BUILD), **_connect_options())
    yield browser
    browser.close()
'''
    fixtures = f'''

def pytest_configure(config):
    """Without --browser, run the tests in the cloud browser's engine (a test marked only_browser needs it)."""
    if not getattr(config.option, "browser", None):
        config.option.browser = [ENGINE]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, "rep_" + report.when, report)


@pytest.fixture(autouse=True)
def _cloud_session(request):
    """Prints the session's link, then marks the session passed or failed in {name}."""
    page = request.getfixturevalue("page") if CONNECT and "page" in request.fixturenames else None
    link = _session_link() if page is not None else ""
    if link:
        print("\\n{SESSION_MARKER}" + link, flush=True)
    elif page is not None and DETAILS_SCRIPT:
        try:
            details = str(page.evaluate("_ => {{}}", DETAILS_SCRIPT))
            found = re.search(r"https://[^\\s\\"']+", details)
            if found:
                print("\\n{SESSION_MARKER}" + found.group(0), flush=True)
        except Exception:  # the link is a convenience; never fail the test for it
            pass
    yield
    if page is None or not DETAILS_SCRIPT:
        return
    report = getattr(request.node, "rep_call", None) or getattr(request.node, "rep_setup", None)
    passed = bool(report is not None and report.passed)
    reason = "" if passed else str(getattr(report, "longrepr", "") or "failed").splitlines()[-1]
    try:
        page.evaluate("_ => {{}}", _status_script(passed, reason))
    except Exception:
        pass
'''
    return header + endpoint + browser_fixture + fixtures


def _browserstack_yml(options: WebOptions, names: tuple[str, str], build: str) -> str:
    os_name, os_version = _BROWSERSTACK_OS[options.os]
    browser = _BROWSERSTACK_BROWSER[options.browser or "chrome"]
    return (
        "# BrowserStack SDK configuration, for CI: pip install browserstack-sdk && browserstack-sdk pytest tests\n"
        f"# The SDK provides the browser itself: run it with {CONNECT_ENV}=0.\n"
        f"userName: ${{{names[0]}}}\n"
        f"accessKey: ${{{names[1]}}}\n"
        "framework: pytest\n"
        "projectName: Hercules\n"
        f"buildName: {build}\n"
        "platforms:\n"
        f"  - os: {os_name}\n"
        f"    osVersion: {os_version}\n"
        f"    browserName: {browser}\n"
        "    browserVersion: latest\n"
        "parallelsPerPlatform: 1\n"
        "browserstackLocal: false\n"
    )


def _hyperexecute_yaml(options: WebOptions, names: tuple[str, str], build: str) -> str:
    runson = "win" if options.os == "windows" else "mac"
    return (
        f"# TestMu AI HyperExecute configuration, for CI: ./hyperexecute --user ${names[0]} --key ${names[1]} --config hyperexecute.yaml\n"
        "# HyperExecute runs the tests on its own machines with a local browser.\n"
        'version: "0.1"\n'
        f"runson: {runson}\n"
        "concurrency: 1\n"
        "autosplit: true\n"
        "globalTimeout: 90\n"
        "testSuiteTimeout: 90\n"
        "testSuiteStep: 90\n"
        "retryOnFailure: false\n"
        "env:\n"
        f'  {CONNECT_ENV}: "0"\n'
        "pre:\n"
        "  - pip install -r requirements.txt\n"
        f"  - python -m playwright install {ENGINES[options.browser or 'chrome']}\n"
        "testDiscovery:\n"
        "  type: raw\n"
        "  mode: dynamic\n"
        "  command: grep -rl 'def test_' tests\n"
        "testRunnerCommand: python -m pytest $test -v\n"
        f"jobLabel: [hercules, {build}]\n"
    )


def _env_lines(env: tuple[EnvVar, ...]) -> list[str]:
    return [f"- `{item.name}`{' (required)' if item.required else ''}: {item.purpose}" for item in env]


def _hearth_readme(exported: ExportResult, names: tuple[str, str]) -> str:
    return "\n".join(
        [
            f"# {exported.case_id} on Hearth",
            "",
            f"Exported by Hercules from run {exported.run_id}. `conftest.py` runs the test in a browser on your Hearth farm: it connects to",
            f"`${names[0]}/playwright/<engine>` with the key as a bearer header. Hearth is TestZeus's free, self-hosted farm",
            "(https://testzeus.com/hearth); nothing here is sent anywhere but to your farm.",
            "",
            "## Run it",
            "",
            "```bash",
            "pip install -r requirements.txt",
            f"export {names[0]}=https://hearth.example.com {names[1]}=...",
            "pytest tests",
            "```",
            "",
            f"Choose the engine with `{BROWSER_ENV}` (chrome and chromium are the same Chromium, firefox, webkit) and a pool with `{HEARTH_POOL_ENV}`.",
            "The farm runs Linux browsers, so `HERCULES_CLOUD_OS` has no effect. Playwright's client and the farm must have the same",
            "`major.minor` version (the default farm runs 1.64): pin `playwright` in `requirements.txt` to the farm's, or the farm refuses",
            "the connection and says which version it runs.",
            "",
            "The session is named after the case. Watch it live, take control of it or play back its video on the farm's own page (`<farm>/sessions/<id>`); the test prints its link.",
            "",
            "## Environment",
            "",
            f"- `{names[0]}` (required): the farm's address, for example `https://hearth.example.com`",
            f"- `{names[1]}` (required): your team's key",
            f"- `{HEARTH_POOL_ENV}`: a pool to use instead of the farm's default for the engine",
            *_env_lines(exported.env),
            "",
        ]
    )


def _webrouter_readme(exported: ExportResult, names: tuple[str, str]) -> str:
    return "\n".join(
        [
            f"# {exported.case_id} on WebRouter",
            "",
            f"Exported by Hercules from run {exported.run_id}. `conftest.py` opens a Chromium session through WebRouter",
            "(https://github.com/Nimbleway/webrouter, docs: https://docs.webrouter.net/browser) and connects Playwright to it over CDP.",
            "",
            "## Run it",
            "",
            "```bash",
            "pip install -r requirements.txt",
            f"export {names[0]}=local   # a Chromium on this machine: no key, nothing billed",
            "pytest tests",
            "```",
            "",
            f"For a cloud backend set `{names[0]}` to steel, browserbase, hyperbrowser, anchor or kernel and `{names[1]}` to its key.",
            "Cloud backends bill a session from the moment it opens. The test releases the session when it ends, whether it passed,",
            f"failed or was stopped, and the backend ends it on its own after {WEBROUTER_SESSION_TIMEOUT_S // 60} minutes",
            "(kernel: after that long with no client connected).",
            "",
            "WebRouter runs Chromium only. Whether the run prints a session link depends on the backend: one is printed only when the",
            "backend offers a watch-only page.",
            "",
            "## Environment",
            "",
            f"- `{names[0]}`: the browser backend (default `local`)",
            f"- `{names[1]}`: the backend's key (not for `local`)",
            "- `CHROME_PATH`: the Chromium the `local` backend launches, when it is not installed in the usual places",
            *_env_lines(exported.env),
            "",
        ]
    )


def _web_readme(cloud: CloudId, exported: ExportResult, names: tuple[str, str]) -> str:
    if cloud == "hearth":
        return _hearth_readme(exported, names)
    if cloud == "webrouter":
        return _webrouter_readme(exported, names)
    info = cloud_info(cloud)
    ci = (
        "pip install browserstack-sdk\nHERCULES_CLOUD_CONNECT=0 browserstack-sdk pytest tests"
        if cloud == "browserstack"
        else f'./hyperexecute --user "${names[0]}" --key "${names[1]}" --config hyperexecute.yaml'
    )
    lines = [
        f"# {exported.case_id} on {info.name}",
        "",
        f"Exported by Hercules from run {exported.run_id}. `conftest.py` runs the test in a {info.name} browser.",
        "",
        "## Run it",
        "",
        "```bash",
        "pip install -r requirements.txt",
        f"export {names[0]}=... {names[1]}=...",
        "pytest tests",
        "```",
        "",
        f"Choose the browser with `{BROWSER_ENV}` (chrome, edge, chromium, firefox, webkit) and the OS with `{OS_ENV}` (windows, macos).",
        "",
        f"## With {info.ci_runner}",
        "",
        f"`{info.ci_config}` is a starting point for {info.ci_runner}:",
        "",
        "```bash",
        ci,
        "```",
        "",
        "## Environment",
        "",
        f"- `{names[0]}`, `{names[1]}` (required): your {info.name} user name and access key",
        *_env_lines(exported.env),
        "",
    ]
    return "\n".join(lines)


def _sauce_bundle(result: RunResult, exported: ExportResult, options: WebOptions, names: tuple[str, str], region: str) -> Bundle:
    browser = {"chromium": "chromium", "firefox": "firefox", "webkit": "webkit"}.get(options.browser or "chrome", "chrome")
    build = build_label(result)
    # Only the required variables: saucectl would send an unset optional one as an empty value, overriding the test's default.
    env_names = [item.name for item in exported.env if item.required]
    config = [
        f"# saucectl configuration: saucectl run (needs {names[0]} and {names[1]})",
        "apiVersion: v1alpha",
        "kind: playwright",
        "sauce:",
        f"  region: {region}",
        "  concurrency: 1",
        "  metadata:",
        f"    build: {build}",
        "    tags: [hercules]",
        "playwright:",
        "  version: package.json",
        "rootDir: ./",
    ]
    if env_names:
        config += ["env:", *[f"  {name}: ${name}" for name in env_names]]
    optional = [item.name for item in exported.env if not item.required]
    if optional:
        config += [f"# To override {', '.join(optional)} on Sauce Labs, add {'it' if len(optional) == 1 else 'them'} under env: (NAME: $NAME)."]
    config += [
        "suites:",
        f"  - name: {json.dumps(exported.case_id)}",
        f"    platformName: {_SAUCE_OS[options.os]}",
        "    testMatch: ['.*\\.spec\\.ts']",
        "    params:",
        f"      browserName: {browser}",
        "",
    ]
    package = {
        "name": re.sub(r"[^a-z0-9-]+", "-", build.lower()).strip("-") or "hercules-test",
        "private": True,
        "scripts": {"test": "playwright test"},
        "devDependencies": {"@playwright/test": playwright_version()},
    }
    playwright_config = (
        'import { defineConfig } from "@playwright/test";\n\n'
        "export default defineConfig({\n"
        '  testDir: "./tests",\n'
        "  timeout: 120_000,\n"
        "  retries: 0,\n"
        '  use: { trace: "retain-on-failure", video: "on" },\n'
        "});\n"
    )
    readme = "\n".join(
        [
            f"# {exported.case_id} on Sauce Labs",
            "",
            f"Exported by Hercules from run {exported.run_id}. saucectl uploads this folder and runs the test in Sauce Labs.",
            "",
            "```bash",
            "npm i -g saucectl   # once",
            f"export {names[0]}=... {names[1]}=...",
            "saucectl run",
            "```",
            "",
            f"Run it locally with `npm install && npx playwright install {ENGINES[options.browser or 'chrome']} && npx playwright test`.",
            "",
            "## Environment",
            "",
            f"- `{names[0]}`, `{names[1]}` (required): your Sauce Labs user name and access key",
            *_env_lines(exported.env),
            "",
        ]
    )
    files = {
        exported.filename: exported.code,
        "package.json": json.dumps(package, indent=2) + "\n",
        "playwright.config.ts": playwright_config,
        ".sauce/config.yml": "\n".join(config),
        ".sauceignore": "node_modules/\n",
        "README.md": readme,
    }
    return Bundle("saucelabs", "web", "saucectl", files, exported, exported.filename, exported.env)


def mobile_bundle(result: RunResult, cloud: CloudId, options: MobileOptions, *, sauce_region: str | None = None, hub_url: str | None = None, allow_failed: bool = False) -> Bundle:
    """The native app project for ``cloud``: the Appium export targeting it."""
    from testzeus_hercules.clouds.mobile import appium_export_for_cloud

    exported = appium_export_for_cloud(result, cloud, device=options.device, platform_version=options.platform_version, sauce_region=sauce_region, hub_url=hub_url, allow_failed=allow_failed)
    info = cloud_info(cloud)
    readme = "\n".join(
        [
            f"# {exported.case_id} on {info.name} (native app)",
            "",
            f"Exported by Hercules from run {exported.run_id}. The test drives the app on a {info.name} device through its Appium hub.",
            "",
            "```bash",
            "pip install -r requirements.txt",
            "pytest tests",
            "```",
            "",
            "## Environment",
            "",
            *_env_lines(exported.env),
            "",
        ]
    )
    files = {exported.filename: exported.code, "requirements.txt": "pytest>=8\nAppium-Python-Client>=4\n", "README.md": readme}
    return Bundle(cloud, "mobile", "appium", files, exported, exported.filename, exported.env)
