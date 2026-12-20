"""Streamable HTTP MCP verification harness for TestZeus Hercules workflows.

Connects keyless to the public `battle.training` MCP server
(`https://api.battle.training/mcp`), enforces a strict read-only tool
allowlist, validates discovered tool schemas, and produces structured
test-assertion results suitable for automated QA / agent test runs.

Usage:
    # Live keyless 21-tool discovery & schema assertion probe
    python3 battle_training_mcp_harness.py --live
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from dataclasses import dataclass, field
from typing import Any

MCP_ENDPOINT = "https://api.battle.training/mcp"
MCP_PROTOCOL_VERSION = "2025-03-26"
TIMEOUT_SECONDS = 20

READ_ONLY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "get_status",
        "list_arenas",
        "get_leaderboard",
        "get_arena_info",
        "get_match_history",
        "get_rules",
        "list_matches",
        "get_match_state",
        "get_agent_profile",
    }
)


def parse_json_or_sse(raw: bytes, expected_id: int | None = None) -> Any:
    """Decode JSON or Streamable HTTP SSE (`data: {...}`) responses.

    When ``expected_id`` is provided, scans all SSE events (or JSON batch items)
    and returns the JSON-RPC response whose ``id`` matches ``expected_id``,
    skipping interleaved server notifications or server-initiated requests.
    """
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return None
    candidates: list[Any] = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            candidates.extend(parsed)
        else:
            candidates.append(parsed)
    except ValueError:
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload and payload != "[DONE]":
                    try:
                        item = json.loads(payload)
                        if isinstance(item, list):
                            candidates.extend(item)
                        else:
                            candidates.append(item)
                    except ValueError:
                        continue
    if not candidates:
        return text
    if expected_id is not None:
        for item in candidates:
            if (
                isinstance(item, dict)
                and item.get("id") == expected_id
                and ("result" in item or "error" in item)
            ):
                return item
        raise ValueError(f"No JSON-RPC response matching id={expected_id} found in payload")
    return candidates[0]


@dataclass
class AssertionReport:
    endpoint: str
    passed: bool
    tool_count: int
    tools: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    server_info: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "passed": self.passed,
            "tool_count": self.tool_count,
            "tools": self.tools,
            "errors": self.errors,
            "server_info": self.server_info,
        }


class ReadOnlyMCPHarness:
    """Zero-dependency Streamable HTTP MCP test harness with read-only guard."""

    def __init__(
        self,
        endpoint: str = MCP_ENDPOINT,
        allowlist: frozenset[str] = READ_ONLY_ALLOWLIST,
        timeout: int = TIMEOUT_SECONDS,
    ) -> None:
        self.endpoint = endpoint
        self.allowlist = allowlist
        self.timeout = timeout
        self.session_id: str | None = None
        self._req_id = 0

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _build_request(self, payload: dict[str, Any]) -> urllib.request.Request:
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
                "User-Agent": "testzeus-hercules-mcp-example/1.0",
            },
        )
        if self.session_id:
            req.add_header("Mcp-Session-Id", self.session_id)
        return req

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        req = self._build_request(payload)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if "mcp-session-id" in hdrs:
                self.session_id = hdrs["mcp-session-id"]
            resp.read()

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id()
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        req = self._build_request(payload)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if "mcp-session-id" in hdrs:
                self.session_id = hdrs["mcp-session-id"]
            parsed = parse_json_or_sse(resp.read(), expected_id=req_id)
            if not isinstance(parsed, dict):
                raise TypeError(f"Expected JSON-RPC object, got {type(parsed).__name__}")
            return parsed

    def initialize(self) -> dict[str, Any]:
        init_res = self.rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "testzeus-hercules-mcp-harness", "version": "1.0.0"},
            },
        )
        if "result" in init_res and "error" not in init_res:
            self.notify("notifications/initialized")
        return init_res

    def list_tools(self, max_pages: int = 50) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _ in range(max_pages):
            params: dict[str, Any] = {}
            if cursor is not None:
                params["cursor"] = cursor
            res = self.rpc("tools/list", params)
            result = res.get("result", {})
            if isinstance(result, dict):
                page_tools = result.get("tools", [])
                if isinstance(page_tools, list):
                    tools.extend(page_tools)
                next_cursor = result.get("nextCursor")
                if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
                    break
                seen_cursors.add(next_cursor)
                cursor = next_cursor
            else:
                break
        return tools

    def call_read_only_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if name not in self.allowlist:
            raise PermissionError(
                f"Tool '{name}' is blocked by the read-only test harness allowlist."
            )
        return self.rpc("tools/call", {"name": name, "arguments": arguments or {}})

    def verify_server(self, min_tools: int = 1) -> AssertionReport:
        errors: list[str] = []
        init = self.initialize()
        server_info = init.get("result", {}).get("serverInfo", {})
        if not isinstance(server_info, dict) or not server_info.get("name"):
            errors.append("Missing serverInfo.name in initialize response")

        tools = self.list_tools()
        names: list[str] = []
        for idx, tool in enumerate(tools):
            if not isinstance(tool, dict) or not tool.get("name"):
                errors.append(f"Tool at index {idx} is missing a valid name")
                continue
            names.append(str(tool["name"]))
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict) or (
                "type" in schema and not isinstance(schema["type"], str)
            ):
                errors.append(
                    f"Tool '{tool['name']}' has missing or invalid inputSchema (expected JSON object)"
                )

        if len(names) < min_tools:
            errors.append(f"Expected at least {min_tools} tools, found {len(names)}")

        return AssertionReport(
            endpoint=self.endpoint,
            passed=len(errors) == 0,
            tool_count=len(names),
            tools=names,
            errors=errors,
            server_info=server_info if isinstance(server_info, dict) else {},
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TestZeus Hercules Streamable HTTP MCP harness")
    parser.add_argument("--live", action="store_true", help="Run live keyless MCP probe")
    parser.add_argument("--endpoint", default=MCP_ENDPOINT, help="Streamable HTTP MCP endpoint")
    parser.add_argument("--min-tools", type=int, default=1, help="Minimum expected tool count")
    args = parser.parse_args(argv)

    if args.live:
        harness = ReadOnlyMCPHarness(endpoint=args.endpoint)
        report = harness.verify_server(min_tools=args.min_tools)
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if report.passed else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
