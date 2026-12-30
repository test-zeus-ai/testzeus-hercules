"""Request bodies and queries exported as code: both exports must send the fields and values the run sent, whatever they are."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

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
Received = list[tuple[list[str], Any]]  # the content types, and the form fields, JSON or query, of every request checked

SAVED = {
    "none": None,
    "ids": [1, 2],
    "empty": [],
    "yes": True,
    "word": "a b",
    "count": 5,
    "pet": {"name": 'Rex\'s "dog"', "tags": ["a\\b", None, False], "age": 3},
}  # what the first step's response holds

PET_TEXT = str(SAVED["pet"])  # an object in a form is sent as Python writes it


@contextmanager
def recording_server() -> Iterator[tuple[str, Received]]:
    received: Received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if self.path == "/form":
                received.append((self.headers.get_all("Content-Type") or [], parse_qsl(body, keep_blank_values=True)))
            elif self.path == "/json":
                received.append((self.headers.get_all("Content-Type") or [], json.loads(body)))
            elif self.path.startswith("/query"):
                received.append(([], parse_qsl(urlsplit(self.path).query, keep_blank_values=True)))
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
        ({"pet": "{{pet}}"}, [("pet", PET_TEXT)]),
        ({"tag": ["{{ids}}", "{{none}}", "{{yes}}", 2.0, "{{pet}}"]}, [("tag", "[1, 2]"), ("tag", ""), ("tag", "true"), ("tag", "2.0"), ("tag", PET_TEXT)]),
        ({"filter": {"n": "{{count}}", "ids": "{{ids}}", "who": "{{quoted}}"}}, [("filter", "{'n': 5, 'ids': [1, 2], 'who': \"it's\"}")]),
        ({"ids": "${ids}", "none": "${none}", "pair": "{{ids}} x"}, [("ids", "[1,2]"), ("none", "null"), ("pair", "[1,2] x")]),
        ("{{pet}}", [("name", 'Rex\'s "dog"'), ("tags", "a\\b"), ("tags", ""), ("tags", "false"), ("age", "3")]),
        ("{{word}}=1", [("a b", "1")]),
        ({"__proto__": "x", "a": "1"}, [("__proto__", "x"), ("a", "1")]),
        ({"{{name}}": "1", "Sam Lee": "2"}, [("Sam Lee", "2")]),
    ],
    ids=[
        "text",
        "numbers-and-booleans",
        "null",
        "lists",
        "nested",
        "saved-values",
        "numbers-as-names",
        "name-reference",
        "written-as-text",
        "saved-object",
        "saved-values-in-a-list",
        "saved-values-in-an-object",
        "dollar-references-are-text",
        "a-saved-object-as-the-body",
        "a-saved-value-in-the-text",
        "proto",
        "names-that-become-the-same",
    ],
)
def test_the_exports_send_the_form_the_run_sent(body: Any, sent: Fields, tmp_path: Path) -> None:
    check_sent({"path": "/form", "body": body, "body_mode": "urlencoded"}, (FORM_TYPE, sent), tmp_path)


def test_a_content_type_the_step_sets_is_sent_once(tmp_path: Path) -> None:
    own = FORM_TYPE + "; charset=utf-8"
    check_sent({"path": "/form", "headers": {"content-type": own}, "body": {"tag": ["dog", "cat"]}, "body_mode": "urlencoded"}, (own, [("tag", "dog"), ("tag", "cat")]), tmp_path)


def test_a_json_body_keeps_the_types_and_names_the_run_sent(tmp_path: Path) -> None:
    body = {"{{name}}": "{{ids}}", "text": "${ids}", "inner": [{"on": "{{yes}}", "none": None}]}
    check_sent({"path": "/json", "body": body}, ("application/json", {"Sam Lee": [1, 2], "text": "[1,2]", "inner": [{"on": True, "none": None}]}), tmp_path)


@pytest.mark.parametrize(
    ("path", "query", "sent"),
    [
        ("/query?z=1&user=x", {"user": "{{name}}", "note": "a & b=c ~*é", "tag": ["dog", "{{name}}"]}, [("z", "1"), ("user", "Sam Lee"), ("note", "a & b=c ~*é"), ("tag", "dog"), ("tag", "Sam Lee")]),
        (
            "/query",
            {"none": "{{none}}", "ids": "{{ids}}", "yes": "{{yes}}", "word": "{{word}}", "n": "{{count}}"},
            [("none", ""), ("ids", "1"), ("ids", "2"), ("yes", "true"), ("word", "a b"), ("n", "5")],
        ),
        ("/query", {"pet": "{{pet}}"}, [("pet", PET_TEXT)]),
        ("/query", {"tag": ["{{ids}}", "{{none}}", "{{yes}}", "{{pet}}", "x"]}, [("tag", "[1, 2]"), ("tag", ""), ("tag", "true"), ("tag", PET_TEXT), ("tag", "x")]),
        ("/query", {"ids": "${ids}", "none": "${none}", "pair": "{{ids}} x"}, [("ids", "[1,2]"), ("none", "null"), ("pair", "[1,2] x")]),
        ("/query", {"{{name}}": "1", "Sam Lee": "2"}, [("Sam Lee", "1"), ("Sam Lee", "2")]),
        ("/query?ids=9&z=1", {"ids": "{{ids}}"}, [("z", "1"), ("ids", "1"), ("ids", "2")]),
        ("/query?ids=9&z=1", {"ids": "{{empty}}"}, [("z", "1")]),
        ("/query?ids=9&z=1", {"ids": []}, [("z", "1")]),
        ("/query?ids=9", {"ids": "{{empty}}"}, [("ids", "9")]),
    ],
    ids=[
        "text",
        "saved-values",
        "saved-object",
        "saved-values-in-a-list",
        "dollar-references-are-text",
        "names-that-become-the-same",
        "a-saved-list-replaces-the-address",
        "an-empty-saved-list-replaces-the-address",
        "an-empty-list-replaces-the-address",
        "nothing-left-keeps-the-address",
    ],
)
def test_the_exports_send_the_query_the_run_sent(path: str, query: Any, sent: Fields, tmp_path: Path) -> None:
    check_sent({"path": path, "query": query}, (None, sent), tmp_path)


def test_a_saved_value_that_is_missing_fails_the_export_before_it_sends_the_query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with recording_server() as (base, received):
        steps = [
            {"action": "Get values", "api": {"method": "POST", "path": "/values", "save": [{"name": "ids", "json_path": "$.ids"}]}},
            {"action": "Send the query", "api": {"method": "POST", "path": "/query", "query": {"ids": "{{ids}}"}, "expect": {"status": 200}}},
        ]
        case = TestCase.model_validate({"id": "query", "title": "Send a query", "environment": {"base_url": base}, "steps": steps})
        result = run(case, tmp_path, RunDeps(decider=LabelDecider(), launcher=NoBrowser(), env={}))
        assert result.status == "passed", result.summary_text()
        received.clear()
        monkeypatch.delitem(SAVED, "ids")  # the service no longer answers with it

        python = run_exported_python(export_run(result, "playwright-py").code, tmp_path / "python", env={"BASE_URL": base}, chromium=None)
        assert python.returncode != 0 and "a saved value sent in the request is missing" in python.stdout
        if has_typescript():
            typescript = run_exported_typescript(export_run(result, "playwright-ts").code, tmp_path / "typescript", env={"BASE_URL": base})
            assert typescript.returncode != 0 and "The saved value sent as ids is missing" in typescript.stdout + typescript.stderr
        assert received == []


def check_sent(api: dict[str, Any], sent: tuple[str | None, Any], tmp_path: Path) -> None:
    """The run, its Python export and its TypeScript export each send this once, a body with one Content-Type."""
    expected = ([sent[0]] if sent[0] else [], sent[1])
    with recording_server() as (base, received):
        case = TestCase.model_validate(
            {
                "id": "body",
                "title": "Send a body",
                "environment": {"base_url": base},
                "test_data": {"name": "Sam Lee", "quoted": "it's"},
                "steps": [
                    {"action": "Get values", "api": {"method": "POST", "path": "/values", "save": [{"name": name, "json_path": f"$.{name}"} for name in SAVED]}},
                    {"action": "Send the body", "api": {"method": "POST", "expect": {"status": 200}, **api}},
                ],
            }
        )
        result = run(case, tmp_path, RunDeps(decider=LabelDecider(), launcher=NoBrowser(), env={}))
        assert result.status == "passed", result.summary_text()
        assert received == [expected]

        python = run_exported_python(export_run(result, "playwright-py").code, tmp_path / "python", env={"BASE_URL": base}, chromium=None)
        assert python.returncode == 0, python.stdout[-4000:] + python.stderr[-2000:]
        assert received[1:] == [expected]

        if has_typescript():
            code = export_run(result, "playwright-ts").code
            assert typescript_errors(code, tmp_path / "types") == ""
            typescript = run_exported_typescript(code, tmp_path / "typescript", env={"BASE_URL": base})
            assert typescript.returncode == 0, typescript.stdout[-4000:] + typescript.stderr[-2000:]
            assert received[2:] == [expected]
