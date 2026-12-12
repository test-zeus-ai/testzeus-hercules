"""Hearth, TestZeus's free self-hosted farm, as the first cloud: its URL and key, the connection check, its pools as
devices, the connect conftest and README, the native app target, app upload and export, and ``hercules cloud connect hearth``."""

from __future__ import annotations

import asyncio
import io
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.v2.test_export_appium import app_spec, mobile
from tests.v2.test_export_render import result as web_result

from testzeus_hercules.cases.automation import DeviceAction
from testzeus_hercules.cases.models import MobileApp
from testzeus_hercules.cli import cloud_cmd
from testzeus_hercules.cli.main import build_parser
from testzeus_hercules.clouds import runner as runner_module
from testzeus_hercules.clouds.bundle import WebOptions, mobile_bundle, web_bundle
from testzeus_hercules.clouds.check import check_credentials
from testzeus_hercules.clouds.credentials import (
    CredentialError,
    client_options,
    farm_url,
    find_credentials,
    remove_credentials,
    save_credentials,
    save_region,
)
from testzeus_hercules.clouds.devices import DesktopBrowser, MobileDevice, fetch_devices, parse_hearth_pools
from testzeus_hercules.clouds.mobile import hearth_hub_url
from testzeus_hercules.clouds.registry import CLOUD_IDS, CLOUDS
from testzeus_hercules.clouds.runner import CloudRunError, CloudRuns, MobileOptions, _masks
from testzeus_hercules.export.common import ExportError
from testzeus_hercules.kernel.settings import Settings
from testzeus_hercules.mobile.cloud import CloudError, upload_file
from testzeus_hercules.mobile.target import TargetError, capabilities, cloud_endpoints, resolve_target

FARM = "https://hearth.example.com"
KEY = "hth_s3cr3t-key/with+chars"
SHA = "9f2c" * 16


def _settings(tmp_path: Path, policy: str | None = None) -> Settings:
    project = tmp_path / "project"
    project.mkdir(parents=True, exist_ok=True)
    if policy:
        (project / ".hercules").mkdir(exist_ok=True)
        (project / ".hercules" / "config.yaml").write_text(f"egress:\n  policy: {policy}\n", encoding="utf-8")
    return Settings.load(project, env={"HERCULES_HOME": str(tmp_path / "home")})


def _connect(tmp_path: Path, url: str = FARM, **kwargs: Any) -> Settings:
    settings = _settings(tmp_path, kwargs.pop("policy", None))
    save_credentials("hearth", settings, url, KEY, **kwargs)
    return settings


