"""Offline unit tests for the TestZeus Hercules battle.training MCP harness."""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import battle_training_mcp_harness as mod


class _MockMCPHandler(BaseHTTPRequestHandler):
    initialized_sessions: ClassVar[set[str]] = set()
    invalid_schema_mode: ClassVar[bool] = False
    page2_error_mode: ClassVar[bool] = False
    multiline_open_sse_mode: ClassVar[bool] = False
    ping_before_tools_mode: ClassVar[bool] = False
    repeated_cursor_mode: ClassVar[bool] = False
    endless_cursor_mode: ClassVar[bool] = False
    lone_cr_sse_mode: ClassVar[bool] = False
    non_string_tool_name_mode: ClassVar[bool] = False
    bom_sse_mode: ClassVar[bool] = False
    omit_jsonrpc_mode: ClassVar[bool] = False
    missing_page2_tools_mode: ClassVar[bool] = False
    duplicate_tool_name_mode: ClassVar[bool] = False
    endless_heartbeat_sse_mode: ClassVar[bool] = False
    enforce_negotiated_version: ClassVar[str | None] = None
    init_override: ClassVar[dict[str, Any] | None] = None
    ping_ack_event: ClassVar[threading.Event] = threading.Event()
    ping_reply_ids: ClassVar[list[Any]] = []
    release_stream: ClassVar[threading.Event] = threading.Event()

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        session_id = self.headers.get("Mcp-Session-Id", "")

        # Client JSON-RPC response to server-initiated ping
        if method is None and "result" in body and req_id is not None:
            self.ping_reply_ids.append(req_id)
            self.ping_ack_event.set()
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if method == "notifications/initialized":
            if (
                self.enforce_negotiated_version
                and self.headers.get("MCP-Protocol-Version") != self.enforce_negotiated_version
            ):
                self.send_response(400)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if session_id:
                self.initialized_sessions.add(session_id)
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        events: list[dict[str, Any]] = []
        if method == "initialize":
            init_result = (
                self.init_override
                if self.init_override is not None
                else {
                    "protocolVersion": mod.MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "battle-training-mock", "version": "1.0.0"},
                }
            )
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": init_result,
            }
            events.append(resp)
        elif method == "tools/list":
            if session_id not in self.initialized_sessions:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32002, "message": "Server not initialized"},
                }
                events.append(resp)
            else:
                if self.ping_before_tools_mode:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Mcp-Session-Id", "hercules-sess-1")
                    self.end_headers()
                    ping_ev = {"jsonrpc": "2.0", "id": "srv-ping-1", "method": "ping"}
                    self.wfile.write(f"event: message\ndata: {json.dumps(ping_ev)}\n\n".encode())
                    self.wfile.flush()
                    if not self.ping_ack_event.wait(timeout=2.0):
                        return
                    tools_resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {
                                    "name": "get_status",
                                    "description": "Get arena status",
                                    "inputSchema": {"type": "object", "properties": {}},
                                }
                            ]
                        },
                    }
                    self.wfile.write(
                        f"event: message\ndata: {json.dumps(tools_resp)}\n\n".encode()
                    )
                    self.wfile.flush()
                    return
                # Emit an interleaved server notification before the matching RPC response
                events.append({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
                cursor = (body.get("params") or {}).get("cursor")
                if self.endless_cursor_mode:
                    page_num = 1 if cursor is None else int(cursor.split("-")[1])
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {
                                    "name": f"tool_{page_num}",
                                    "description": "Tool",
                                    "inputSchema": {"type": "object", "properties": {}},
                                }
                            ],
                            "nextCursor": f"p-{page_num + 1}",
                        },
                    }
                elif self.repeated_cursor_mode:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {
                                    "name": "get_status",
                                    "description": "Get arena status",
                                    "inputSchema": {"type": "object", "properties": {}},
                                }
                            ],
                            "nextCursor": "loop-cursor",
                        },
                    }
                elif self.non_string_tool_name_mode:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {
                                    "name": 123,
                                    "description": "Malformed name",
                                    "inputSchema": {"type": "object", "properties": {}},
                                }
                            ]
                        },
                    }
                elif cursor is None:
                    first_schema: Any = (
                        None if self.invalid_schema_mode else {"type": "object", "properties": {}}
                    )
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {
                                    "name": "get_status",
                                    "description": "Get arena status",
                                    "inputSchema": first_schema,
                                }
                            ],
                            "nextCursor": "page-2",
                        },
                    }
                else:
                    if self.page2_error_mode:
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32603, "message": "Internal pagination failure"},
                        }
                    elif self.missing_page2_tools_mode:
                        resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
                    elif self.duplicate_tool_name_mode:
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "get_status",
                                        "description": "Duplicate tool",
                                        "inputSchema": {"type": "object", "properties": {}},
                                    }
                                ]
                            },
                        }
                    else:
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "submit_move",
                                        "description": "Submit a move",
                                        "inputSchema": {"type": "object", "properties": {}},
                                    }
                                ]
                            },
                        }
                events.append(resp)
        elif method == "tools/call":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": "healthy"}]},
            }
            events.append(resp)
        else:
            events.append(
                {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}}
            )

        if self.multiline_open_sse_mode:
            chunks: list[str] = []
            for ev in events:
                pretty = json.dumps(ev, indent=2)
                data_block = "\n".join(f"data: {ln}" for ln in pretty.splitlines())
                chunks.append(f"event: message\n{data_block}\n\n")
            payload = "".join(chunks).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Mcp-Session-Id", "hercules-sess-1")
            self.end_headers()
            self.wfile.write(payload)
            self.wfile.flush()
            # Keep the stream open briefly to prove the client stops once the matching ID arrives
            self.release_stream.wait(timeout=3.0)
            return

        if self.lone_cr_sse_mode:
            payload = "".join(f"event: message\rdata: {json.dumps(ev)}\r\r" for ev in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Mcp-Session-Id", "hercules-sess-1")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.endless_heartbeat_sse_mode:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Mcp-Session-Id", "hercules-sess-1")
            self.end_headers()
            for _ in range(50):
                if self.release_stream.is_set():
                    break
                try:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                except OSError:
                    break
                time.sleep(0.05)
            return

        if self.omit_jsonrpc_mode:
            events = [{k: v for k, v in ev.items() if k != "jsonrpc"} for ev in events]

        if self.bom_sse_mode:
            payload = ("\ufeff" + "".join(f"event: message\ndata: {json.dumps(ev)}\n\n" for ev in events)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Mcp-Session-Id", "hercules-sess-1")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        payload = "".join(f"event: message\ndata: {json.dumps(ev)}\n\n" for ev in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "hercules-sess-1")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class TestBattleTrainingMCPHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockMCPHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        _MockMCPHandler.initialized_sessions.clear()
        _MockMCPHandler.invalid_schema_mode = False
        _MockMCPHandler.page2_error_mode = False
        _MockMCPHandler.multiline_open_sse_mode = False
        _MockMCPHandler.ping_before_tools_mode = False
        _MockMCPHandler.repeated_cursor_mode = False
        _MockMCPHandler.endless_cursor_mode = False
        _MockMCPHandler.lone_cr_sse_mode = False
        _MockMCPHandler.non_string_tool_name_mode = False
        _MockMCPHandler.bom_sse_mode = False
        _MockMCPHandler.omit_jsonrpc_mode = False
        _MockMCPHandler.missing_page2_tools_mode = False
        _MockMCPHandler.duplicate_tool_name_mode = False
        _MockMCPHandler.endless_heartbeat_sse_mode = False
        _MockMCPHandler.enforce_negotiated_version = None
        _MockMCPHandler.init_override = None
        _MockMCPHandler.ping_ack_event = threading.Event()
        _MockMCPHandler.ping_reply_ids = []
        _MockMCPHandler.release_stream = threading.Event()

    def tearDown(self) -> None:
        _MockMCPHandler.ping_ack_event.set()
        _MockMCPHandler.release_stream.set()

    def test_verify_server_and_read_only_guard(self) -> None:
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed)
        self.assertEqual(report.tool_count, 2)
        self.assertEqual(report.tools, ["get_status", "submit_move"])
        self.assertEqual(harness.session_id, "hercules-sess-1")
        self.assertIn("hercules-sess-1", _MockMCPHandler.initialized_sessions)

        ok = harness.call_read_only_tool("get_status")
        self.assertEqual(ok["result"]["content"][0]["text"], "healthy")

        with self.assertRaises(PermissionError):
            harness.call_read_only_tool("submit_move", {"move": "e2e4"})

    def test_verify_server_rejects_malformed_input_schema(self) -> None:
        _MockMCPHandler.invalid_schema_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertFalse(report.passed)
        self.assertTrue(any("invalid inputSchema" in err for err in report.errors))

    def test_verify_server_fails_on_paginated_rpc_error(self) -> None:
        _MockMCPHandler.page2_error_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1)
        self.assertFalse(report.passed)
        self.assertTrue(any("tools/list RPC error" in err for err in report.errors))

    def test_multiline_sse_and_open_stream_stops_on_match(self) -> None:
        _MockMCPHandler.multiline_open_sse_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp", timeout=1)
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed)
        self.assertEqual(report.tool_count, 2)
        self.assertEqual(report.tools, ["get_status", "submit_move"])

    def test_interleaved_sse_ping_receives_reply(self) -> None:
        _MockMCPHandler.ping_before_tools_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp", timeout=3)
        report = harness.verify_server(min_tools=1)
        self.assertTrue(report.passed, report.errors)
        self.assertEqual(report.tools, ["get_status"])
        self.assertEqual(_MockMCPHandler.ping_reply_ids, ["srv-ping-1"])

    def test_repeated_pagination_cursor_fails_verification(self) -> None:
        _MockMCPHandler.repeated_cursor_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1)
        self.assertFalse(report.passed)
        self.assertTrue(any("pagination loop" in err for err in report.errors))

    def test_max_pages_guard_fails_when_cursor_pending(self) -> None:
        _MockMCPHandler.endless_cursor_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1, max_pages=3)
        self.assertFalse(report.passed)
        self.assertTrue(any("exceeded max_pages=3" in err for err in report.errors))

    def test_initialize_validation_rejects_incomplete_or_unsupported_handshake(self) -> None:
        _MockMCPHandler.init_override = {"serverInfo": {"name": "stub"}}
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1)
        self.assertFalse(report.passed)
        self.assertEqual(len(_MockMCPHandler.initialized_sessions), 0)
        self.assertTrue(any("protocolVersion" in err for err in report.errors))
        self.assertTrue(any("capabilities" in err for err in report.errors))
        self.assertTrue(any("serverInfo.version" in err for err in report.errors))

        _MockMCPHandler.init_override = {
            "protocolVersion": "1999-01-01",
            "capabilities": {},
            "serverInfo": {"name": "stub", "version": "1.0.0"},
        }
        report2 = harness.verify_server(min_tools=1)
        self.assertFalse(report2.passed)
        self.assertTrue(any("Unsupported protocolVersion" in err for err in report2.errors))

    def test_negotiated_protocol_version_sent_in_subsequent_headers(self) -> None:
        _MockMCPHandler.init_override = {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "battle-training-mock", "version": "1.0.0"},
        }
        _MockMCPHandler.enforce_negotiated_version = "2025-06-18"
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed, report.errors)
        self.assertEqual(harness.protocol_version, "2025-06-18")

    def test_lone_cr_sse_line_endings_are_parsed(self) -> None:
        _MockMCPHandler.lone_cr_sse_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed, report.errors)
        self.assertEqual(report.tool_count, 2)

    def test_non_string_tool_name_is_rejected(self) -> None:
        _MockMCPHandler.non_string_tool_name_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1)
        self.assertFalse(report.passed)
        self.assertEqual(report.tool_count, 0)
        self.assertTrue(any("valid string name" in err for err in report.errors))

    def test_utf8_bom_sse_stream_is_parsed(self) -> None:
        _MockMCPHandler.bom_sse_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed, report.errors)
        self.assertEqual(report.tool_count, 2)

    def test_response_without_jsonrpc_version_is_rejected(self) -> None:
        _MockMCPHandler.omit_jsonrpc_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp", timeout=1)
        with self.assertRaises(ValueError):
            harness.initialize()

    def test_missing_tools_field_on_paginated_page_fails(self) -> None:
        _MockMCPHandler.missing_page2_tools_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=1)
        self.assertFalse(report.passed)
        self.assertTrue(any("missing required 'tools' field" in err for err in report.errors))

    def test_duplicate_tool_names_are_rejected_before_counting(self) -> None:
        _MockMCPHandler.duplicate_tool_name_mode = True
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertFalse(report.passed)
        self.assertEqual(report.tool_count, 1)
        self.assertTrue(any("Duplicate tool name 'get_status'" in err for err in report.errors))

    def test_endless_sse_heartbeats_hit_overall_deadline(self) -> None:
        _MockMCPHandler.endless_heartbeat_sse_mode = True
        harness = mod.ReadOnlyMCPHarness(
            endpoint=f"http://127.0.0.1:{self.port}/mcp", timeout=0.25
        )
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            harness.initialize()
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.5)

    def test_direct_rpc_tools_call_enforces_allowlist(self) -> None:
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        with self.assertRaises(PermissionError):
            harness.rpc("tools/call", {"name": "submit_move", "arguments": {}})
        with self.assertRaises(PermissionError):
            harness.rpc("tools/call", {})

    def test_slow_drip_json_hits_overall_deadline(self) -> None:
        class _SlowJsonResponse:
            def read1(self, _n: int) -> bytes:
                time.sleep(0.05)
                return b" "

        deadline = time.monotonic() + 0.15
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            mod._read_body_with_deadline(_SlowJsonResponse(), deadline=deadline)
        self.assertLess(time.monotonic() - t0, 1.0)


if __name__ == "__main__":
    unittest.main()
