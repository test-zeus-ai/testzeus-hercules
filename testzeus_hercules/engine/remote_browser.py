"""A run's browser on a remote Chromium, reached over the Chrome DevTools Protocol (CDP).

Set ``HERCULES_CDP_ENDPOINT`` (or ``CDP_ENDPOINT_URL``, the v1 name) to a CDP address, for example a hosted browser
such as Browser Use (``wss://connect.browser-use.com?apiKey=...``), Browserbase or Anchor Browser, or a Chromium you
started with ``--remote-debugging-port``. The run then connects to that browser instead of launching one.

The address usually carries a key, so it is a secret: it is never logged, recorded or shown. Messages name only its
scheme and host. A remote browser renders the app on someone else's machine, so the ``local`` egress policy allows
only an address on this machine or in ``egress.local_hosts``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

from testzeus_hercules.engine.browser_launch import BrowserLaunch, BrowserSetupError
from testzeus_hercules.llm.providers import is_local_url

__all__ = [
    "CDP_ENDPOINT_ENV",
    "CDP_ENDPOINT_V1_ENV",
    "cdp_endpoint",
    "connect_remote",
    "egress_problem",
    "endpoint_label",
]

CDP_ENDPOINT_ENV = "HERCULES_CDP_ENDPOINT"
CDP_ENDPOINT_V1_ENV = "CDP_ENDPOINT_URL"
CDP_SCHEMES = frozenset({"ws", "wss", "http", "https"})
CONNECT_TIMEOUT_MS = 60_000

# Launch settings that only mean something when Hercules starts the browser itself. `headless` is left out: a remote
# browser is whatever its host made it. `executable_path` comes from HERCULES_CHROMIUM, which a remote run ignores.
_IGNORED_LAUNCH = frozenset({"headless", "executable_path"})


def cdp_endpoint(env: Mapping[str, str]) -> str | None:
    """The remote browser's CDP address from the run's environment, or None to launch a local browser."""
    for name in (CDP_ENDPOINT_ENV, CDP_ENDPOINT_V1_ENV):
        value = (env.get(name) or "").strip()
        if value:
            return value
    return None


def _parts(endpoint: str) -> tuple[str, str]:
    """The address's scheme and host ("" for each when it cannot be read)."""
    try:
        parts = urlsplit(endpoint)
        return parts.scheme.lower(), parts.hostname or ""
    except ValueError:
        return "", ""


def endpoint_label(endpoint: str) -> str:
    """``scheme://host`` of the address: safe to show, since the key is in its path, query or user part."""
    scheme, host = _parts(endpoint)
    return f"{scheme or '?'}://{host or '?'}"


def egress_problem(endpoint: str, policy: str, local_hosts: Iterable[str]) -> str | None:
    """Why the egress policy forbids this remote browser, or None when it may be used."""
    if policy != "local" or is_local_url(endpoint, local_hosts):
        return None
    return (
        f"egress policy 'local' forbids a remote browser ({endpoint_label(endpoint)} renders the app off this machine); "
        f"allow it with egress.policy: hybrid-text (or hybrid), or unset {CDP_ENDPOINT_ENV}"
    )


async def connect_remote(playwright: Any, endpoint: str, setup: BrowserLaunch) -> Any:
    """Connect to the remote Chromium; raises :class:`BrowserSetupError` (with no secret in it) when it cannot."""
    scheme, host = _parts(endpoint)
    if scheme not in CDP_SCHEMES or not host:
        raise BrowserSetupError(f"{CDP_ENDPOINT_ENV} must be a ws://, wss://, http:// or https:// address")
    if setup.engine != "chromium":
        raise BrowserSetupError(f"a remote browser ({CDP_ENDPOINT_ENV}) is Chromium only; this case asks for {setup.engine}")
    unsupported = sorted(set(setup.launch) - _IGNORED_LAUNCH)
    if unsupported:
        names = ", ".join(unsupported)
        raise BrowserSetupError(f"a remote browser ({CDP_ENDPOINT_ENV}) is already running, so these browser_options launch settings cannot apply: {names}")
    try:
        return await playwright.chromium.connect_over_cdp(endpoint, timeout=CONNECT_TIMEOUT_MS)
    except Exception as exc:  # Playwright's message can quote the address, key and all: name only the host
        raise BrowserSetupError(f"could not connect to the remote browser at {endpoint_label(endpoint)} over CDP ({type(exc).__name__})") from None