def _factory(handler: Any) -> Any:
    def factory(**kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    return factory


# --------------------------------------------------------------------------- registry and credentials


def test_hearth_is_the_first_and_recommended_cloud() -> None:
    assert CLOUD_IDS[0] == "hearth" and list(CLOUDS)[0] == "hearth"
    info = CLOUDS["hearth"]
    assert (info.name, info.web_mode, info.self_hosted, info.identity_label, info.secret_label) == ("Hearth", "connect", True, "farm URL", "key")
    assert not any(CLOUDS[cloud].self_hosted for cloud in CLOUD_IDS if cloud != "hearth")


def test_the_farm_url_and_key_are_saved_like_any_cloud_credentials(tmp_path: Path) -> None:
    settings = _connect(tmp_path, FARM + "/", region="Gpu-Chromium")
    found = find_credentials("hearth", settings, {})
    assert (found.source, found.username, found.region, found.region_source) == ("file", FARM, "gpu-chromium", "file")
    assert (found.username_env, found.access_key_env) == ("HEARTH_URL", "HEARTH_KEY")
    assert KEY not in repr(found)
    from_env = find_credentials("hearth", settings, {"HEARTH_URL": "http://localhost:8080", "HEARTH_KEY": "other", "HEARTH_POOL": "firefox"})
    assert (from_env.source, from_env.username, from_env.region, from_env.region_source) == ("env", "http://localhost:8080", "firefox", "env")


def test_there_is_no_default_pool(tmp_path: Path) -> None:
    found = find_credentials("hearth", _connect(tmp_path), {})
    assert (found.region, found.region_source) == (None, None)


@pytest.mark.parametrize(
    "url",
    [
        "hearth.example.com",
        "ftp://hearth.example.com",
        "https://",
        "https://user:pw@hearth.example.com",
        "https://hearth.example.com/?token=x",
        "https://hearth.example.com/#frag",
        "https://hearth.example.com:notaport",
    ],
)
def test_a_bad_farm_url_is_refused_without_quoting_it(tmp_path: Path, url: str) -> None:
    with pytest.raises(CredentialError) as raised:
        save_credentials("hearth", _settings(tmp_path), url, KEY)
    assert "pw" not in str(raised.value) and "token=x" not in str(raised.value)
    assert not (tmp_path / "home" / "clouds.env").exists()


def test_a_pool_name_is_checked_and_goes_with_the_farm(tmp_path: Path) -> None:
    settings = _connect(tmp_path)
    for bad in ("Bad Pool", "-lead", "a" * 80, "pool/../x"):
        with pytest.raises(CredentialError, match="pool name"):
            save_region("hearth", settings, bad)
    save_region("hearth", settings, "chromium-gpu")
    assert find_credentials("hearth", settings, {}).region == "chromium-gpu"
    save_credentials("saucelabs", settings, "u", "k", "eu-central-1")
    assert remove_credentials("hearth", settings) is True
    gone = find_credentials("hearth", settings, {})
    assert (gone.found, gone.region) == (False, None)
    assert find_credentials("saucelabs", settings, {}).region == "eu-central-1"


def test_farm_url_keeps_a_path_prefix_and_drops_the_trailing_slash() -> None:
    assert farm_url(" https://example.com/hearth/ ") == "https://example.com/hearth"


def test_the_key_is_a_bearer_header_never_basic_auth(tmp_path: Path) -> None:
    options = client_options(find_credentials("hearth", _connect(tmp_path), {}))
    assert options["headers"] == {"Authorization": f"Bearer {KEY}"} and "auth" not in options and options["trust_env"] is True
    local = client_options(find_credentials("hearth", _connect(tmp_path / "b", "http://localhost:8080"), {}))
    assert local["trust_env"] is False  # a farm on this machine is never reached through an environment proxy


# --------------------------------------------------------------------------- the connection check


def _farm_handler(seen: list[httpx.Request], *, me: int = 200, pools: list[dict[str, Any]] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/me":
            return httpx.Response(me, json={"team": "checkout", "activeSessions": 1, "maxSessions": 5})
        if request.url.path == "/api/pools":
            return httpx.Response(200, json=pools if pools is not None else [])
        return httpx.Response(404)

    return handler


def test_check_asks_the_farm_who_the_key_belongs_to(tmp_path: Path) -> None:
    settings = _connect(tmp_path)
    seen: list[httpx.Request] = []
    result = asyncio.run(check_credentials("hearth", find_credentials("hearth", settings, {}), settings, _factory(_farm_handler(seen))))
    assert result.ok and result.message == f"connected to Hearth at {FARM} as team checkout" and KEY not in result.message
    assert [str(request.url) for request in seen] == [f"{FARM}/api/me", f"{FARM}/api/pools"]
    assert all(request.headers["authorization"] == f"Bearer {KEY}" for request in seen)


def test_check_warns_when_no_pool_runs_this_hercules_playwright(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from testzeus_hercules.clouds import check as check_module

    pools = [{"name": "chromium", "kind": "browser", "protocol": "playwright", "playwrightVersion": "1.64"}, {"name": "selenium-chrome", "kind": "browser", "protocol": "webdriver"}]
    settings = _connect(tmp_path)
    credentials = find_credentials("hearth", settings, {})

    def verdict(version: str | None) -> Any:
        monkeypatch.setattr(check_module, "_installed_playwright", lambda: version)
        return asyncio.run(check_credentials("hearth", credentials, settings, _factory(_farm_handler([], pools=pools))))

    mismatch = verdict("1.65")
    assert mismatch.ok and "warning: the farm runs Playwright 1.64 but this Hercules uses Playwright 1.65" in mismatch.message
    assert "add a pool for Playwright 1.65" in mismatch.message and "playwright==1.64.*" in mismatch.message
    for quiet in ("1.64", None):
        assert "warning" not in verdict(quiet).message


@pytest.mark.parametrize(("status", "text"), [(401, "refused the key"), (403, "refused the key"), (404, "does not look like a Hearth farm"), (500, "answered HTTP 500")])
def test_check_says_why_the_farm_said_no(tmp_path: Path, status: int, text: str) -> None:
    settings = _connect(tmp_path)
    result = asyncio.run(check_credentials("hearth", find_credentials("hearth", settings, {}), settings, _factory(_farm_handler([], me=status))))
    assert not result.ok and text in result.message and KEY not in result.message


def test_check_reports_a_farm_that_cannot_be_reached(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    settings = _connect(tmp_path)
    result = asyncio.run(check_credentials("hearth", find_credentials("hearth", settings, {}), settings, _factory(refuse)))
    assert not result.ok and "could not be reached" in result.message and "ConnectError" in result.message


def test_check_finds_a_pool_the_farm_does_not_have(tmp_path: Path) -> None:
    pools = [{"name": "chromium", "kind": "browser"}, {"name": "pixel8", "kind": "device"}]
    settings = _connect(tmp_path, region="gpu")
    missing = asyncio.run(check_credentials("hearth", find_credentials("hearth", settings, {}), settings, _factory(_farm_handler([], pools=pools))))
    assert not missing.ok and "no pool 'gpu'" in missing.message and "chromium, pixel8" in missing.message
    save_region("hearth", settings, "pixel8")
    found = asyncio.run(check_credentials("hearth", find_credentials("hearth", settings, {}), settings, _factory(_farm_handler([], pools=pools))))
    assert found.ok


# --------------------------------------------------------------------------- the farm's pools as devices

POOLS = [
    {"name": "chromium", "kind": "browser", "engine": "chromium", "protocol": "playwright", "playwrightVersion": "1.64", "ready": 2},
    {"name": "chromium-old", "kind": "browser", "engine": "chromium", "protocol": "playwright", "playwrightVersion": "1.60", "ready": 0},
    {"name": "firefox", "kind": "browser", "engine": "firefox", "protocol": "playwright", "playwrightVersion": "1.64", "ready": 1},
    {"name": "selenium-chrome", "kind": "browser", "engine": "chromium", "protocol": "webdriver", "ready": 1},
    {"name": "pixel8", "kind": "device", "platform": "android", "protocol": "appium", "deviceName": "Pixel 8", "osVersion": "15", "ready": 1},
    {"name": "ipad-air", "kind": "device", "platform": "ios", "protocol": "appium", "deviceName": "iPad Air", "osVersion": "27.2", "ready": 0},
]


def test_pools_become_desktop_browsers_and_simulated_devices() -> None:
    parsed = parse_hearth_pools(POOLS)
    devices = [item for item in parsed if isinstance(item, MobileDevice)]
    browsers = {item.browser: item for item in parsed if isinstance(item, DesktopBrowser)}
    assert devices == [
        MobileDevice("Pixel 8", "android", "15", "phone", real=False, tier="pixel8", status="1 ready"),
        MobileDevice("iPad Air", "ios", "27.2", "tablet", real=False, tier="ipad-air", status="0 ready"),
    ]
    assert browsers["chromium"] == DesktopBrowser("Linux", "", "chromium", ("selenium", "1.64", "1.60"))
    assert browsers["firefox"].versions == ("1.64",)


def test_the_device_list_is_fetched_with_the_key_as_a_bearer_token(tmp_path: Path) -> None:
    settings = _connect(tmp_path)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=POOLS)

    catalog = asyncio.run(fetch_devices("hearth", find_credentials("hearth", settings, {}), _factory(handler)))
    assert [str(request.url) for request in seen] == [f"{FARM}/api/pools"] and seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert (catalog.cloud, catalog.username, len(catalog.mobile), {item.browser for item in catalog.desktop}) == ("hearth", FARM, 2, {"chromium", "firefox"})
    assert KEY not in json.dumps(catalog.to_dict())


# --------------------------------------------------------------------------- the web project


def _conftest(tmp_path: Path, **options: Any) -> dict[str, str | bytes]:
    return web_bundle(web_result(), "hearth", WebOptions(**options), project_dir=tmp_path).files


def test_the_web_project_connects_to_the_farm_with_a_bearer_header(tmp_path: Path) -> None:
    bundle = web_bundle(web_result(), "hearth", WebOptions(), project_dir=tmp_path)
    assert (bundle.cloud, bundle.kind, bundle.mode) == ("hearth", "web", "connect")
    assert not {"browserstack.yml", "hyperexecute.yaml", ".sauce/config.yml"} & set(bundle.files)
    conftest = str(bundle.files["conftest.py"])
    compile(conftest, "conftest.py", "exec")
    assert "/playwright/" in conftest and '"Authorization": "Bearer " + os.environ["HEARTH_KEY"]' in conftest
    assert "HEARTH_URL" in conftest and "HEARTH_POOL" in conftest and KEY not in conftest
    assert "bstack" not in conftest and "lambdatest" not in conftest


@pytest.mark.parametrize(("browser", "engine"), [("chrome", "chromium"), ("chromium", "chromium")])
def test_the_conftest_builds_the_gateway_url_and_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: str, engine: str) -> None:
    namespace: dict[str, Any] = {"__name__": "conftest"}
    monkeypatch.setitem(__import__("sys").modules, "pytest", __import__("pytest"))
    exec(compile(str(_conftest(tmp_path, browser=browser)["conftest.py"]), "conftest.py", "exec"), namespace)  # noqa: S102 - the generated project's own code
    monkeypatch.setenv("HEARTH_URL", "https://farm.example.com/")
    monkeypatch.setenv("HEARTH_KEY", KEY)
    monkeypatch.delenv("HEARTH_POOL", raising=False)
    assert namespace["_endpoint"]("b") == f"wss://farm.example.com/playwright/{engine}"
    build = namespace["BUILD"]
    assert build.startswith("hercules-")
    assert namespace["_connect_options"]() == {"headers": {"Authorization": f"Bearer {KEY}", "x-hearth-name": build}}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert namespace["_session_link"]() == "https://farm.example.com/"  # the farm's page when the session cannot be found
    monkeypatch.setenv("HEARTH_URL", "http://localhost:8080")
    monkeypatch.setenv("HEARTH_POOL", "gpu pool")
    assert namespace["_endpoint"]("b") == f"ws://localhost:8080/playwright/{engine}?pool=gpu+pool"


def test_the_session_link_is_found_by_the_sessions_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    namespace: dict[str, Any] = {"__name__": "conftest"}
    exec(compile(str(_conftest(tmp_path)["conftest.py"]), "conftest.py", "exec"), namespace)  # noqa: S102 - the generated project's own code
    monkeypatch.setenv("HEARTH_URL", "https://farm.example.com")
    monkeypatch.setenv("HEARTH_KEY", KEY)
    seen: list[Any] = []

    class Answer(io.BytesIO):
        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    def fake(request: Any, timeout: float = 0) -> Answer:
        seen.append(request)
        return Answer(json.dumps([{"id": "0193c1d2", "name": namespace["BUILD"], "state": "running"}]).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake)
    assert namespace["_session_link"]() == "https://farm.example.com/sessions/0193c1d2"
    assert seen[0].full_url == f"https://farm.example.com/api/sessions?limit=1&name={namespace['BUILD']}"
    assert seen[0].get_header("Authorization") == f"Bearer {KEY}"


def test_other_clouds_conftests_pass_no_connect_options(tmp_path: Path) -> None:
    for cloud in ("browserstack", "testmu"):
        conftest = str(web_bundle(web_result(), cloud, WebOptions(), project_dir=tmp_path).files["conftest.py"])  # type: ignore[arg-type]
        assert "def _connect_options() -> dict:\n    return {}" in conftest and "**_connect_options()" in conftest


def test_edge_is_refused_because_the_farm_has_no_edge(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="not Edge"):
        web_bundle(web_result(), "hearth", WebOptions("edge"), project_dir=tmp_path)


def test_the_readme_names_the_farm_the_key_and_the_version_rule(tmp_path: Path) -> None:
    readme = str(_conftest(tmp_path)["README.md"])
    assert "Hearth" in readme and "$HEARTH_URL/playwright/<engine>" in readme and "major.minor" in readme and "HEARTH_KEY" in readme
    assert "BrowserStack" not in readme and "Sauce" not in readme and KEY not in readme


# --------------------------------------------------------------------------- running it


def test_only_the_key_is_masked_in_a_hearth_runs_output(tmp_path: Path) -> None:
    masks = _masks(find_credentials("hearth", _connect(tmp_path), {}))
    assert runner_module.redact(f"connect {FARM}/playwright/chromium auth {KEY}", masks) == f"connect {FARM}/playwright/chromium auth ******"
    other = _masks(find_credentials("browserstack", _settings(tmp_path / "x"), {"BROWSERSTACK_USERNAME": "demo_user", "BROWSERSTACK_ACCESS_KEY": KEY}))
    assert "demo_user" in other


# What the golden run's exported test reads besides the farm.
TEST_ENV = {"APP_DB_URL": "x", "APP_PASSWORD": "x", "APP_TOKEN": "x", "PETS_API_KEY": "x"}


def _runs(settings: Settings, tmp_path: Path) -> CloudRuns:
    return CloudRuns(tmp_path / "cloud-runs", settings, {"HERCULES_HOME": str(settings.home_dir), **TEST_ENV}, settings.project_dir)


def test_a_farm_on_this_machine_may_run_under_the_local_policy(tmp_path: Path) -> None:
    local = _connect(tmp_path, "http://localhost:8080", policy="local")
    record, _, _ = _runs(local, tmp_path).prepare(web_result(), "hearth", WebOptions(), MobileOptions())
    assert record.cloud == "hearth" and record.dashboard_url == "http://localhost:8080/" and record.kind == "web" and record.mode == "connect"


def test_a_remote_farm_is_refused_under_the_local_policy_and_says_how(tmp_path: Path) -> None:
    remote = _connect(tmp_path / "r", policy="local")
    with pytest.raises(CloudRunError, match=r"egress policy 'local' forbids.*egress\.local_hosts"):
        _runs(remote, tmp_path / "r").prepare(web_result(), "hearth", WebOptions(), MobileOptions())
    browserstack = _settings(tmp_path / "b", "local")
    save_credentials("browserstack", browserstack, "u", "k")
    with pytest.raises(CloudRunError, match="forbids sending tests to a cloud") as raised:
        _runs(browserstack, tmp_path / "b").prepare(web_result(), "browserstack", WebOptions(), MobileOptions())
    assert "local_hosts" not in str(raised.value)


def test_an_unconnected_farm_names_the_variables(tmp_path: Path) -> None:
    with pytest.raises(CloudRunError, match="Hearth is not connected.*HEARTH_URL and HEARTH_KEY"):
        _runs(_settings(tmp_path), tmp_path).prepare(web_result(), "hearth", WebOptions(), MobileOptions())


def test_a_hearth_project_is_written_without_the_key(tmp_path: Path) -> None:
    settings = _connect(tmp_path, "http://localhost:8080", region="chromium")
    runs = _runs(settings, tmp_path)
    record, bundle, credentials = runs.prepare(web_result(), "hearth", WebOptions("chromium"), MobileOptions())
    project = tmp_path / "cloud-runs" / record.id / "project"
    assert (project / "conftest.py").is_file() and (project / "README.md").is_file()
    assert record.options == {"browser": "chromium", "os": "linux"} and credentials.region == "chromium"
    assert all(KEY not in path.read_text() for path in project.rglob("*") if path.is_file())
    assert KEY not in json.dumps(record.to_dict()) and bundle.cloud == "hearth"


# --------------------------------------------------------------------------- native apps


def _app(**fields: Any) -> MobileApp:
    return MobileApp.model_validate({"platform": "android", "app": "apps/demo.apk", "cloud": "hearth", "device": "Pixel 8", "platform_version": "15", **fields})


def test_a_case_names_hearth_and_its_app_ids() -> None:
    assert _app().cloud == "hearth"
    assert _app(app=f"hearth:app:{SHA}").app == f"hearth:app:{SHA}"
    with pytest.raises(ValueError, match="needs cloud"):
        MobileApp.model_validate({"platform": "android", "app": f"hearth:app:{SHA}"})


def test_the_target_is_the_farms_hub_with_the_key_as_the_basic_auth_password(tmp_path: Path) -> None:
    settings = _connect(tmp_path, region="pixel8")
    app = _app()
    (settings.project_dir / "apps").mkdir()
    (settings.project_dir / "apps" / "demo.apk").write_bytes(b"PK")
    target = resolve_target(app, settings, {}, settings.project_dir)
    assert (target.provider, target.hub_url, target.api_url, target.region) == ("hearth", f"{FARM}/wd/hub", FARM, "pixel8")
    assert target.auth == ("hearth", KEY) and target.is_local is False
    caps = capabilities(target, app_ref=f"hearth:app:{SHA}")
    assert caps["appium:app"] == f"hearth:app:{SHA}" and caps["hearth:options"] == {"name": "hercules", "pool": "pixel8"}
    assert (caps["appium:deviceName"], caps["appium:platformVersion"]) == ("Pixel 8", "15")
    assert "bstack:options" not in caps and "sauce:options" not in caps and "lt:options" not in caps and KEY not in json.dumps(caps)


def test_no_pool_means_only_the_session_name(tmp_path: Path) -> None:
    settings = _connect(tmp_path)
    (settings.project_dir / "apps").mkdir()
    (settings.project_dir / "apps" / "demo.apk").write_bytes(b"PK")
    target = resolve_target(_app(), settings, {}, settings.project_dir)
    assert capabilities(target, run_name="checkout")["hearth:options"] == {"name": "checkout"}


def test_the_local_policy_allows_only_a_farm_on_this_machine(tmp_path: Path) -> None:
    (tmp_path / "apps").mkdir()
    for root in (tmp_path / "remote", tmp_path / "local"):
        (root / "project" / "apps").mkdir(parents=True)
        (root / "project" / "apps" / "demo.apk").write_bytes(b"PK")
    remote = _connect(tmp_path / "remote", policy="local")
    with pytest.raises(TargetError, match="forbids the device cloud hearth"):
        resolve_target(_app(), remote, {}, remote.project_dir)
    local = _connect(tmp_path / "local", "http://127.0.0.1:8080", policy="local")
    assert resolve_target(_app(), local, {}, local.project_dir).is_local is True


def test_a_missing_farm_address_is_a_target_error(tmp_path: Path) -> None:
    with pytest.raises(TargetError, match="HEARTH_URL"):
        cloud_endpoints("hearth", _settings(tmp_path))


def test_the_hub_url_carries_the_key_as_a_quoted_password(tmp_path: Path) -> None:
    url = hearth_hub_url(find_credentials("hearth", _connect(tmp_path, "https://farm.example.com:8443/hearth"), {}))
    assert url == "https://hearth:hth_s3cr3t-key%2Fwith%2Bchars@farm.example.com:8443/hearth/wd/hub"


def test_an_app_is_uploaded_as_the_raw_body_and_comes_back_as_a_hearth_ref(tmp_path: Path) -> None:
    app = tmp_path / "demo-debug.apk"
    app.write_bytes(b"PK\x03\x04 fake apk")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"sha256": SHA, "name": "demo-debug.apk", "ref": f"hearth:app:{SHA}"})

    reference = asyncio.run(upload_file(app, "hearth", FARM, ("hearth", KEY), _factory(handler)))
    request = seen[0]
    assert reference == f"hearth:app:{SHA}" and (request.method, str(request.url)) == ("POST", f"{FARM}/api/apps")
    assert request.headers["x-filename"] == "demo-debug.apk" and request.headers["authorization"] == f"Bearer {KEY}"
    assert request.content == b"PK\x03\x04 fake apk"


