"""URL-encoded form bodies exported as code: both exports must send the fields the run sent, whatever the values."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import pytest

from testzeus_hercules.cases.models import TestCase
from testzeus_hercules.engine.run_graph import RunDeps
from testzeus_hercules.export import export_run

from tests.v2.engine_fixtures.fakes import LabelDecider
from tests.v2.export_harness import has_typescript, run_exported_python, run_exported_typescript, typescript_errors
from tests.v2.test_engine_api_e2e import NoBrowser
from tests.v2.test_export_roundtrip import run

FORM_TYPE = "application/x-www-form-urlencoded"
Fields = list[tuple[str, str]]
Received = list[tuple[list[str], Fields]]  # the content types and form fields of every form sent

SAVED = {"none": None, "ids": [1, 2], "yes": True, "word": "a b"}  # what the first step's response holds


@contextmanager
def recording_server() -> Iterator[tuple[str, Received]]:
    received: Received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if self.path == "/form":
                received.append((self.headers.get_all("Content-Type") or [], parse_qsl(body, keep_blank_values=True)))
            answer = json.dumps(SAVED).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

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
        ({"user": "{{name}}", "note": "a & b=c ~*é"}, [("user", "Sam Lee"), ("note", "a & b=c ~*é")]),
        ({"count": 2, "price": 2.0, "big": 12345678901234567890, "on": True, "off": False}, [("count", "2"), ("price", "2.0"), ("big", "12345678901234567890"), ("on", "true"), ("off", "false")]),
        ({"coupon": None}, [("coupon", "")]),
        ({"tag": ["dog", "{{name}}", 3, None], "none": [], "user": "x"}, [("tag", "dog"), ("tag", "Sam Lee"), ("tag", "3"), ("tag", ""), ("user", "x")]),
        ({"filter": {"size": 1}}, [("filter", "{'size': 1}")]),
        ({"none": "{{none}}", "ids": "{{ids}}", "yes": "{{yes}}", "word": "{{word}}"}, [("none", ""), ("ids", "1"), ("ids", "2"), ("yes", "true"), ("word", "a b")]),
        ({"b": "1", "2": "x", "1": "y"}, [("b", "1"), ("2", "x"), ("1", "y")]),
        ({"{{name}}": "v"}, [("Sam Lee", "v")]),
        ("a=1&b={{name}}", [("a", "1"), ("b", "Sam Lee")]),
    ],
    ids=["text", "numbers-and-booleans", "null", "lists", "nested", "saved-values", "numbers-as-names", "name-reference", "written-as-text"],
)
def test_the_exports_send_the_form_the_run_sent(body: Any, sent: Fields, tmp_path: Path) -> None:
    check_form(body, sent, {}, FORM_TYPE, tmp_path)


def test_a_content_type_the_step_sets_is_sent_once(tmp_path: Path) -> None:
    own = FORM_TYPE + "; charset=utf-8"
    check_form({"tag": ["dog", "cat"]}, [("tag", "dog"), ("tag", "cat")], {"content-type": own}, own, tmp_path)


def check_form(body: Any, sent: Fields, headers: dict[str, str], content_type: str, tmp_path: Path) -> None:
    """The run, its Python export and its TypeScript export each send ``sent`` once, with one Content-Type."""
    form = ([content_type], sent)
    with recording_server() as (base, received):
        case = TestCase.model_validate(
            {
                "id": "form",
                "title": "Send a form",
                "environment": {"base_url": base},
                "test_data": {"name": "Sam Lee"},
                "steps": [
                    {"action": "Get values", "api": {"method": "POST", "path": "/values", "save": [{"name": name, "json_path": f"$.{name}"} for name in SAVED]}},
                    {"action": "Send the form", "api": {"method": "POST", "path": "/form", "headers": headers, "body": body, "body_mode": "urlencoded", "expect": {"status": 200}}},
                ],
            }
        )
        result = run(case, tmp_path, RunDeps(decider=LabelDecider(), launcher=NoBrowser(), env={}))
        assert result.status == "passed", result.summary_text()
        assert received == [form]

        python = run_exported_python(export_run(result, "playwright-py").code, tmp_path / "python", env={"BASE_URL": base}, chromium=None)
        assert python.returncode == 0, python.stdout[-4000:] + python.stderr[-2000:]
        assert received[1:] == [form]

        if has_typescript():
            code = export_run(result, "playwright-ts").code
            assert typescript_errors(code, tmp_path / "types") == ""
            typescript = run_exported_typescript(code, tmp_path / "typescript", env={"BASE_URL": base})
            assert typescript.returncode == 0, typescript.stdout[-4000:] + typescript.stderr[-2000:]
            assert received[2:] == [form]
