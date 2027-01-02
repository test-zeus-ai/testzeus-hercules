# Desktop testing (limited preview)

Hercules can test a document in the computer's own text editor. It opens the document, edits it, saves it, closes it and
reopens it, then checks two things separately: what the editor shows, and what is on disk. An editor can show the right
text while the file still holds the old one. This test catches that.

This is a limited preview, and it is off unless you turn it on.

| Platform | Editor | Status |
|---|---|---|
| Ubuntu 24.04 LTS, GNOME on Wayland | GNOME Text Editor | Trials passed on a real GNOME session |
| macOS 26, Apple silicon | TextEdit | Trials passed on a real Mac |
| Windows 11 | Notepad (with tabs, or the classic one) | Trials passed with Windows 11's Notepad, on Windows Server 2025. Not yet run on a Windows 11 PC |

All of these were hosted or headless machines that nobody was using. A tester's own computer, with its other apps and
notifications, has not been part of a trial yet.

Other editors, Linux desktops, X11 and several displays are not supported yet. Notepad and TextEdit need English menus. On
Linux the run's own copy of the editor always opens in English, whatever language your desktop uses.

## Set up

```bash
pip install 'testzeus-hercules[desktop]'
```

If you installed with the one-line installer or `uv tool install`, add the extra to that install instead:

```bash
uv tool install --force 'testzeus-hercules[desktop]'
```

Turn the preview on with `HERCULES_DESKTOP=1`, or in `.hercules/config.yaml`:

```yaml
desktop:
  enabled: true
```

Then check the machine:

```bash
hercules doctor
```

- **Linux** needs `gnome-text-editor` and `at-spi2-core`. Ubuntu's desktop has both.
- **macOS** asks for the Accessibility permission. Give it to your terminal app in System Settings > Privacy & Security >
  Accessibility, then open the terminal again. The screen recording permission is not needed.
- **Windows** needs nothing else. Use a normal terminal, not one run as administrator.

On macOS and Windows the Stop window needs Python's `tkinter`. The Python from python.org or uv has it; with Homebrew, run
`brew install python-tk@3.13` (the number is your Python version).

## Write a case

Save an environment as `.hercules/envs/desktop-editor.json`:

```json
{"name": "desktop-editor", "desktop": {"profile": "native-editor"}}
```

And a case as `ticket.feature`. The same file runs on every platform:

```gherkin
@env:desktop-editor
Feature: Support handover
  Scenario: A closed ticket stays closed
    Given I open the prepared ticket in the native text editor
    When I replace "Status: Open" with "Status: Resolved"
    And I save the document
    And I close the document and reopen the same file
    Then the editor shows the complete approved ticket
    And the saved file matches the complete approved ticket
```

Write steps in your own words, and put the texts to type or find in "double quotes". A step can open, replace, append a line,
save, close and reopen. A check can compare the editor or the file with the approved text, or look for a text in it
("exactly once").

A case that edits must also prove that the edit survived: it saves, closes, reopens, and then checks both the editor and the
file for a text that must be there. "The old text is gone" alone proves nothing: an empty file has no old text either.
Hercules refuses the case otherwise, before it opens anything.

Give each check a step of its own (`Then ...`), and use double quotes only for texts to type or to look for. Hercules refuses
a step when a text in double quotes would go unused. It does not check this for single quotes, which may be apostrophes.

### The document

The `fixture` names the prepared document and its approved text. `ticket` is the default, and `ticket-handover` adds a line.
To use your own, save `.hercules/desktop/fixtures/<name>.json` and set `"fixture": "<name>"` beside `profile`:

```json
{"before": "Status: Open\n", "approved": "Status: Resolved\n"}
```

A case cannot name an application, a command or a file path.

### How steps are read

Before the editor opens, the model turns each step into operations and checks, one short question at a time. Hercules then
makes sure every text it will type or look for is in your step, word for word, and that the steps can run in that order. A
step it cannot carry out ends the run there, with nothing opened. A small model may refuse a step a larger one
understands. Plain wording and texts in quotes help both.

