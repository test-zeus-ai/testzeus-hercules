"""Native desktop tests (limited preview): one document in the platform's text editor, on the tester's own desktop.

* :mod:`~testzeus_hercules.desktop.profiles`: the approved editors, one per platform, and what each can do;
* :mod:`~testzeus_hercules.desktop.fixtures`: the document a run starts from and the approved text it must end with;
* :mod:`~testzeus_hercules.desktop.reading`: the model turns the steps into typed operations and checks, before any input;
* :mod:`~testzeus_hercules.desktop.gate`: the one place input leaves from, shut by Stop or a takeover;
* :mod:`~testzeus_hercules.desktop.runfile`: the run's own file, read independently of the editor;
* :mod:`~testzeus_hercules.desktop.session`: one run's loop: look, guard, act once, verify;
* :mod:`~testzeus_hercules.desktop.providers`: the platform adapters (AT-SPI, UI Automation, Accessibility);
* :mod:`~testzeus_hercules.desktop.start`: the start screen, the Stop control and Ctrl+C of an interactive run.

See docs/guide/desktop-testing.md. Nothing here is imported by a browser, API or mobile run.
"""
