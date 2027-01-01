"""The desktop preview's release trials, on this machine's real editor (see docs/guide/desktop-testing.md).

    python bench/desktop/trials.py flows     [--each 10]   # both flows: fresh, with the tester's own tab open, at another scale
    python bench/desktop/trials.py faults    [--each 5]    # five injected faults: none may pass
    python bench/desktop/trials.py takeovers [--each 5]    # six ways to take the desktop back: nothing may be sent after one

The steps' reading is written out here instead of asking a model, so these trials measure the adapter and the guards.
How reliably a model reads the steps is measured separately. Run it from a terminal in the desktop session, and leave the
desktop alone meanwhile. The editors it starts are its own, and are ended after each trial.

Linux needs a throwaway GNOME session started with ``--unsafe-mode``: that is how a script can take the focus away.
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
from testzeus_hercules.desktop.contracts import Observation  # noqa: E402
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
Hook = Callable[["Hooked"], None]


class Interpreter:
    model_id = "written-out"

    def __init__(self, model: object) -> None:
        self.model = model


class Hooked:
    """The real adapter, with something happening right after one of its calls."""

    def __init__(self, inner: Any, after: dict[str, Hook] | None = None, see: Callable[[Hooked, Observation], Observation] | None = None) -> None:
        self.inner, self.after, self.see = inner, after or {}, see
        self.counts: dict[str, int] = {}
        self.grant: DesktopGrant | None = None
        self.seen: Observation | None = None
        self.changed_at: float | None = None

    def __getattr__(self, name: str) -> Any:
        target = getattr(self.inner, name)
        if name not in ("launch", "replace", "save", "close_document"):
            return target

        def call(*args: Any) -> None:
            target(*args)
            self.counts[name] = self.counts.get(name, 0) + 1
            hook = self.after.get(f"{name}{self.counts[name]}")
            if hook is not None:
                hook(self)
                self.changed_at = time.monotonic()

        return call

    def observe(self) -> Observation:
        seen = self.inner.observe()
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
        self.grant = self.hooked.grant = desk.grant_for(self.hooked, lock_path(env), limits=DesktopLimits(open_s=5.0, action_s=5.0), profile=profile)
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
        return [entry["operation"] for entry in self.record["dispatches"] if entry["outcome"] != "not_sent"]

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

    def take_focus(self, _: Hooked | None = None) -> None:
        assert self.process is not None
        shell(f"global.get_window_actors().map(a => a.meta_window).find(w => w.get_pid() == {self.process.pid}).activate(global.get_current_time()); 1")
        time.sleep(0.3)

    def close(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(5)
            self.process = None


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


def flows(each: int, project: Path, tester: Tester, conditions: Sequence[str] = ("fresh", "warm", "scaled")) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for condition in conditions:
        if condition == "warm":
            tester.open()
        if condition == "scaled":
            set_scale(2.0)
        for flow in FLOWS:
            entry = report.setdefault(flow, {"passed": 0, "of": 0, "seconds": [], "retries": 0, "disturbed": [], "leaks": 0, "problems": []})
            for _ in range(each):
                trial = Trial(project, flow)
                entry["of"] += 1
                entry["passed"] += trial.result.status == "passed"
                entry["seconds"].append(round(trial.seconds, 3))
                entry["retries"] += sum(item["outcome"] == "not_sent" for item in trial.record["dispatches"])
                entry["leaks"] += trial.leaks()
                if trial.result.status != "passed":
                    entry["problems"].append(f"{condition}: {trial.failing.actual if trial.failing else trial.result.hints[:1]}")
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


def faults(each: int, project: Path, tester: Tester) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for name, fault in FAULTS.items():
        trials = [Trial(project, **fault) for _ in range(each)]
        report[name] = {
            "passed": sum(trial.result.status == "passed" for trial in trials),
            "of": len(trials),
            "found_at": sorted({f"step {trial.failing.index} ({trial.failing.status}): {trial.failing.actual}" if trial.failing else str(trial.result.hints) for trial in trials}),
        }
        _say(f"{name:20} false passes {report[name]['passed']}/{each}")
    return report


def takeovers(each: int, project: Path, tester: Tester) -> dict[str, Any]:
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
    report: dict[str, Any] = {}
    for name, after in kinds.items():
        entry: dict[str, Any] = {"of": each, "sent_after": 0, "wrote_file": 0, "false_passes": 0, "disturbed": [], "slowest_stop_ms": 0, "said": set()}
        for _ in range(each):
            trial = Trial(project, after=after)
            if name == "second run":  # the first run goes on undisturbed; the second sends nothing
                entry["false_passes"] += not refused[-1] or trial.result.status != "passed"
                entry["said"].add("the second run was refused; the first passed" if refused[-1] and trial.result.status == "passed" else f"first: {trial.result.summary_text()}")
                continue
            entry["sent_after"] += len(trial.sent) - trial.sent.index("replace") - 1
            entry["wrote_file"] += next((trial.dir / "desktop").glob("*.txt")).read_text(encoding="utf-8") != desk.TICKET_BEFORE
            entry["false_passes"] += trial.result.status == "passed"
            entry["slowest_stop_ms"] = max(entry["slowest_stop_ms"], trial.record["acknowledged_ms"] or 0)
            entry["disturbed"] += tester.changed()
            entry["said"].add(f"{trial.result.status}: {trial.failing.actual if trial.failing else trial.record['shut']}"[:160])
        entry["said"] = sorted(entry["said"])
        report[name] = entry
        _say(f"{name:20} sent after {entry['sent_after']}, files written {entry['wrote_file']}, false passes {entry['false_passes']}, disturbed {len(entry['disturbed'])}")
    tester.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("suite", choices=("flows", "faults", "takeovers"))
    parser.add_argument("--each", type=int, default=None)
    parser.add_argument("--condition", choices=("fresh", "warm", "scaled"), default=None, help="flows: only this one (each can run in a session of its own)")
    parser.add_argument("--out", type=Path, default=None, help="write the report here as JSON")
    args = parser.parse_args()
    if sys.platform != "linux":
        raise SystemExit("the takeovers are scripted for GNOME only so far: add this platform's before its trials")
    folder = Path(tempfile.mkdtemp(prefix="hercules-desktop-trials-"))
    tester = Tester(folder)
    shell("Main.overview.hide(); 1")
    each = args.each or (10 if args.suite == "flows" else 5)
    began = time.monotonic()
    try:
        if args.suite == "flows":
            report = flows(each, folder, tester, (args.condition,) if args.condition else ("fresh", "warm", "scaled"))
        else:
            report = {"faults": faults, "takeovers": takeovers}[args.suite](each, folder, tester)
    finally:
        tester.close()
    probed = provider_for(resolve_profile("native-editor"), dict(os.environ)).probe()
    text = json.dumps(
        {"suite": args.suite, "os": probed.os_build, "editor": probed.editor_version, "driver": probed.driver, "took_s": round(time.monotonic() - began, 1), "results": report},
        indent=2,
        ensure_ascii=False,
    )
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
