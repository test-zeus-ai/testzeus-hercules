"""The approved editors: which app a desktop profile names on each platform, and what is known about it.

A case names a profile, never an application, a path, a shortcut or a position. Profiles ship with Hercules, so a
case file cannot make a run start another program.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from typing import Literal, Mapping

Platform = Literal["windows", "macos", "linux"]
# live: the adapter has run the whole scenario on this editor. untested: written against the platform's documented
# interface and contract-tested with a fake; nobody has run it on a real desktop yet.
Qualification = Literal["live", "untested"]


@dataclass(frozen=True)
class EditorProfile:
    """One editor on one platform."""

    platform: Platform
    app_id: str
    app_name: str
    baseline: str
    interface: str
    qualification: Qualification
    # The editor keeps the file's final newline to itself: its text ends one newline earlier than the file.
    hides_final_newline: bool = False


PROFILES: Mapping[str, Mapping[Platform, EditorProfile]] = {
    "native-editor": {
        "windows": EditorProfile("windows", "notepad", "Notepad", "Windows 11 x64", "Microsoft UI Automation", "untested"),
        "macos": EditorProfile("macos", "com.apple.TextEdit", "TextEdit", "macOS 26, Apple silicon", "Apple Accessibility", "untested"),
        "linux": EditorProfile("linux", "org.gnome.TextEditor", "GNOME Text Editor", "Ubuntu 24.04 LTS x64, GNOME on Wayland", "AT-SPI2", "live", hides_final_newline=True),
    }
}


class ProfileError(ValueError):
    """The profile is not available here; the message is safe to show."""


def current_platform(name: str | None = None) -> Platform | None:
    value = name if name is not None else sys.platform
    if value == "win32":
        return "windows"
    if value == "darwin":
        return "macos"
    return "linux" if value.startswith("linux") else None


def resolve_profile(name: str, platform: Platform | None = None) -> EditorProfile:
    """The editor profile ``name`` means on this platform (or ``platform``)."""
    editors = PROFILES.get(name)
    if editors is None:
        raise ProfileError(f"unknown desktop profile {name!r}; available: {', '.join(sorted(PROFILES))}")
    here = platform or current_platform()
    if here is None or here not in editors:
        raise ProfileError(f"desktop profile {name!r} has no editor for this platform ({here or sys.platform})")
    return editors[here]


def profile_hash(profile: EditorProfile) -> str:
    return hashlib.sha256(json.dumps(asdict(profile), sort_keys=True).encode("utf-8")).hexdigest()
