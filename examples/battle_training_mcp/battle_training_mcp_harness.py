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
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any

MCP_ENDPOINT = "https://api.battle.training/mcp"
MCP_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS: frozenset[str] = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18"}
)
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


def _decode_sse_payload(payload: str) -> list[Any]:
    payload = payload.strip()
    if not payload or payload == "[DONE]":
        return []
    try:
        item = json.loads(payload)
    except ValueError:
        return []
    return item if isinstance(item, list) else [item]


def _matches_rpc_id(item: Any, expected_id: int) -> bool:
    return (
        isinstance(item, dict)
        and item.get("jsonrpc") == "2.0"
        and item.get("id") == expected_id
        and ("result" in item or "error" in item)
    )


def _is_ping_request(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and item.get("method") == "ping"
        and "id" in item
        and item["id"] is not None
        and "result" not in item
        and "error" not in item
    )


def validate_initialize_result(init_res: dict[str, Any]) -> list[str]:
    """Validate required MCP initialize response fields and protocol version."""
    errors: list[str] = []
    if not isinstance(init_res, dict):
        return [f"initialize returned non-object payload: {type(init_res).__name__}"]
    if "error" in init_res:
        return [f"initialize RPC error: {init_res['error']}"]
    result = init_res.get("result")
    if not isinstance(result, dict):
        return ["Missing or invalid 'result' object in initialize response"]

    protocol_version = result.get("protocolVersion")
    if not isinstance(protocol_version, str) or not protocol_version:
        errors.append("Missing protocolVersion in initialize response")
    elif protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
        errors.append(
            f"Unsupported protocolVersion '{protocol_version}' "
            f"(supported: {', '.join(sorted(SUPPORTED_PROTOCOL_VERSIONS))})"
        )

    capabilities = result.get("capabilities")
    if not isinstance(capabilities, dict):
        errors.append("Missing or invalid capabilities object in initialize response")

    server_info = result.get("serverInfo")
    if not isinstance(server_info, dict):
        errors.append("Missing or invalid serverInfo object in initialize response")
    else:
        if not isinstance(server_info.get("name"), str) or not server_info["name"].strip():
            errors.append("Missing serverInfo.name in initialize response")
        if not isinstance(server_info.get("version"), str) or not server_info["version"].strip():
            errors.append("Missing serverInfo.version in initialize response")

    return errors


def _remaining_timeout(deadline: float | None) -> float | None:
    """Return remaining seconds before ``deadline`` or raise ``TimeoutError``."""
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("MCP response exceeded overall RPC deadline")
    return remaining