## Run it

```bash
hercules run ticket.feature
```

Hercules shows the app, the folder, where the steps are sent and how to stop. It starts when you press Enter.

**Leave the editor's window in front.** Hercules looks right before everything it does in the editor, and again after it
opens or edits the document. When another window has the focus then, a dialog is open, another document is in front, the
screen is locked or a permission was taken back, the run stops for good. Start it again when you are ready. Between its own
actions Hercules only reads, which does not need the focus: if you look elsewhere and come back in that time, the run goes on.

**To stop it yourself**, press Stop in the Hercules notification (Linux) or window (Windows, macOS), or Ctrl+C in the
terminal. Nothing more is sent after that, even while the model is thinking. An action already sent may still finish.

A desktop case runs only from a terminal with you there. The tester UI, the daemon, coding agents and CI refuse it, one
desktop run at a time is allowed, and a stopped run cannot be resumed.

### Results

| Result | Exit code |
|---|---|
| Every step passed | 0 |
| A check failed, could not be confirmed, or the run was taken over or stopped | 1 |
| The run could not start or could not go on (permission, editor, case, model) | 2 |

Each step's `assertions.json` holds what was expected, what was found and how it was checked. The run's `desktop.json`
holds the machine, the editor, the hashes of the case's data, and every action sent. Only the `spec` format exports a
desktop run; no code format can drive it.

## What it touches, and what it sends

- **Your documents.** Only the run's own new file is edited, in the run's folder. No keys are pressed, the pointer does not
  move and the clipboard is not used. On Linux the editor runs as a separate copy with its own settings, so your tabs,
  drafts and recent files stay as they are. On Windows and macOS it may be the editor you already have open; the run works in
  its own tab or window. TextEdit saves a changed document by itself when you switch away from it, so the run's file may
  change after a takeover without Hercules having sent anything.
- **Your model.** It gets the case's steps, and never a screenshot. The document's text goes to it only when a step expects
  something no exact check can decide ("the ticket reads as finished work"). Your usual
  [mode and egress settings](modes-and-privacy.md) decide where that is. When a check fails, no model is asked why: the
  message quotes the document, so it stays on your machine.
- **Your secrets.** A secret you type is saved in the document while the run needs it. When the document is closed, its
  values are replaced with `******`. A document that was left open still holds them, so delete it when you are done.
- **What is left behind.** A finished run closes its document. A stopped run leaves it open and says where it is. Hercules never
  closes a document with unsaved changes.

To switch the preview off again, unset `HERCULES_DESKTOP`, and remove `desktop.enabled` from `.hercules/config.yaml` if you set
it there. Nothing else changes.

## When something goes wrong

| Message | What to do |
|---|---|
| `supports GNOME on Wayland only` | Log in to the standard Ubuntu session, and run from a terminal there, not over SSH |
| `did not come to the front` | Click the editor's window when it opens, and leave it in front |
| `another window has the focus` | Something else took the focus. Run it again |
| `the case does not prove that the edit survived` | Add the steps the message names |
| `has no value` | The step's test data or secret is empty, so the check would hold for any document. Set it |
| `the file no longer holds what was saved` | Something changed the file after it was saved: a sync tool, another program, or the editor itself |
| `does not offer 'page.save'` | This version of GNOME Text Editor is not supported |
| `this Python has no tkinter` | Use the Python from python.org or uv, or install `python-tk` with Homebrew |
| `the Stop notification could not be shown` | Turn on notifications for the session. Without a Stop, Hercules does not start |

## Qualify a platform

`bench/desktop/trials.py` runs the release trials on the real editor: both flows, five injected faults and six ways to take the
desktop back. `bench/desktop/reading.py` measures how reliably your model reads desktop
steps, without opening anything. See [bench/desktop](../../bench/desktop/README.md). Run them again on each platform after a
change to `testzeus_hercules/desktop`.
