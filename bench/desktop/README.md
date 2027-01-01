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

`trials.py` is scripted for GNOME. For Windows and macOS, add a way to open the tester's own document, to take the focus and to
change the display scale. Everything else is shared.

## A throwaway GNOME session

The trials take the focus away and open windows, so give them a session of their own, as a standard user:

```bash
dbus-run-session -- bash -c 'gnome-shell --headless --wayland --no-x11 --virtual-monitor 1920x1200 --unsafe-mode & sleep 6; WAYLAND_DISPLAY=wayland-0 XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME HERCULES_DESKTOP=1 python bench/desktop/trials.py faults'
```

A headless session has no keyboard, and without one GNOME gives no window the focus. Add a virtual one through
`org.gnome.Mutter.RemoteDesktop` (create a session, start it, send one key that types nothing), and keep that session open.

## Results so far

Ubuntu 24.04.5, GNOME Text Editor 46.3, headless GNOME 46 on Wayland, 1 January 2027: 60 of 60 flows passed, 0 of 25 faults
passed, and nothing was sent after any of 25 takeovers; 5 of 5 second runs were refused. Windows and macOS: not run yet.