def test_an_ios_simulator_build_is_uploaded_zipped_as_app_zip(tmp_path: Path) -> None:
    folder = tmp_path / "Demo.app"
    folder.mkdir()
    (folder / "Info.plist").write_text("<plist/>")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ref": f"hearth:app:{SHA}"})

    asyncio.run(upload_file(folder, "hearth", FARM, ("hearth", KEY), _factory(handler)))
    assert seen[0].headers["x-filename"] == "Demo.app.zip" and seen[0].content[:2] == b"PK"


@pytest.mark.parametrize(
    ("name", "status", "body", "message"),
    [
        ("demo.ipa", 200, {}, "iOS simulator build as .app.zip"),
        ("my app (1).apk", 200, {}, "rename the app file"),
        ("demo.apk", 401, {"error": {"code": "bad_key", "message": "unknown key"}}, "the key was refused"),
        ("demo.apk", 413, {"error": {"code": "too_large", "message": "the app is larger than 2 GiB"}}, "larger than 2 GiB"),
        ("demo.apk", 200, {"ref": "bs://nope"}, "did not say where"),
    ],
)
def test_an_app_the_farm_refuses_is_reported_without_the_key(tmp_path: Path, name: str, status: int, body: dict[str, Any], message: str) -> None:
    app = tmp_path / name
    app.write_bytes(b"PK")
    with pytest.raises(CloudError, match=message) as raised:
        asyncio.run(upload_file(app, "hearth", FARM, ("hearth", KEY), _factory(lambda request: httpx.Response(status, json=body))))
    assert KEY not in str(raised.value)


