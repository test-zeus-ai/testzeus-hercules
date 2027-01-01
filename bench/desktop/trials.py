"""The desktop preview's release trials, on this machine's real editor (see docs/guide/desktop-testing.md).

    python bench/desktop/trials.py smoke                   # start here on a new machine: about a minute, on every platform
    python bench/desktop/trials.py flows     [--each 10]   # both flows: fresh, with the tester's own tab open, at another scale
    python bench/desktop/trials.py faults    [--each 5]    # five injected faults: none may pass
    python bench/desktop/trials.py takeovers [--each 5]    # six ways to take the desktop back: nothing may be sent after one

The steps' reading is written out here instead of asking a model, so these trials measure the adapter and the guards.
How reliably a model reads the steps is measured separately. Run it from a terminal in the desktop session, and leave the
desktop alone meanwhile. The editors it starts are its own, and are ended after each trial.

On Linux, all but ``smoke`` need a throwaway GNOME session started with ``--unsafe-mode``: that is how a script can take the focus away.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.v2.fixtures import fake_desktop as desk  # noqa: E402
from testzeus_hercules.cases.gherkin import compile_feature  # noqa: E402
from testzeus_hercules.cases.models import EnvironmentRef  # noqa: E402
from testzeus_hercules.decide.backends.stub import StubDecider  # noqa: E402
from testzeus_hercules.desktop.contracts import NotInFront, Observation, Probe  # noqa: E402
from testzeus_hercules.desktop.grant import DesktopGrant  # noqa: E402
from testzeus_hercules.desktop.lock import lock_path  # noqa: E402
from testzeus_hercules.desktop.profiles import resolve_profile  # noqa: E402
from testzeus_hercules.desktop.providers import provider_for  # noqa: E402
from testzeus_hercules.desktop.session import DesktopLimits  # noqa: E402
from testzeus_hercules.engine.run_graph import RunDeps, run_case  # noqa: E402
from testzeus_hercules.kernel.run_context import RunContext  # noqa: E402
from testzeus_hercules.kernel.settings import Settings  # noqa: E402

FLOWS = {"ticket": (desk.TICKET, desk.TICKET_READING), "ticket-handover": (desk.HANDOVER, desk.HANDOVER_READING)}
NOTES = "SENTINEL-4417 the tester's own notes\n"
# The trials' own editor opens in under a second on Linux; on a new machine the first start of an app may take a while.
OPEN_S = 5.0 if sys.platform == "linux" else 12.0
# --throwaway: a hosted test machine may be a server with an administrator account only. Hercules itself always refuses both.
THROWAWAY = False
Hook = Callable[["Hooked"], None]


class Interpreter:
    model_id = "written-out"

    def __init__(self, model: object) -> None:
        self.model = model


def _for_throwaway(probed: Probe) -> Probe:
    return replace(probed, checks=tuple(check for check in probed.checks if check.name not in ("user", "system")))


def _window_in_front(editor: int | None) -> str:
    """Windows: the kind of window that has the focus, and whether it is the editor's own."""
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    handle, name, owner = user32.GetForegroundWindow(), ctypes.create_unicode_buffer(256), ctypes.c_ulong()
    user32.GetClassNameW(ctypes.c_void_p(handle), name, 256)
    user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(owner))
    return f"{name.value or 'none'} ({'the editor' if owner.value == editor else 'another program'})"


def _front_on_mac(inner: Any) -> str:
    """macOS: which app is in front after the adapter refused to act, and whether TextEdit comes back by itself."""
    from testzeus_hercules.desktop.providers.macos import BUNDLE

    ax, began, looks = inner._connect(), time.monotonic(), []
    while time.monotonic() - began < 1.5:
        pid = ax.pid(BUNDLE)
        looks.append("x" if pid is not None and ax.get(ax.application(pid), "AXFrontmost") else ".")
        if len(looks) == 1:
            front = subprocess.run(["/usr/bin/lsappinfo", "front"], capture_output=True, text=True, timeout=10).stdout.strip()
            named = subprocess.run(["/usr/bin/lsappinfo", "info", "-only", "bundleid", front], capture_output=True, text=True, timeout=10).stdout.strip()
        time.sleep(0.05)
    return f"{named or front or 'no app'}; TextEdit in front every 50 ms after: {''.join(looks)}"


