"""The platform adapters. Each loads its platform's interface only when a desktop run (or ``hercules doctor``) asks for it."""

from __future__ import annotations

from typing import Mapping

from testzeus_hercules.desktop.contracts import DesktopProvider
from testzeus_hercules.desktop.profiles import EditorProfile

INSTALL_HINT = "install it with: pip install 'testzeus-hercules[desktop]'"


def provider_for(profile: EditorProfile, env: Mapping[str, str]) -> DesktopProvider:
    """The adapter for ``profile``'s platform. Making it touches nothing; :meth:`~DesktopProvider.probe` does."""
    if profile.platform == "linux":
        from testzeus_hercules.desktop.providers.linux import LinuxProvider

        return LinuxProvider(env)
    if profile.platform == "windows":
        from testzeus_hercules.desktop.providers.windows import WindowsProvider

        return WindowsProvider()
    from testzeus_hercules.desktop.providers.macos import MacProvider

    return MacProvider()
