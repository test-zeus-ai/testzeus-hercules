"""Check that a cloud accepts its credentials: one read-only REST call with HTTP Basic authentication.

* BrowserStack: ``GET https://api.browserstack.com/automate/plan.json``
* Sauce Labs: ``GET https://api.<region>.saucelabs.com/rest/v1/users/<username>``; when the region refuses them, the
  other Sauce Labs regions are asked too, to name the one that accepts them
* TestMu AI: ``GET https://api.lambdatest.com/automation/api/v1/builds?limit=1``
* Hearth: ``GET <farm>/api/me`` with the key as a bearer token (it answers the team and its session limit); when a pool
  is set, ``GET <farm>/api/pools`` must list it
* WebRouter: no call at all. Its backends bill a browser session from the moment it opens, so the check only says which
  backend is set and whether the ``webrouter`` extra is installed; the backend checks its key when a run opens a session

The answer says only whether the cloud accepted the credentials; it never contains them.
"""

from __future__ import annotations

import urllib.parse
import importlib.util
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from testzeus_hercules.clouds.credentials import (
    SAUCELABS_REGIONS,
    CloudCredentials,
    client_options,
    farm_http_url,
    sauce_region,
)
from testzeus_hercules.clouds.registry import CloudId, cloud_info
from testzeus_hercules.kernel.settings import Settings

CHECK_TIMEOUT_S = 15.0

ClientFactory = Callable[..., Any]


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    message: str


def _sauce_url(region: str, credentials: CloudCredentials) -> str:
    return f"https://api.{region}.saucelabs.com/rest/v1/users/{urllib.parse.quote(credentials.username or '', safe='')}"


def check_url(cloud: CloudId, credentials: CloudCredentials, settings: Settings) -> str:
    if cloud == "hearth":
        return f"{farm_http_url(credentials)}/api/me"
    if cloud == "browserstack":
        return "https://api.browserstack.com/automate/plan.json"
    if cloud == "saucelabs":
        return _sauce_url(sauce_region(credentials), credentials)
    return "https://api.lambdatest.com/automation/api/v1/builds?limit=1"


async def _accepting_sauce_region(client: Any, credentials: CloudCredentials, refused: str) -> str | None:
    for region in SAUCELABS_REGIONS:
        if region == refused:
            continue
        try:
            response = await client.get(_sauce_url(region, credentials), headers={"Accept": "application/json"})
        except httpx.HTTPError:
            continue
        if response.status_code < 400:
            return region
    return None


async def _check_hearth(client: Any, credentials: CloudCredentials, response: Any) -> CheckResult:
    """The farm's verdict on the key, and (when a pool is set) whether the farm has that pool."""
    farm = farm_http_url(credentials)
    if response.status_code in (401, 403):
        return CheckResult(False, f"Hearth refused the key (HTTP {response.status_code}): check the key, and that {farm} is the farm it belongs to")
    if response.status_code == 404:
        return CheckResult(False, f"{farm} does not look like a Hearth farm (HTTP 404 for /api/me): use the address of the farm's gateway")
    if response.status_code >= 400:
        return CheckResult(False, f"Hearth answered HTTP {response.status_code}")
    try:
        team = str(response.json().get("team") or "")
    except (ValueError, AttributeError):
        return CheckResult(False, f"{farm} did not answer like a Hearth farm: use the address of the farm's gateway")
    pools = await _farm_pools(client, farm)
    pool = credentials.region
    if pool and pools and pool not in {str(item.get("name")) for item in pools}:
        names = ", ".join(sorted(str(item.get("name")) for item in pools))
        return CheckResult(False, f"connected to Hearth{f' as team {team}' if team else ''}, but the farm has no pool {pool!r} (it has {names})")
    message = f"connected to Hearth at {farm}" + (f" as team {team}" if team else "")
    return CheckResult(True, message + _version_note(pools))


async def _farm_pools(client: Any, farm: str) -> list[dict[str, Any]]:
    """The farm's pools (empty when they cannot be read: the check does not fail for that)."""
    try:
        answer = await client.get(f"{farm}/api/pools", headers={"Accept": "application/json"})
        found = answer.json() if answer.status_code < 400 else []
    except (httpx.HTTPError, ValueError):
        return []
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def _installed_playwright() -> str | None:
    from importlib import metadata

    try:
        return ".".join(metadata.version("playwright").split(".")[:2])
    except metadata.PackageNotFoundError:
        return None