def _spec(app: dict[str, Any] | None = None, appium: dict[str, Any] | None = None) -> Any:
    return web_result(automation=app_spec([mobile(1, "Back", DeviceAction(kind="back"))], app=app or {"platform": "android", "package": "com.example"}, appium=appium))


def test_a_native_run_exports_for_hearth_with_the_hub_in_the_environment(tmp_path: Path) -> None:
    from testzeus_hercules.clouds.mobile import appium_export_for_cloud

    exported = appium_export_for_cloud(_spec({"platform": "android", "package": "com.example", "device": "Pixel 8", "platform_version": "15"}), "hearth")
    compile(exported.code, "test_app.py", "exec")
    env = {item.name: item.required for item in exported.env}
    assert env["APPIUM_URL"] is True and env["APPIUM_APP"] is True and env["HEARTH_POOL"] is False
    assert 'APPIUM_URL = os.environ["APPIUM_URL"]' in exported.code
    assert '"hearth:options"' in exported.code and 'os.environ["HEARTH_POOL"]' in exported.code and '"name": "shop-checkout"' in exported.code
    assert "bstack:options" not in exported.code and "lt:options" not in exported.code and "sauce:options" not in exported.code
    assert KEY not in exported.code
    assert "HEARTH_KEY" not in exported.code and "HEARTH_URL" not in exported.code  # the key rides in APPIUM_URL


