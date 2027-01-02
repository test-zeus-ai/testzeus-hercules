"""The Stop window's own process: prints ``ready``, then ``stop`` when the button is pressed. Ends when its input closes."""

from __future__ import annotations

import os
import sys
import threading


def main() -> int:
    import tkinter

    root = tkinter.Tk()
    root.title("Hercules desktop test")
    root.attributes("-topmost", True)
    root.resizable(False, False)

    def say(word: str) -> None:
        sys.stdout.write(word + "\n")
        sys.stdout.flush()

    label = tkinter.Label(root, text="A desktop test is using the text editor.\nLeave its window in front, or stop the test here.", padx=16, pady=10)
    label.pack()

    def stop() -> None:
        say("stop")
        button.configure(state="disabled", text="Stopped")

    button = tkinter.Button(root, text="Stop", command=stop, padx=24)
    button.pack(pady=(0, 12))

    def end_with_the_run() -> None:
        sys.stdin.read()
        os._exit(0)

    threading.Thread(target=end_with_the_run, daemon=True).start()
    root.after(50, lambda: say("ready"))
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