def _version_note(pools: list[dict[str, Any]]) -> str:
    """A warning when no Playwright pool of the farm runs this Hercules's Playwright ``major.minor`` (the farm refuses a
    connection from a client of another one)."""
    farm_versions = sorted({str(item["playwrightVersion"]) for item in pools if item.get("protocol") == "playwright" and item.get("playwrightVersion")})
    ours = _installed_playwright()
    if not farm_versions or ours is None or ours in farm_versions:
        return ""
    return (
        f"; warning: the farm runs Playwright {', '.join(farm_versions)} but this Hercules uses Playwright {ours}, and a farm refuses a client of another version: "
        f"add a pool for Playwright {ours} to the farm, or run the exported test with `playwright=={farm_versions[-1]}.*` installed"
    )


async def check_credentials(cloud: CloudId, credentials: CloudCredentials, settings: Settings, client_factory: ClientFactory = httpx.AsyncClient) -> CheckResult:
    """Whether ``cloud`` accepts ``credentials``."""
    name = cloud_info(cloud).name
    if cloud == "webrouter":
        return _check_webrouter(credentials)
    if credentials.auth is None:
        return CheckResult(False, f"no {name} credentials: set {credentials.username_env} and {credentials.access_key_env}, or connect {name} in the tester UI")
    try:
        url = check_url(cloud, credentials, settings)
    except ValueError as exc:
        return CheckResult(False, str(exc))
    accepted_in: str | None = None
    try:
        async with client_factory(timeout=CHECK_TIMEOUT_S, follow_redirects=False, **client_options(credentials)) as client:
            response = await client.get(url, headers={"Accept": "application/json"})
            if cloud == "hearth":
                return await _check_hearth(client, credentials, response)
            if cloud == "saucelabs" and response.status_code in (401, 403):
                accepted_in = await _accepting_sauce_region(client, credentials, sauce_region(credentials))
    except httpx.HTTPError as exc:
        return CheckResult(False, f"{name} could not be reached ({type(exc).__name__}); check the network or proxy settings")
    if accepted_in is not None:
        return CheckResult(
            False, f"{name} refused the credentials in region {sauce_region(credentials)} (HTTP {response.status_code}) but accepts them in {accepted_in}: choose the region {accepted_in}"
        )
    if cloud == "saucelabs" and response.status_code in (401, 403):
        return CheckResult(False, f"{name} refused the credentials in region {sauce_region(credentials)} (HTTP {response.status_code}): check the user name, access key and region")
    if response.status_code in (401, 403):
        return CheckResult(False, f"{name} refused the credentials (HTTP {response.status_code}): check the user name and access key")
    if response.status_code >= 400:
        return CheckResult(False, f"{name} answered HTTP {response.status_code}")
    return CheckResult(True, f"connected to {name} as {credentials.username}")


def _check_webrouter(credentials: CloudCredentials) -> CheckResult:
    """What can be known about WebRouter without opening a session, which its cloud backends bill for."""
    if not credentials.found:
        return CheckResult(
            False,
            f"no WebRouter backend: set {credentials.username_env} (local needs no key; steel, browserbase, hyperbrowser, anchor or kernel also need {credentials.access_key_env})",
        )
    if importlib.util.find_spec("web_router") is None:
        return CheckResult(False, "WebRouter is not installed: pip install 'testzeus-hercules[webrouter]'")
    if credentials.username == "local":
        return CheckResult(True, "WebRouter will launch a Chromium on this machine (the local backend needs no key)")
    return CheckResult(True, f"WebRouter will use the {credentials.username} backend with the key in {credentials.access_key_env}; it is not verified here, so no billed session starts")


def check_local_webrouter(executable_path: str | None) -> CheckResult:
    """Launch a temporary local Chromium and verify that Playwright can attach."""
    try:
        from playwright.sync_api import sync_playwright
        from web_router import WebRouter
    except ImportError:
        return CheckResult(False, "WebRouter or Playwright could not be imported: pip install 'testzeus-hercules[webrouter]'")

    config = {"local": {"executable_path": executable_path}} if executable_path else None
    failure = "could not start local Chromium through WebRouter; install Chrome or Chromium and check CHROME_PATH if set"
    try:
        with WebRouter(use_environment=False, provider_config=config) as router, router.open_browser("local", timeout=30) as session:
            failure = "Playwright could not connect to local Chromium over CDP"
            with sync_playwright() as playwright:
                playwright.chromium.connect_over_cdp(session.cdp_url, timeout=CHECK_TIMEOUT_S * 1000)
                failure = "could not close the local Chromium check cleanly"
    except Exception:
        # Playwright errors can include the CDP address, which grants control of the session.
        return CheckResult(False, failure)
    return CheckResult(True, "WebRouter launched local Chromium and Playwright connected over CDP")
