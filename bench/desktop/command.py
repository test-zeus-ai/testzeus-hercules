"""Drive ``hercules run`` itself on this machine's real editor: the start screen, a whole run, and Ctrl+C in the middle of one.

    python bench/desktop/command.py [--throwaway]

The terminal is played (it answers Enter), and a small server on this machine plays the model, so nothing leaves it. Everything
else is what a tester gets: the settings, the Stop control, the editor, the evidence and the exit code.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import signal
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import trials  # noqa: E402
from tests.v2.fixtures.fake_desktop import TICKET, TICKET_READING  # noqa: E402
from testzeus_hercules.cli.main import main as hercules  # noqa: E402
from testzeus_hercules.desktop import start  # noqa: E402


class PlayedModel(BaseHTTPRequestHandler):
    """An OpenAI-compatible server that reads the ticket case as a good model does."""

    asked: list[str] = []

    def log_message(self, *_: Any) -> None:
        return None

    def _send(self, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        self._send({"object": "list", "data": [{"id": "played", "object": "model"}]})

    def do_POST(self) -> None:  # noqa: N802
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        text = json.dumps(request, ensure_ascii=False)
        self.asked.append(text)
        number = re.findall(r"Read step (\d+):", text)
        answer: dict[str, Any] = {"ok": True}
        if number:
            step = TICKET_READING.steps[int(number[-1]) - 1]
            checks = {"checks": [item.model_dump() for item in step.checks]}
            answer = checks if "typed checks" in request["messages"][0]["content"] else {"operations": [item.model_dump() for item in step.operations], "unsupported": None}
        message = {"role": "assistant", "content": json.dumps(answer)}
        self._send({"id": "x", "object": "chat.completion", "model": "played", "choices": [{"index": 0, "finish_reason": "stop", "message": message}], "usage": {}})


class PlayedTerminal(io.StringIO):
    """A tester who presses Enter once the start screen has been shown."""

    def isatty(self) -> bool:
        return True


def run(name: str, project: Path, env: dict[str, str], *, stop_after: str | None, throwaway: bool) -> dict[str, Any]:
    real, hooks = start.provider_for, {}
    if stop_after is not None:
        hooks[stop_after] = lambda _: signal.raise_signal(signal.SIGINT)
    trials.THROWAWAY = throwaway
    start.provider_for = lambda profile, environ: trials.Hooked(real(profile, environ), hooks)  # type: ignore[assignment,misc]
    sys.stdin, out = PlayedTerminal("\n"), io.StringIO()
    began = time.monotonic()
    try:
        code = hercules(["run", str(project / "ticket.feature"), "--project", str(project)], env=env, stdout=out, stderr=out)
    finally:
        sys.stdin, start.provider_for = sys.__stdin__, real
    text = out.getvalue()
    return {"name": name, "exit": code, "seconds": round(time.monotonic() - began, 1), "text": text}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--throwaway", action="store_true", help="for a hosted machine that is thrown away afterwards: allow an administrator and Windows Server")
    args = parser.parse_args()
    project = Path(tempfile.mkdtemp(prefix="hercules-desktop-command-")).resolve()
    (project / ".hercules" / "envs").mkdir(parents=True)
    (project / ".hercules" / "envs" / "desktop-editor.json").write_text('{"name": "desktop-editor", "desktop": {"profile": "native-editor"}}', encoding="utf-8")
    (project / "ticket.feature").write_text(TICKET, encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), PlayedModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    import os

    env = {
        **os.environ,
        "HERCULES_HOME": str(project / "home"),
        "HERCULES_TELEMETRY": "0",
        "HERCULES_DESKTOP": "1",
        "HERCULES_EGRESS": "local",
        "HERCULES_LLM_PROVIDER": "openai-compatible",
        "HERCULES_LLM_BASE_URL": f"http://127.0.0.1:{server.server_address[1]}/v1",
        "HERCULES_LLM_MODEL": "played",
        "NO_COLOR": "1",
    }
    wanted = (("a whole run", None, 0, "PASSED"), ("Ctrl+C after the edit", "replace1", 1, "CANCELLED"))
    good = True
    for name, stop_after, code, word in wanted:
        done = run(name, project, env, stop_after=stop_after, throwaway=args.throwaway)
        text = done["text"].replace(str(project), "~").replace(str(Path.home()), "~")
        asked = "\n".join(PlayedModel.asked)
        right = done["exit"] == code and f" {word} " in text and "Press Enter to start" in text and "Owner: Support" not in asked
        good = good and right
        print(f"{'ok  ' if right else 'FAIL'} {name}: exit {done['exit']} in {done['seconds']} s", flush=True)
        if not right:
            print(text)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
