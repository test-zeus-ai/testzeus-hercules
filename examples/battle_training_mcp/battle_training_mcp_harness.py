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


def parse_json_or_sse(raw: bytes) -> Any:
    """Decode either JSON or Streamable HTTP SSE (`data: {...}`) responses."""
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    for line in text.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload and payload != "[DONE]":
                try:
                    return json.loads(payload)
                except ValueError:
                    continue
    return text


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

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "User-Agent": "testzeus-hercules-mcp-example/1.0",
            },
        )
        if self.session_id:
            req.add_header("Mcp-Session-Id", self.session_id)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if "mcp-session-id" in hdrs:
                self.session_id = hdrs["mcp-session-id"]
            parsed = parse_json_or_sse(resp.read())
            if not isinstance(parsed, dict):
                raise TypeError(f"Expected JSON-RPC object, got {type(parsed).__name__}")
            return parsed

    def initialize(self) -> dict[str, Any]:
        return self.rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "testzeus-hercules-mcp-harness", "version": "1.0.0"},
            },
        )

    def list_tools(self) -> list[dict[str, Any]]:
        res = self.rpc("tools/list", {})
        return list(res.get("result", {}).get("tools", []))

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
            if "inputSchema" not in tool:
                errors.append(f"Tool '{tool['name']}' is missing inputSchema")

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
