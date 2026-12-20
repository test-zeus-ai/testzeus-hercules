"""Offline unit tests for the TestZeus Hercules battle.training MCP harness."""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import battle_training_mcp_harness as mod


class _MockMCPHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        if method == "initialize":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": mod.MCP_PROTOCOL_VERSION,
                    "serverInfo": {"name": "battle-training-mock", "version": "1.0.0"},
                },
            }
        elif method == "tools/list":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": "get_status",
                            "description": "Get arena status",
                            "inputSchema": {"type": "object", "properties": {}},
                        },
                        {
                            "name": "submit_move",
                            "description": "Submit a move",
                            "inputSchema": {"type": "object", "properties": {}},
                        },
                    ]
                },
            }
        elif method == "tools/call":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": "healthy"}]},
            }
        else:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}}

        payload = f"event: message\ndata: {json.dumps(resp)}\n\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "hercules-sess-1")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class TestBattleTrainingMCPHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _MockMCPHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_verify_server_and_read_only_guard(self) -> None:
        harness = mod.ReadOnlyMCPHarness(endpoint=f"http://127.0.0.1:{self.port}/mcp")
        report = harness.verify_server(min_tools=2)
        self.assertTrue(report.passed)
        self.assertEqual(report.tool_count, 2)
        self.assertEqual(harness.session_id, "hercules-sess-1")

        ok = harness.call_read_only_tool("get_status")
        self.assertEqual(ok["result"]["content"][0]["text"], "healthy")

        with self.assertRaises(PermissionError):
            harness.call_read_only_tool("submit_move", {"move": "e2e4"})


if __name__ == "__main__":
    unittest.main()
