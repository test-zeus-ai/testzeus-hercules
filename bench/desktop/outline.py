"""Show how this machine's editor looks to the adapter: the controls of one throwaway document's window.

    python bench/desktop/outline.py

Use it when the smoke test fails on a new machine or editor version. It opens a new document in the text editor, prints what the
platform's accessibility interface says about that window and its menus, and leaves the window open. On
Windows it opens the File menu and closes it again. Nothing is typed or chosen, and other windows are not read.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from testzeus_hercules.desktop.contracts import DesktopError  # noqa: E402
from testzeus_hercules.desktop.profiles import resolve_profile  # noqa: E402
from testzeus_hercules.desktop.providers import provider_for  # noqa: E402

TEXT = "first line\nsecond line\n"
_MAX = 250


def _mac(provider: Any) -> None:
    ax, pid = provider._connect(), None
    from testzeus_hercules.desktop.providers.macos import BUNDLE, AxGone

    pid = ax.pid(BUNDLE)
    print("process", pid, "trusted", ax.trusted(), "locked", ax.locked())
    if pid is None:
        return
    app = ax.application(pid)

    def read(element: Any, name: str) -> Any:
        try:
            return ax.get(element, name)
        except AxGone as exc:
            return f"<{exc}>"

    print("frontmost", read(app, "AXFrontmost"), "windows", len(read(app, "AXWindows") or ()))
    for window in provider._ours(ax, app):
        queue = [(window, 0)]
        for _ in range(_MAX):
            if not queue:
                break
            element, depth = queue.pop(0)
            value = read(element, "AXValue")
            shown = f" value={value!r}"[:80] if value is not None else ""
            print("  " * depth + f"{read(element, 'AXRole')} {read(element, 'AXSubrole')} {read(element, 'AXTitle')!r}{shown}")
            queue = [(child, depth + 1) for child in read(element, "AXChildren") or () if not isinstance(child, str)] + queue
    for menu in read(read(app, "AXMenuBar"), "AXChildren") or ():
        if read(menu, "AXTitle") == "File":
            for group in read(menu, "AXChildren") or ():
                print("File menu:", [(read(item, "AXTitle"), read(item, "AXEnabled")) for item in read(group, "AXChildren") or ()])


def _windows(provider: Any, name: str) -> None:
    from testzeus_hercules.desktop.providers.windows import _ROLES, UiGone

    ui = provider._connect()
    mine = [window for window in ui.windows() if window.class_name == "Notepad" or Path(name).stem in window.name]
    print("windows that may hold the document", [(window.class_name, window.handle, window.handle == ui.foreground()) for window in mine])
    for window in mine:
        for kind in (50010, 50009, 50011, 50018, 50019, 50000, 50004, 50030, 50032, 50033):
            try:
                found = window.find([kind])
            except UiGone as exc:
                print(kind, "gone", exc)
                continue
            for item in found[:_MAX]:
                text = item.text() if kind in (50004, 50030) else None
                print(
                    f"  {_ROLES.get(kind, kind)} {item.class_name!r} {item.name!r} handle={item.handle} offscreen={item.offscreen} selected={item.selected()}"
                    + (f" text={text!r}" if text is not None else "")
                )
        menus = [item for item in window.find([50011]) if item.name == "File"]
        if menus:
            try:
                print("File menu: expanded", menus[0].expand())
            except UiGone as exc:
                print("File menu: not expanded", exc)
            time.sleep(1)
            for other in ui.windows():
                if other.pid == window.pid or other.class_name in ("#32768", "PopupHost"):
                    print("  ", other.class_name, repr(other.name), "same process" if other.pid == window.pid else "another process", [item.name for item in other.find([50011])])
            menus[0].collapse()


def main() -> int:
    profile = resolve_profile("native-editor")
    provider: Any = provider_for(profile, dict(os.environ))
    for check in provider.probe().checks:
        print("ok     " if check.ok else "PROBLEM", check.detail)
    folder = Path(tempfile.mkdtemp(prefix="hercules-outline-")).resolve()
    path = folder / "outline-a1b2c3.txt"
    path.write_bytes(TEXT.encode("utf-8"))
    (folder / "editor").mkdir()
    provider.launch(path, folder / "editor")
    deadline, last = time.monotonic() + 30, ""
    while time.monotonic() < deadline:
        try:
            seen = provider.observe()
            now = f"alive={seen.alive} ours={seen.document == str(path)} front={seen.foreground} dialog={seen.modal!r} ambiguous={seen.ambiguous!r} text={seen.text!r}"
        except DesktopError as exc:
            seen, now = None, f"{type(exc).__name__}: {exc}"
        if now != last:
            print(f"{30 - (deadline - time.monotonic()):5.1f} s  {now}")
            last = now
        if seen is not None and seen.text is not None and seen.foreground:
            break
        time.sleep(0.25)
    if profile.platform == "macos":
        _mac(provider)
    elif profile.platform == "windows":
        _windows(provider, path.name)
    elif seen is not None:
        for control in seen.controls:
            print(" ", control.role, repr(control.name), ", ".join(control.actions))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