def test_the_native_project_for_hearth_needs_the_hub_url(tmp_path: Path) -> None:
    bundle = mobile_bundle(_spec(), "hearth", MobileOptions("Pixel 8", "15"))
    assert (bundle.cloud, bundle.kind, bundle.mode) == ("hearth", "mobile", "appium")
    assert "Hearth" in str(bundle.files["README.md"]) and KEY not in str(bundle.files)


def test_a_hearth_native_run_has_the_hub_and_app_set_by_the_runner(tmp_path: Path) -> None:
    from testzeus_hercules.clouds import mobile as mobile_module

    assert "APPIUM_URL" in mobile_module.HEARTH_RUNNER_SET_ENV and "APPIUM_URL" not in mobile_module.RUNNER_SET_ENV
    assert "APPIUM_APP" in mobile_module.HEARTH_RUNNER_SET_ENV


# --------------------------------------------------------------------------- the command line


def _cli(argv: list[str], tmp_path: Path, stdin: str = "", env: dict[str, str] | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    args = build_parser().parse_args(argv + ["--project", str(tmp_path)])
    environment = {"HERCULES_HOME": str(tmp_path / "home"), "HERCULES_TELEMETRY": "0", **(env or {})}
    code = cloud_cmd.run_cloud_command(args, env=environment, out=out, err=err, stdin=io.StringIO(stdin))
    return code, out.getvalue(), err.getvalue()


def test_connect_hearth_needs_the_farm_address_and_takes_the_key_on_stdin(tmp_path: Path) -> None:
    code, _, err = _cli(["cloud", "connect", "hearth"], tmp_path, KEY + "\n")
    assert code == 2 and "--url" in err and not (tmp_path / "home" / "clouds.env").exists()
    code, _, err = _cli(["cloud", "connect", "hearth", "--username", "me", "--url", FARM], tmp_path, KEY + "\n")
    assert code == 2 and "not --username or --region" in err
    code, _, err = _cli(["cloud", "connect", "browserstack", "--username", "me", "--url", FARM], tmp_path, KEY + "\n")
    assert code == 2 and "for Hearth only" in err
    code, _, err = _cli(["cloud", "connect", "browserstack"], tmp_path, KEY + "\n")
    assert code == 2 and "--username" in err
    code, _, err = _cli(["cloud", "connect", "hearth", "--url", "https://u:p@hearth.example.com"], tmp_path, KEY + "\n")
    assert code == 2 and "must not hold a user name or password" in err and "p@" not in err


def test_connect_hearth_saves_the_farm_and_the_pool(tmp_path: Path) -> None:
    from testzeus_hercules.clouds import check as check_module

    async def fake(cloud: Any, credentials: Any, settings: Any, client_factory: Any = None) -> Any:
        return check_module.CheckResult(True, f"connected to Hearth at {credentials.username}")

    import testzeus_hercules.clouds.check as module

    original = module.check_credentials
    module.check_credentials = fake  # type: ignore[assignment]
    try:
        code, out, err = _cli(["cloud", "connect", "hearth", "--url", FARM + "/", "--pool", "gpu"], tmp_path, KEY + "\n")
    finally:
        module.check_credentials = original  # type: ignore[assignment]
    assert code == 0, err
    text = (tmp_path / "home" / "clouds.env").read_text()
    assert f"HEARTH_URL='{FARM}'" in text and "HEARTH_POOL='gpu'" in text and KEY in text
    assert KEY not in out and KEY not in err and "connected to Hearth" in out


def test_cloud_list_names_hearth_first_with_the_farm(tmp_path: Path) -> None:
    code, out, _ = _cli(["cloud", "list"], tmp_path)
    assert code == 0 and re.search(r"^Hearth", out) and out.index("Hearth") < out.index("BrowserStack")
    assert "hercules cloud connect hearth --url" in out
    code, rows, _ = _cli(["cloud", "list", "--json"], tmp_path, env={"HEARTH_URL": FARM, "HEARTH_KEY": KEY})
    listed = json.loads(rows)
    assert [row["cloud"] for row in listed] == ["hearth", "browserstack", "saucelabs", "testmu", "webrouter"]
    assert (listed[0]["connected"], listed[0]["username"], KEY in rows) == (True, FARM, False)
    code, text, _ = _cli(["cloud", "list"], tmp_path, env={"HEARTH_URL": FARM, "HEARTH_KEY": KEY})
    assert f"connected from the environment to {FARM}" in text
