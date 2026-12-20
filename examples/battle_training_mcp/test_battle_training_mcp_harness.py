"""Offline unit tests for the TestZeus Hercules battle.training MCP harness."""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import battle_training_mcp_harness as mod


class _MockMCPHandler(BaseHTTPRequestHandler):
    initialized_sessions: ClassVar[set[str]] = set()
    invalid_schema_mode: ClassVar[bool] = False
    page2_error_mode: ClassVar[bool] = False
    multiline_open_sse_mode: ClassVar[bool] = False
    release_stream: ClassVar[threading.Event] = threading.Event()

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        session_id = self.headers.get("Mcp-Session-Id", "")

        if method == "notifications/initialized":
            if session_id:
                self.initialized_sessions.add(session_id)
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        events: list[dict[str, Any]] = []
        if method == "initialize":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": mod.MCP_PROTOCOL_VERSION,
                    "serverInfo": {"name": "battle-training-mock", "version": "1.0.0"},
                },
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
                # Emit an interleaved server notification before the matching RPC response
                events.append({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
                cursor = (body.get("params") or {}).get("cursor")
                if cursor is None:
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
        _MockMCPHandler.release_stream = threading.Event()

    def tearDown(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
