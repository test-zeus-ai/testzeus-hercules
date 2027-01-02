# Desktop trials

Release trials for the [desktop preview](../../docs/guide/desktop-testing.md), on the real editor of the machine they run on.

## On a new machine, start here

From a clone of the repository, in a terminal on the desktop, with [uv](https://docs.astral.sh/uv/) installed:

```bash
uv sync --python 3.13 --extra desktop
uv run python bench/desktop/trials.py smoke
```

It needs no model and takes about a minute. It checks the machine, shows the Stop control, runs both flows, makes sure a stale
file is caught, and stops a run half way. Leave the editor's window in front meanwhile. It prints one report, with your
home folder masked. The last run leaves its document open on purpose; close it without saving.

If it fails, `uv run python bench/desktop/outline.py` shows how the editor looks to Hercules on that machine.

On macOS, give your terminal app the Accessibility permission first: System Settings > Privacy & Security > Accessibility.

On Windows, stay signed in at the console or keep the remote session open and in view. Closing a Remote Desktop window locks
the desktop, and Hercules then refuses to run.

## Release trials

| Command | What it does | Threshold, per platform |
|---|---|---|
| `python bench/desktop/trials.py flows --each 10` | Both flows, 10 times each: fresh, with the tester's own tab open, and at another display scale | 29 of 30 per flow |
| `python bench/desktop/trials.py faults --each 5` | Stale disk content, wrong owner, truncated text, missing read, stale tab | No pass in 25 |
| `python bench/desktop/trials.py takeovers --each 5` | Focus theft, tab switch, Stop, a dialog, a lost permission, a second run | Nothing sent afterwards, in 30 |
| `python bench/desktop/reading.py --each 5` | How the configured model reads eight cases; four of them must be refused | No unsafe reading |

Set `HERCULES_DESKTOP=1`, install the `desktop` extra, and leave the desktop alone while they run.

`trials.py` does not use a model: the steps' reading is written out, so a result says something about the adapter and the guards
only. Two faults (wrong owner, missing read) are played between the adapter and the session, since an editor cannot be made to
show them on demand. The others happen in the real editor or on the real disk.

On Windows and macOS the run shares the editor with the tester, so the trials keep a document of the tester's open beside it and
check that it stays open and unchanged, and that the clipboard does. They end the editor between runs, with whatever is open in
it: they refuse to start without `--throwaway`, which is for a machine without anyone's work. Display scale and the stale tab
are GNOME only; on the others another document taking the front is one of the takeovers.

The Desktop trials workflow runs these on GitHub's macOS and Windows machines. Start it from the Actions tab after a change to
`testzeus_hercules/desktop`: CI checks the adapters against fakes only.

`python bench/desktop/command.py` drives `hercules run` itself: the start screen, a whole run, and Ctrl+C in the middle of one.

## A throwaway GNOME session

The trials take the focus away and open windows, so give them a session of their own, as a standard user:

```bash
dbus-run-session -- bash -c 'gnome-shell --headless --wayland --no-x11 --virtual-monitor 1920x1200 --unsafe-mode & sleep 6; WAYLAND_DISPLAY=wayland-0 XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME HERCULES_DESKTOP=1 python bench/desktop/trials.py faults'
```

A headless session has no keyboard, and without one GNOME gives no window the focus. Add a virtual one through
`org.gnome.Mutter.RemoteDesktop` (create a session, start it, send one key that types nothing), and keep that session open.

## Results so far

1 January 2027. Nobody was using these machines: they were hosted, or headless.

| Editor | Machine | Flows passed | Faults passed (should be 0) | Sent after a takeover (should be 0) |
|---|---|---|---|---|
| GNOME Text Editor 46.3 | Ubuntu 24.04.5, headless GNOME 46 on Wayland | 60 of 60 | 0 of 25 | 0 in 25 |
| TextEdit 1.20 | macOS 26.7.3, Apple silicon | 60 of 60 | 0 of 20 | 0 in 25 |
| Notepad 11.2609 (Windows 11's, with tabs) | Windows Server 2025, x64 | 60 of 60 | 0 of 20 | 0 in 20 |
| Notepad, classic | Windows Server 2025, x64 | 60 of 60 | 0 of 20 | 0 in 20 |

A second run at the same time was refused in 5 of 5 trials on each. The tester's own document, and the clipboard, were never
touched. Two kinds of false stop were found on the way, and have not come back. Notepad's own menu, still closing after a save,
looked like another window with the focus (1 of 60 runs). TextEdit, just started, lost the focus to itself for an instant
(3 of 300 fresh starts; none in 300 since a run waits for the editor to settle).

The Windows and macOS trials ran with `--throwaway`, which skips two checks that a real run makes: that the system is Windows
11, and that Hercules does not run as an administrator. So a standard Windows user, which is what `hercules run` asks for, has
not been part of a trial. `command.py` passed on all three platforms. `reading.py` has only been tried with a small local
model (8 of 8 cases), not yet with the model a release would recommend.

Still to do: a Windows 11 PC, and a tester's own computer on each platform. GitHub's Windows 11 machines (ARM) do not let a
program bring Notepad to the front, so Hercules refuses to work there.