def _read_body_with_deadline(resp: Any, deadline: float | None = None) -> bytes:
    """Read an HTTP response body incrementally under an overall RPC deadline."""
    chunks: list[bytes] = []
    read_fn = getattr(resp, "read1", None) or resp.read
    while True:
        remaining = _remaining_timeout(deadline)
        if remaining is not None:
            _set_response_socket_timeout(resp, remaining)
        chunk = read_fn(4096)
        _remaining_timeout(deadline)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _set_response_socket_timeout(resp: Any, remaining: float) -> None:
    """Tighten underlying socket timeout so a stalled read cannot outlive the deadline."""
    raw = getattr(getattr(resp, "fp", None), "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        try:
            sock.settimeout(remaining)
        except OSError:
            pass


def _iter_sse_lines(resp: Any, deadline: float | None = None):
    """Yield decoded SSE lines incrementally, splitting on CRLF, LF, or lone CR."""
    buf = bytearray()
    skip_next_lf = False
    first_line = True
    read_fn = getattr(resp, "read1", None) or (lambda _n: resp.read(1))
    while True:
        remaining = _remaining_timeout(deadline)
        if remaining is not None:
            _set_response_socket_timeout(resp, remaining)
        chunk = read_fn(4096)
        _remaining_timeout(deadline)
        if not chunk:
            break
        for b in chunk:
            if skip_next_lf:
                skip_next_lf = False
                if b == 10:  # '\n'
                    continue
            if b == 13:  # '\r'
                line = buf.decode("utf-8", "replace")
                buf.clear()
                if first_line:
                    line = line.removeprefix("\ufeff")
                    first_line = False
                yield line
                skip_next_lf = True
            elif b == 10:  # '\n'
                line = buf.decode("utf-8", "replace")
                buf.clear()
                if first_line:
                    line = line.removeprefix("\ufeff")
                    first_line = False
                yield line
            else:
                buf.append(b)
    if buf:
        line = buf.decode("utf-8", "replace")
        if first_line:
            line = line.removeprefix("\ufeff")
        yield line


def _iter_sse_events(text: str) -> list[Any]:
    """Decode complete SSE events, joining multi-line ``data:`` fields with newlines."""
    text = text.removeprefix("\ufeff")
    items: list[Any] = []
    data_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if line == "":
            if data_lines:
                items.extend(_decode_sse_payload("\n".join(data_lines)))
                data_lines = []
        elif line.startswith("data:"):
            data_lines.append(line[5:].removeprefix(" "))
    if data_lines:
        items.extend(_decode_sse_payload("\n".join(data_lines)))
    return items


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
        candidates.extend(_iter_sse_events(text))
    if not candidates:
        return text
    if expected_id is not None:
        for item in candidates:
            if _matches_rpc_id(item, expected_id):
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
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self.endpoint = endpoint
        self.allowlist = allowlist
        self.timeout = timeout
        self.session_id: str | None = None
        self.protocol_version: str = MCP_PROTOCOL_VERSION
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
                "MCP-Protocol-Version": self.protocol_version,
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

    def _send_response(
        self, req_id: Any, result: dict[str, Any], deadline: float | None = None
    ) -> None:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": result,
        }
        req = self._build_request(payload)
        remaining = _remaining_timeout(deadline)
        timeout = self.timeout if remaining is None else remaining
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if "mcp-session-id" in hdrs:
                self.session_id = hdrs["mcp-session-id"]
            resp.read()

    def _read_sse_for_id(
        self, resp: Any, expected_id: int, deadline: float | None = None
    ) -> dict[str, Any]:
        """Consume an SSE response incrementally and stop once ``expected_id`` arrives."""
        data_lines: list[str] = []
        for line in _iter_sse_lines(resp, deadline=deadline):
            _remaining_timeout(deadline)
            if line == "":
                if data_lines:
                    for item in _decode_sse_payload("\n".join(data_lines)):
                        if _is_ping_request(item):
                            self._send_response(item["id"], {}, deadline=deadline)
                            continue
                        if _matches_rpc_id(item, expected_id):
                            return item
                    data_lines = []
            elif line.startswith("data:"):
                data_lines.append(line[5:].removeprefix(" "))
        if data_lines:
            for item in _decode_sse_payload("\n".join(data_lines)):
                if _is_ping_request(item):
                    self._send_response(item["id"], {}, deadline=deadline)
                    continue
                if _matches_rpc_id(item, expected_id):
                    return item
        raise ValueError(f"No JSON-RPC response matching id={expected_id} found in SSE stream")

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "tools/call":
            tool_name = params.get("name") if isinstance(params, dict) else None
            if not isinstance(tool_name, str) or tool_name not in self.allowlist:
                raise PermissionError(
                    f"Tool '{tool_name}' is blocked by the read-only test harness allowlist."
                )
        req_id = self._next_id()
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        req = self._build_request(payload)
        deadline = time.monotonic() + self.timeout
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if "mcp-session-id" in hdrs:
                self.session_id = hdrs["mcp-session-id"]
            content_type = hdrs.get("content-type", "").lower()
            if "text/event-stream" in content_type:
                return self._read_sse_for_id(resp, expected_id=req_id, deadline=deadline)
            raw_body = _read_body_with_deadline(resp, deadline=deadline)
            parsed = parse_json_or_sse(raw_body, expected_id=req_id)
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
        if not validate_initialize_result(init_res):
            self.protocol_version = init_res["result"]["protocolVersion"]
            self.notify("notifications/initialized")
        return init_res

    def list_tools(self, max_pages: int = 50) -> list[dict[str, Any]]:
        if max_pages < 1:
            raise ValueError("max_pages must be >= 1")
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for page_idx in range(max_pages):
            params: dict[str, Any] = {}
            if cursor is not None:
                params["cursor"] = cursor
            res = self.rpc("tools/list", params)
            if "error" in res:
                raise RuntimeError(f"tools/list RPC error: {res['error']}")
            result = res.get("result")
            if not isinstance(result, dict):
                raise TypeError(
                    f"tools/list returned invalid result payload: {type(result).__name__}"
                )
            if "tools" not in result:
                raise TypeError("tools/list response missing required 'tools' field")
            page_tools = result["tools"]
            if not isinstance(page_tools, list):
                raise TypeError("tools/list returned non-list 'tools' field")
            tools.extend(page_tools)
            next_cursor = result.get("nextCursor")
            if next_cursor is None or next_cursor == "":
                return tools
            if not isinstance(next_cursor, str):
                raise TypeError(
                    f"tools/list returned non-string nextCursor: {type(next_cursor).__name__}"
                )
            if next_cursor in seen_cursors:
                raise RuntimeError(
                    f"tools/list pagination loop detected on repeated cursor '{next_cursor}'"
                )
            if page_idx + 1 >= max_pages:
                raise RuntimeError(
                    f"tools/list pagination exceeded max_pages={max_pages} "
                    f"with cursor '{next_cursor}' still pending"
                )
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return tools

    def call_read_only_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if name not in self.allowlist:
            raise PermissionError(
                f"Tool '{name}' is blocked by the read-only test harness allowlist."
            )
        return self.rpc("tools/call", {"name": name, "arguments": arguments or {}})

    def verify_server(self, min_tools: int = 1, max_pages: int = 50) -> AssertionReport:
        errors: list[str] = []
        init = self.initialize()
        init_errors = validate_initialize_result(init)
        errors.extend(init_errors)
        raw_result = init.get("result") if isinstance(init, dict) else None
        server_info = (
            raw_result.get("serverInfo", {}) if isinstance(raw_result, dict) else {}
        )
        if init_errors:
            return AssertionReport(
                endpoint=self.endpoint,
                passed=False,
                tool_count=0,
                tools=[],
                errors=errors,
                server_info=server_info if isinstance(server_info, dict) else {},
            )

        try:
            tools = self.list_tools(max_pages=max_pages)
        except (RuntimeError, TypeError) as exc:
            errors.append(str(exc))
            tools = []
        names: list[str] = []
        seen_names: set[str] = set()
        for idx, tool in enumerate(tools):
            tool_name = tool.get("name") if isinstance(tool, dict) else None
            if not isinstance(tool_name, str) or not tool_name.strip():
                errors.append(f"Tool at index {idx} is missing a valid string name")
                continue
            if tool_name in seen_names:
                errors.append(f"Duplicate tool name '{tool_name}' returned during discovery")
                continue
            seen_names.add(tool_name)
            names.append(tool_name)
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict) or (
                "type" in schema and not isinstance(schema["type"], str)
            ):
                errors.append(
                    f"Tool '{tool_name}' has missing or invalid inputSchema (expected JSON object)"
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