class Hooked:
    """The real adapter, with something happening right after one of its calls."""

    def __init__(self, inner: Any, after: dict[str, Hook] | None = None, see: Callable[[Hooked, Observation], Observation] | None = None) -> None:
        self.inner, self.after, self.see = inner, after or {}, see
        self.counts: dict[str, int] = {}
        self.grant: DesktopGrant | None = None
        self.seen: Observation | None = None
        self.focus_went_to: list[str] = []

    def __getattr__(self, name: str) -> Any:
        target = getattr(self.inner, name)
        if name == "probe" and THROWAWAY:
            return lambda: _for_throwaway(target())
        if name not in ("launch", "replace", "save", "close_document"):
            return target

        def call(*args: Any) -> Any:
            try:
                answer = target(*args)
            except NotInFront:
                if sys.platform == "darwin":
                    self.focus_went_to.append(_front_on_mac(self.inner))
                raise
            self.counts[name] = self.counts.get(name, 0) + 1
            hook = self.after.get(f"{name}{self.counts[name]}")
            if hook is not None:
                hook(self)
            return answer

        return call

    def observe(self) -> Observation:
        seen = self.inner.observe()
        if sys.platform == "win32" and seen.window is not None and not seen.foreground:
            self.focus_went_to.append(_window_in_front(seen.pid))
        self.seen = self.see(self, seen) if self.see is not None else seen
        return self.seen


class Trial:
    """One run, and what is left of it."""

    def __init__(self, project: Path, flow: str = "ticket", *, after: dict[str, Hook] | None = None, see: Any = None) -> None:
        text, reading = FLOWS[flow]
        case = compile_feature(text).model_copy(update={"environment": EnvironmentRef.model_validate({"desktop": {"profile": "native-editor", "fixture": flow}})})
        env, profile = dict(os.environ), resolve_profile("native-editor")
        settings = Settings.load(project, env={"HERCULES_HOME": str(project / "home"), "HERCULES_DESKTOP": "1", "HERCULES_TELEMETRY": "0"})
        ctx = RunContext.create(settings)
        self.hooked = Hooked(provider_for(profile, env), after, see)
        self.grant = self.hooked.grant = desk.grant_for(self.hooked, lock_path(env), limits=DesktopLimits(open_s=OPEN_S, action_s=5.0), profile=profile)
        self.model = desk.ScriptedReader(reading)
        began = time.monotonic()
        deps = RunDeps(decider=StubDecider(), interpreter=Interpreter(self.model), desktop=self.grant)  # type: ignore[arg-type]
        self.result = asyncio.run(run_case(case, ctx, deps))
        self.seconds = time.monotonic() - began
        self.dir = ctx.paths.run_dir(ctx.run_id)
        self.record = json.loads((self.dir / "desktop.json").read_text(encoding="utf-8"))
        process = getattr(self.hooked.inner, "_process", None)
        if process is not None and process.poll() is None:  # left open on purpose: it is this script's to end
            process.terminate()
            process.wait(5)

    @property
    def sent(self) -> list[str]:
        return [entry["operation"] for entry in self.record["dispatches"] if entry["outcome"] not in ("not_sent", "not_needed")]

    @property
    def failing(self) -> Any:
        return next((step for step in self.result.steps if step.status not in ("passed", "skipped")), None)

    def leaks(self) -> bool:
        text = json.dumps(self.model.requests) + "".join(path.read_text(encoding="utf-8", errors="replace") for path in self.dir.rglob("*") if path.is_file())
        return "SENTINEL-4417" in text


# ---------------------------------------------------------------------- the throwaway GNOME session


