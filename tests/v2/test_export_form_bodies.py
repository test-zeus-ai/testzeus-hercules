"""URL-encoded form bodies exported as code: both exports must send the very body the run sent, whatever the values."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from testzeus_hercules.cases.models import TestCase
from testzeus_hercules.engine.run_graph import RunDeps
from testzeus_hercules.export import export_run

from tests.v2.engine_fixtures.fakes import LabelDecider
from tests.v2.export_harness import has_typescript, run_exported_python, run_exported_typescript, typescript_errors
from tests.v2.test_engine_api_e2e import NoBrowser
from tests.v2.test_export_roundtrip import run

FORM_TYPE = "application/x-www-form-urlencoded"
Received = list[tuple[str, str]]  # (content type, body) of every request


@contextmanager
def recording_server() -> Iterator[tuple[str, Received]]:
    received: Received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            received.append((self.headers.get("Content-Type", ""), body))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", received
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("body", "sent"),
    [
        ({"user": "{{name}}", "note": "a & b=c"}, "user=Sam+Lee&note=a+%26+b%3Dc"),
        ({"count": 2, "price": 1.5, "active": True, "hidden": False}, "count=2&price=1.5&active=true&hidden=false"),
        ({"coupon": None}, "coupon="),
        ({"tag": ["dog", "{{name}}", 3, None], "none": [], "user": "x"}, "tag=dog&tag=Sam+Lee&tag=3&tag=&user=x"),
        ({"filter": {"size": 1}}, "filter=%7B%27size%27%3A+1%7D"),
    ],
    ids=["text", "numbers-and-booleans", "null", "lists", "nested"],
)
def test_the_exports_send_the_form_the_run_sent(body: dict[str, Any], sent: str, tmp_path: Path) -> None:
    with recording_server() as (base, received):
        case = TestCase.model_validate(
            {
                "id": "form",
                "title": "Send a form",
                "environment": {"base_url": base},
                "test_data": {"name": "Sam Lee"},
                "steps": [{"action": "Send the form", "api": {"method": "POST", "path": "/form", "body": body, "body_mode": "urlencoded", "expect": {"status": 200}}}],
            }
        )
        result = run(case, tmp_path, RunDeps(decider=LabelDecider(), launcher=NoBrowser(), env={}))
        assert result.status == "passed", result.summary_text()
        assert received == [(FORM_TYPE, sent)]

        python = run_exported_python(export_run(result, "playwright-py").code, tmp_path / "python", env={"BASE_URL": base}, chromium=None)
        assert python.returncode == 0, python.stdout[-4000:] + python.stderr[-2000:]
        assert received[1:] == [(FORM_TYPE, sent)]

        if has_typescript():
            code = export_run(result, "playwright-ts").code
            assert typescript_errors(code, tmp_path / "types") == ""
            typescript = run_exported_typescript(code, tmp_path / "typescript", env={"BASE_URL": base})
            assert typescript.returncode == 0, typescript.stdout[-4000:] + typescript.stderr[-2000:]
            assert received[2:] == [(FORM_TYPE, sent)]
