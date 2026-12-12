"""The device and browser clouds Hercules can run exported tests on, and what each supports.

* Hearth (TestZeus's free, self-hosted farm on your own Kubernetes cluster) serves Playwright, Selenium and Appium on
  one URL with one key; Hercules connects the browser itself, as for BrowserStack and TestMu AI. It is the first
  cloud and the recommended one: nothing leaves your network and nothing is billed.
* BrowserStack and TestMu AI (formerly LambdaTest) accept a Playwright connection to a cloud browser over a
  WebSocket, so Hercules runs an exported Playwright (Python) test itself, in the browser they provide.
* Sauce Labs runs Playwright tests only through its own runner, ``saucectl``, which uploads the test project and
  runs it in Sauce's cloud; Hercules hands an exported Playwright Test (TypeScript) project to it.
* WebRouter (https://github.com/Nimbleway/webrouter) opens a Chromium session on the backend you choose (Steel,
  Browserbase, Hyperbrowser, Anchor, Kernel, or ``local``: a Chromium on this machine, no key needed) and Hercules
  connects to it over CDP. It runs web tests only, and needs the ``webrouter`` extra.
* All of them except WebRouter run native app tests through their Appium hubs.

Credentials are read from the environment variables named in ``mobile.<cloud>`` (``username_env``,
``access_key_env``), else from ``<hercules home>/clouds.env`` (see :mod:`testzeus_hercules.clouds.credentials`).
For Hearth the "user name" is the farm's URL (``HEARTH_URL``) and the "access key" is the team's key (``HEARTH_KEY``).
For WebRouter the "user name" is the backend (``WEBROUTER_BROWSER``) and the "access key" is that backend's key
(``WEBROUTER_BROWSER_KEY``), which the ``local`` backend does without.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

CloudId = Literal["hearth", "browserstack", "saucelabs", "testmu", "webrouter"]
CLOUD_IDS: tuple[CloudId, ...] = get_args(CloudId)

WebMode = Literal["connect", "saucectl"]


@dataclass(frozen=True)
class CloudInfo:
    id: CloudId
    name: str
    # How a web test runs on it: Hercules connects the browser itself, or the cloud's own runner runs the test.
    web_mode: WebMode
    website_url: str
    dashboard_url: str
    signup_url: str
    keys_url: str
    # The cloud's own runner for CI, and the file the export writes for it.
    ci_runner: str
    ci_config: str
    # A farm you run yourself: its "user name" is the farm's URL (the dashboard is the farm's own page), the key is the team's.
    self_hosted: bool = False
    # What the cloud's "user name" and "access key" are called to a person.
    identity_label: str = "user name"
    secret_label: str = "access key"
    # User names that need no access key (WebRouter's local backend).
    keyless: tuple[str, ...] = ()
    # Whether the user name is a secret, masked in a cloud run's output (a farm's address or a backend's name is not).
    identity_secret: bool = True
    # Runs native app tests through an Appium hub.
    mobile: bool = True
    # Shown on the app's Integrations screen (WebRouter is command line only until it has its own card there).
    in_app: bool = True


CLOUDS: dict[CloudId, CloudInfo] = {
    "hearth": CloudInfo(
        id="hearth",
        name="Hearth",
        web_mode="connect",
        website_url="https://testzeus.com/hearth",
        dashboard_url="https://testzeus.com/hearth",
        signup_url="https://testzeus.com/hearth",
        keys_url="https://testzeus.com/hearth",
        ci_runner="Playwright (pytest-playwright)",
        ci_config="conftest.py",
        self_hosted=True,
        identity_label="farm URL",
        secret_label="key",
        identity_secret=False,
    ),
    "browserstack": CloudInfo(
        id="browserstack",
        name="BrowserStack",
        web_mode="connect",
        website_url="https://www.browserstack.com",
        dashboard_url="https://automate.browserstack.com/dashboard",
        signup_url="https://www.browserstack.com/users/sign_up",
        keys_url="https://www.browserstack.com/accounts/profile/details",
        ci_runner="BrowserStack SDK (browserstack-sdk pytest)",
        ci_config="browserstack.yml",
    ),
    "saucelabs": CloudInfo(
        id="saucelabs",
        name="Sauce Labs",
        web_mode="saucectl",
        website_url="https://saucelabs.com",
        dashboard_url="https://app.saucelabs.com/dashboard/tests",
        signup_url="https://saucelabs.com/sign-up",
        keys_url="https://app.saucelabs.com/user-settings",
        ci_runner="saucectl",
        ci_config=".sauce/config.yml",
    ),
    "testmu": CloudInfo(
        id="testmu",
        name="TestMu AI",
        web_mode="connect",
        website_url="https://www.testmuai.com",
        dashboard_url="https://automation.lambdatest.com/build",
        signup_url="https://accounts.lambdatest.com/register",
        keys_url="https://accounts.lambdatest.com/security",
        ci_runner="HyperExecute (hyperexecute CLI)",
        ci_config="hyperexecute.yaml",
    ),
    "webrouter": CloudInfo(
        id="webrouter",
        name="WebRouter",
        web_mode="connect",
        website_url="https://github.com/Nimbleway/webrouter",
        dashboard_url="https://docs.webrouter.net/browser",
        signup_url="https://docs.webrouter.net/browser",
        keys_url="https://docs.webrouter.net/browser",
        ci_runner="Playwright (pytest-playwright)",
        ci_config="conftest.py",
        identity_label="backend",
        secret_label="backend key",
        keyless=("local",),
        identity_secret=False,
        mobile=False,
        in_app=False,
    ),
}

# WebRouter's browser backends; ``local`` launches a Chromium on this machine and needs no key.
WEBROUTER_BACKENDS = ("local", "steel", "browserbase", "hyperbrowser", "anchor", "kernel")


APP_CLOUD_IDS: tuple[CloudId, ...] = tuple(cloud for cloud in CLOUD_IDS if CLOUDS[cloud].in_app)


def cloud_info(cloud: str) -> CloudInfo:
    """The cloud named ``cloud``; ValueError for an unknown name."""
    try:
        return CLOUDS[cloud]  # type: ignore[index]
    except KeyError:
        raise ValueError(f"unknown cloud {cloud!r}; use one of {', '.join(CLOUD_IDS)}") from None