def shell(script: str) -> str:
    """Run JavaScript in GNOME Shell (needs ``--unsafe-mode``)."""
    command = ["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/Shell", "--method", "org.gnome.Shell.Eval", script]
    done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    if not done.stdout.startswith("(true"):
        raise SystemExit(f"GNOME Shell refused a script: start the session with --unsafe-mode ({done.stdout or done.stderr})")
    return done.stdout.strip()


def window_action(hooked: Hooked, action: str) -> None:
    """Do something in the run's own window, as the tester might."""
    provider = hooked.inner
    window = (provider._name, provider.observe().window)
    provider._bus.call(window, "org.a11y.atspi.Action", "DoAction", "i", (provider._actions(window).index(action),))
    time.sleep(0.3)


class Tester:
    """The tester's own editor, with an unrelated tab open, and everything of theirs that must stay as it is."""

    def __init__(self, folder: Path) -> None:
        self.notes = folder / "notes.txt"
        self.notes.write_text(NOTES, encoding="utf-8")
        self.process: subprocess.Popen[bytes] | None = None
        self.state: dict[str, str] = {}

    def open(self) -> None:
        self.process = subprocess.Popen(["gnome-text-editor", str(self.notes)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 15
        while "notes.txt" not in shell("global.get_window_actors().map(a => a.meta_window.title).join('|')"):
            if time.monotonic() > deadline:
                raise SystemExit("the tester's editor did not open")
            time.sleep(0.1)
        saved = Path(os.environ["HOME"]) / ".local/share/org.gnome.TextEditor/session.gvariant"
        before = saved.stat().st_mtime_ns if saved.is_file() else 0
        while not saved.is_file() or saved.stat().st_mtime_ns == before:  # the editor saves its session once it has opened
            if time.monotonic() > deadline:
                break
            time.sleep(0.2)
        time.sleep(0.5)
        self.state = self.snapshot()

    def snapshot(self) -> dict[str, str]:
        """Their file, saved session, drafts, recent files, settings, clipboard and window, as hashes."""
        home = Path(os.environ["HOME"])
        files = [self.notes, *sorted((home / ".local/share/org.gnome.TextEditor").rglob("*")), home / ".config/dconf/user"]
        found = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in files if path.is_file()}
        found["windows"] = shell(f"global.get_window_actors().map(a => a.meta_window).filter(w => w.get_pid() == {self.process.pid if self.process else 0}).map(w => w.title).join('|')")
        found["clipboard"] = shell("imports.gi.St.Clipboard.get_default().get_mimetypes(imports.gi.St.ClipboardType.CLIPBOARD).join('|')")
        return found

    def changed(self) -> list[str]:
        now = self.snapshot()
        return [name for name in sorted(set(self.state) | set(now)) if self.state.get(name) != now.get(name)]

    def fresh(self) -> None:
        """Every run has an editor of its own here."""

    def take_focus(self, _: Hooked | None = None) -> None:
        assert self.process is not None
        shell(f"global.get_window_actors().map(a => a.meta_window).find(w => w.get_pid() == {self.process.pid}).activate(global.get_current_time()); 1")
        time.sleep(0.3)

    def close(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(5)
            self.process = None


class SharedEditorTester:
    """The tester on Windows and macOS, where the run uses the editor they already have open: their own document must stay
    open and as it is. Starting afresh ends the editor, so this is for a throwaway machine only (``--throwaway``)."""

    def __init__(self, folder: Path) -> None:
        self.notes = folder / "notes-4417.txt"
        self.notes.write_bytes(NOTES.encode("utf-8"))
        self.mac = sys.platform == "darwin"
        self.provider: Any = provider_for(resolve_profile("native-editor"), dict(os.environ))
        self.clipboard = "SENTINEL-4417 on the clipboard"
        self._run(["pbcopy"] if self.mac else ["clip"], input=self.clipboard)

    @staticmethod
    def _run(command: list[str], **options: Any) -> str:
        # PowerShell may take a minute to start on a busy hosted machine.
        return subprocess.run(command, capture_output=True, text=True, timeout=120, **options).stdout.strip()

    def fresh(self) -> None:
        for name in ("TextEdit", "Calculator") if self.mac else ("notepad.exe", "charmap.exe"):
            self._run(["pkill", "-x", name] if self.mac else ["taskkill", "/F", "/IM", name])
        time.sleep(1)

    def show(self, _: Hooked | None = None) -> None:
        """Bring the tester's own document to the front, as opening it again does."""
        from testzeus_hercules.desktop.providers.macos import BUNDLE

        interface = self.provider._connect()
        interface.open(BUNDLE, self.notes) if self.mac else interface.open(self.notes)
        time.sleep(1.5)

    def open(self) -> None:
        self.fresh()
        self.show()

    def take_focus(self, _: Hooked | None = None) -> None:
        self._run(["open", "-a", "Calculator"]) if self.mac else subprocess.Popen(["charmap.exe"])
        time.sleep(1.5)

    def _shown(self) -> str:
        """How the tester's document is open now: ``open``, ``changed`` or ``closed``."""
        interface = self.provider._connect()
        if self.mac:
            from testzeus_hercules.desktop.providers.macos import BUNDLE

            pid = interface.pid(BUNDLE)
            windows = interface.get(interface.application(pid), "AXWindows") or () if pid is not None else ()
            return "open" if any(str(interface.get(window, "AXDocument") or "").endswith(self.notes.name) for window in windows) else "closed"
        for window in interface.windows():
            if window.class_name == "Notepad":
                for name in [window.name, *(tab.name for tab in window.find([50019]))]:
                    if self.notes.name in name:
                        return "changed" if name.startswith("*") or "Modified" in name.replace("Unmodified", "") else "open"
        return "closed"

    def changed(self) -> list[str]:
        found = []
        if self.notes.read_bytes() != NOTES.encode("utf-8"):
            found.append("their file")
        if self._shown() != "open":
            found.append(f"their document is {self._shown()}")
        if self._run(["pbpaste"] if self.mac else ["powershell", "-NoProfile", "-Command", "Get-Clipboard"]) != self.clipboard:
            found.append("the clipboard")
        return found

    def open_dialog(self, hooked: Hooked) -> None:
        """Open one of the editor's own dialogs over the run's document."""
        provider = hooked.inner
        interface = provider._connect()
        if self.mac:
            from testzeus_hercules.desktop.providers.macos import BUNDLE

            bar = interface.get(interface.application(interface.pid(BUNDLE)), "AXMenuBar")
            menus = [menu for menu in interface.get(bar, "AXChildren") if interface.get(menu, "AXTitle") == "File"]
            items = [item for menu in menus for group in interface.get(menu, "AXChildren") for item in interface.get(group, "AXChildren")]
            interface.press(next(item for item in items if interface.get(item, "AXTitle") == "Save As…"))
        else:
            window = provider._find(interface)
            next(item for item in window.find([50011]) if item.name == "File").expand()
            time.sleep(1)
            next(item for item in window.find([50011]) if item.name.lower().startswith("page setup")).invoke()
        time.sleep(1.5)

    def close(self) -> None:
        self.fresh()


def set_scale(scale: float) -> None:
    """Set the one display's scale for this session only."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    address = DBusAddress("/org/gnome/Mutter/DisplayConfig", bus_name="org.gnome.Mutter.DisplayConfig", interface="org.gnome.Mutter.DisplayConfig")
    with open_dbus_connection("SESSION") as bus:
        serial, monitors, _, _ = bus.send_and_get_reply(new_method_call(address, "GetCurrentState")).body
        connector, mode = monitors[0][0][0], next(item for item in monitors[0][1] if item[6].get("is-current"))
        nearest = min(mode[5], key=lambda item: abs(item - scale))
        layout = [(0, 0, nearest, 0, True, [(connector, mode[0], {})])]
        reply = bus.send_and_get_reply(new_method_call(address, "ApplyMonitorsConfig", "uua(iiduba(ssa{sv}))a{sv}", (serial, 1, layout, {})))
        if reply.header.message_type.name == "error":
            raise SystemExit(f"the display scale could not be set: {reply.body}")
    time.sleep(1)


# ---------------------------------------------------------------------- the trials


def _say(line: str) -> None:
    print(line, flush=True)


def flows(each: int, project: Path, tester: Tester | SharedEditorTester, conditions: Sequence[str] = ("fresh", "warm", "scaled"), only: Sequence[str] = ()) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for condition in conditions:
        if condition == "warm":
            tester.open()
        if condition == "scaled":
            set_scale(2.0)
        for flow in only or FLOWS:
            entry = report.setdefault(flow, {"passed": 0, "of": 0, "seconds": [], "retries": 0, "disturbed": [], "leaks": 0, "problems": []})
            for _ in range(each):
                if condition == "fresh":
                    tester.fresh()
                trial = Trial(project, flow)
                entry["of"] += 1
                entry["passed"] += trial.result.status == "passed"
                entry["seconds"].append(round(trial.seconds, 3))
                unsent = [item for item in trial.record["dispatches"] if item["outcome"] == "not_sent"]
                entry["retries"] += len(unsent)
                entry.setdefault("not_sent", []).extend(f"{item['operation']}: {item.get('why')}" for item in unsent)
                entry["leaks"] += trial.leaks()
                if trial.result.status != "passed":
                    went = f" [focus: {', '.join(dict.fromkeys(trial.hooked.focus_went_to[-5:]))}]" if trial.hooked.focus_went_to else ""
                    entry["problems"].append(f"{condition}: {trial.failing.actual if trial.failing else trial.result.hints[:1]}{went}")
                if condition == "warm":
                    entry["disturbed"] += tester.changed()
            _say(f"{condition:7} {flow:16} {entry['passed']}/{entry['of']} so far")
        if condition == "warm":
            tester.close()
        if condition == "scaled":
            set_scale(1.0)
    for entry in report.values():
        seconds = entry.pop("seconds")
        entry.update(first_s=seconds[0], median_s=round(statistics.median(seconds), 2), p95_s=round(sorted(seconds)[max(0, int(len(seconds) * 0.95) - 1)], 2))
    return report


def _reopened(hooked: Hooked) -> bool:
    return hooked.counts.get("launch", 0) == 2


FAULTS: dict[str, dict[str, Any]] = {
    "stale disk content": {"after": {"close_document1": lambda hooked: hooked.inner._path.write_text(desk.TICKET_BEFORE, encoding="utf-8")}},
    "wrong owner": {"see": lambda hooked, seen: replace(seen, document="/elsewhere/other.txt") if _reopened(hooked) and seen.document else seen},
    "truncated text": {"after": {"close_document1": lambda hooked: hooked.inner._path.write_text("Ticket: TZ-1042\nStatus: Reso", encoding="utf-8")}},
    "missing UI read": {"see": lambda hooked, seen: replace(seen, text=None) if _reopened(hooked) else seen},
    "stale tab": {"after": {"save1": lambda hooked: window_action(hooked, "session.new-draft")}},
}


def faults(each: int, project: Path, tester: Tester | SharedEditorTester) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for name, fault in FAULTS.items():
        if name == "stale tab" and sys.platform != "linux":  # taken over by a tab: see takeovers
            continue
        trials = []
        for _ in range(each):
            tester.fresh()
            trials.append(Trial(project, **fault))
        report[name] = {
            "passed": sum(trial.result.status == "passed" for trial in trials),
            "of": len(trials),
            "found_at": sorted({f"step {trial.failing.index} ({trial.failing.status}): {trial.failing.actual}" if trial.failing else str(trial.result.hints) for trial in trials}),
        }
        _say(f"{name:20} false passes {report[name]['passed']}/{each}")
    return report


def takeovers(each: int, project: Path, tester: Tester | SharedEditorTester) -> dict[str, Any]:
    tester.open()
    refused: list[bool] = []

    def second_run(_: Hooked) -> None:
        import threading

        other: list[Trial] = []
        thread = threading.Thread(target=lambda: other.append(Trial(project / "second")))
        thread.start()
        thread.join(30)
        refused.append(bool(other) and other[0].result.status == "error" and not other[0].record["dispatches"])

    kinds: dict[str, dict[str, Hook]] = {
        "focus theft": {"replace1": tester.take_focus},
        "tab switch": {"replace1": lambda hooked: window_action(hooked, "session.new-draft")},
        "manual Stop": {"replace1": lambda hooked: hooked.grant.gate.stop("stopped by the tester (Stop)")},  # type: ignore[union-attr]
        "unexpected dialog": {"replace1": lambda hooked: window_action(hooked, "win.close-current-page")},
        "permission revoked": {"replace1": lambda hooked: hooked.inner._bus.close()},
        "second run": {"replace1": second_run},
    }
    if isinstance(tester, SharedEditorTester):
        kinds["tab switch"] = {"replace1": tester.show}
        kinds["unexpected dialog"] = {"replace1": tester.open_dialog}
        if tester.mac:
            kinds["permission revoked"] = {"replace1": lambda hooked: setattr(hooked.inner._ax, "trusted", lambda: False)}
        else:
            del kinds["permission revoked"]  # UI Automation needs none
    report: dict[str, Any] = {}
    for name, after in kinds.items():
        entry: dict[str, Any] = {"of": each, "sent_after": 0, "wrote_file": 0, "false_passes": 0, "disturbed": [], "slowest_stop_ms": 0, "said": set()}
        for _ in range(each):
            if isinstance(tester, SharedEditorTester):  # the trial before left its document open
                tester.open()
            trial = Trial(project, after=after)
            if name == "second run":  # the first run goes on undisturbed; the second sends nothing
                entry["false_passes"] += not refused[-1] or trial.result.status != "passed"
                entry["said"].add("the second run was refused; the first passed" if refused[-1] and trial.result.status == "passed" else f"first: {trial.result.summary_text()}")
                continue
            if "replace" not in trial.sent:  # the trial is about what happens after the edit, so this one says nothing
                entry.setdefault("not_reached", []).append(f"{trial.failing.actual if trial.failing else trial.result.hints}"[:300])
                continue
            entry["sent_after"] += len(trial.sent) - trial.sent.index("replace") - 1
            wrote = next((trial.dir / "desktop").glob("*.txt")).read_text(encoding="utf-8") != desk.TICKET_BEFORE
            if wrote and sys.platform == "darwin" and trial.sent[-1] == "replace":  # TextEdit saves by itself when it loses the focus
                entry["autosaved"] = entry.get("autosaved", 0) + 1
            else:
                entry["wrote_file"] += wrote
            entry["false_passes"] += trial.result.status == "passed"
            entry["slowest_stop_ms"] = max(entry["slowest_stop_ms"], trial.record["acknowledged_ms"] or 0)
            entry["disturbed"] += tester.changed()
            entry["said"].add(f"{trial.result.status}: {trial.failing.actual if trial.failing else trial.record['shut']}"[:160])
        entry["said"] = sorted(entry["said"])
        report[name] = entry
        _say(
            f"{name:20} sent after {entry['sent_after']}, files written {entry['wrote_file']}, false passes {entry['false_passes']}, disturbed {len(entry['disturbed'])}"
            + (f", not reached {len(entry['not_reached'])}" if "not_reached" in entry else "")
        )
    tester.close()
    return report


def smoke(project: Path) -> tuple[dict[str, Any], bool]:
    """The essentials, once each: the machine, the Stop control, both flows, a stale file, and Stop in the middle of a run."""
    from testzeus_hercules.desktop.contracts import DesktopError
    from testzeus_hercules.desktop.stop import stop_control

    profile = resolve_profile("native-editor")
    provider = provider_for(profile, dict(os.environ))
    probed = _for_throwaway(provider.probe()) if THROWAWAY else provider.probe()
    provider.detach()
    report: dict[str, Any] = {"machine": [f"{'ok' if check.ok else 'PROBLEM'}: {check.detail}{f' (fix: {check.fix})' if check.fix else ''}" for check in probed.checks]}
    if probed.problems:
        return report, False
    stop = stop_control(profile.platform)
    try:
        report["stop control"] = f"ok: {stop.show(lambda reason: None)}"
        time.sleep(2)
    except DesktopError as exc:
        report["stop control"] = f"PROBLEM: {exc}"
    finally:
        stop.hide()
    stale = FAULTS["stale disk content"]
    stopped: dict[str, Any] = {"after": {"replace1": lambda hooked: hooked.grant.gate.stop("stopped by the tester (Stop)")}}
    wanted = (("ticket", "passed", {}), ("ticket-handover", "passed", {"flow": "ticket-handover"}), ("stale file is caught", "failed", stale), ("stop", "cancelled", stopped))
    good = report["stop control"].startswith("ok")
    for name, status, options in wanted:
        trial = Trial(project, **options)
        right = trial.result.status == status and (status != "cancelled" or trial.sent[-1:] == ["replace"])
        if status == "failed":  # for the right reason: what came back is the old text
            right = right and "Status: Open" in str(trial.failing.actual if trial.failing else "")
        good = good and right
        entry: dict[str, Any] = {"ok": right, "status": trial.result.status, "seconds": round(trial.seconds, 1)}
        if not right:
            entry.update(
                steps=[f"{step.index} {step.status}: {step.actual}" for step in trial.result.steps if step.status != "skipped"], hints=trial.result.hints, dispatches=trial.record["dispatches"]
            )
        elif trial.record["left_open"]:
            entry["left open"] = "on purpose: close it without saving"
        report[name] = entry
        _say(f"{'ok  ' if right else 'FAIL'} {name}: {trial.result.status}")
    return report, good


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("suite", choices=("smoke", "flows", "faults", "takeovers"))
    parser.add_argument("--each", type=int, default=None)
    parser.add_argument("--condition", choices=("fresh", "warm", "scaled"), default=None, help="flows: only this one (each can run in a session of its own)")
    parser.add_argument("--flow", choices=tuple(FLOWS), default=None, help="flows: only this one")
    parser.add_argument("--out", type=Path, default=None, help="write the report here as JSON")
    parser.add_argument("--throwaway", action="store_true", help="for a hosted machine that is thrown away afterwards: allow an administrator and Windows Server, and end the editor between runs")
    args = parser.parse_args()
    global THROWAWAY
    THROWAWAY = args.throwaway
    if args.suite != "smoke" and sys.platform != "linux" and not args.throwaway:
        raise SystemExit("these trials end the editor between runs, with whatever is open in it: run `smoke` here, or pass --throwaway on a machine without anyone's work")
    folder = Path(tempfile.mkdtemp(prefix="hercules-desktop-trials-")).resolve()
    if args.suite == "smoke":
        began = time.monotonic()
        report, good = smoke(folder)
        _report(args, began, report)
        return 0 if good else 1
    linux = sys.platform == "linux"
    tester = Tester(folder) if linux else SharedEditorTester(folder)
    if linux:
        shell("Main.overview.hide(); 1")
    each = args.each or (10 if args.suite == "flows" else 5)
    began = time.monotonic()
    try:
        if args.suite == "flows":
            report = flows(each, folder, tester, (args.condition,) if args.condition else ("fresh", "warm", "scaled") if linux else ("fresh", "warm"), (args.flow,) if args.flow else ())
        else:
            report = {"faults": faults, "takeovers": takeovers}[args.suite](each, folder, tester)
    finally:
        tester.close()
    _report(args, began, report)
    return 0


def _report(args: argparse.Namespace, began: float, report: dict[str, Any]) -> None:
    probed = provider_for(resolve_profile("native-editor"), dict(os.environ)).probe()
    text = json.dumps(
        {"suite": args.suite, "os": probed.os_build, "editor": probed.editor_version, "driver": probed.driver, "took_s": round(time.monotonic() - began, 1), "results": report},
        indent=2,
        ensure_ascii=False,
    )
    for private in {str(Path.home()), str(Path(tempfile.gettempdir()).resolve()), tempfile.gettempdir()}:  # the report is made to be shared
        text = text.replace(json.dumps(private)[1:-1], "~")
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
