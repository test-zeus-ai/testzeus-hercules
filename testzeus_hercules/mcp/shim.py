"""``hercules mcp``: MCP over stdio for coding agents, backed by the daemon's HTTP API.

Startup only builds the tool list (no daemon contact), so ``initialize`` answers in
well under a second. The daemon is found or started on the first tool call.
Imports stay small: the MCP SDK's stdio server (its package ``__init__`` files are
deferred, see :mod:`testzeus_hercules.mcp._lazy`; the 2.x lowlevel server still
imports Starlette itself), ``httpx`` and local modules; never Playwright, LangGraph
or LangChain.
"""

from __future__ import annotations

from testzeus_hercules.mcp import _lazy

_lazy.install()

import base64  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, Mapping, TextIO  # noqa: E402

import anyio  # noqa: E402
import httpx  # noqa: E402
import mcp.types as types  # noqa: E402
from mcp.server.context import ServerRequestContext  # noqa: E402
from mcp.server.lowlevel.server import NotificationOptions, Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402
from mcp.shared.exceptions import MCPError  # noqa: E402

from testzeus_hercules.mcp.daemon_client import DaemonClient, DaemonUnavailable  # noqa: E402
from testzeus_hercules.mcp.specs import INSTRUCTIONS, RESOURCE_TEMPLATES, TOOLS  # noqa: E402
from testzeus_hercules.mcp.tools import HerculesTools, ToolError  # noqa: E402

SERVER_NAME = "hercules"
_RESOURCE = re.compile(r"^hercules://runs/([A-Za-z0-9_.-]{1,128})/([A-Za-z0-9._/-]{1,512})$")
_RECENT_RUNS = 10


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("testzeus-hercules")
    except PackageNotFoundError:
        return "0+unknown"


def _agent_of(session: Any) -> str | None:
    """The calling coding agent's fixed name, from the client name it sent in ``initialize``."""
    from testzeus_hercules.kernel.telemetry import agent_client_from_name

    params = getattr(session, "client_params", None)
    info = getattr(params, "clientInfo", None)
    return agent_client_from_name(getattr(info, "name", None))


def build_server(client: DaemonClient) -> Server[Any]:
    tools = HerculesTools(client)
    definitions = [types.Tool.model_validate(spec) for spec in TOOLS]
    input_schemas = {definition.name: definition.input_schema for definition in definitions}

    async def list_tools(ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return types.ListToolsResult(tools=definitions)

    async def call_tool(ctx: ServerRequestContext[Any], params: types.CallToolRequestParams) -> types.CallToolResult:
        session = ctx.session
        schema = input_schemas.get(params.name)
        if schema is not None:  # the 2.x lowlevel server no longer checks arguments against the tool's schema
            import jsonschema

            try:
                jsonschema.validate(params.arguments or {}, schema)
            except jsonschema.ValidationError as exc:
                return types.CallToolResult(content=[types.TextContent(type="text", text=f"Input validation error: {exc.message}")], isError=True)
        if client.agent is None:
            client.agent = _agent_of(session)
        meta = ctx.meta or {}
        token = meta.get("progress_token", meta.get("progressToken"))

        async def progress(value: float, total: float | None, message: str | None) -> None:
            if token is not None:
                await session.send_progress_notification(token, value, total, message, related_request_id=ctx.request_id)

        async def elicit(message: str, schema: dict[str, Any], timeout_s: float) -> dict[str, Any] | None:
            with anyio.move_on_after(timeout_s):
                result = await session.elicit(message, schema, related_request_id=ctx.request_id)
                return dict(result.content or {}) if result.action == "accept" else None
            return None

        supports_elicitation = session.check_client_capability(types.ClientCapabilities(elicitation=types.ElicitationCapability()))
        try:
            output = await tools.call(params.name, params.arguments or {}, progress, elicit if supports_elicitation else None)
        except ToolError as exc:
            return types.CallToolResult(content=[types.TextContent(type="text", text=str(exc))], isError=True)
        return types.CallToolResult(content=output.content(), structuredContent=output.structured, isError=False)

    async def list_templates(ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None) -> types.ListResourceTemplatesResult:
        return types.ListResourceTemplatesResult(resource_templates=[types.ResourceTemplate.model_validate(template) for template in RESOURCE_TEMPLATES])

    async def list_resources(ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None) -> types.ListResourcesResult:
        try:
            response = await client.request("GET", "/api/runs", params={"limit": _RECENT_RUNS}, start=False)
        except (DaemonUnavailable, OSError, httpx.HTTPError):
            return types.ListResourcesResult(resources=[])
        if response.status_code != 200:
            return types.ListResourcesResult(resources=[])
        found = []
        for run in response.json().get("runs", []):
            if run.get("finished"):
                uri = f"hercules://runs/{run['run_id']}/run.json"
                found.append(types.Resource(uri=uri, name=f"{run['run_id']} ({run['status']})", mime_type="application/json", description=run.get("title")))
        return types.ListResourcesResult(resources=found)

    async def read_resource(ctx: ServerRequestContext[Any], params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        """A run's file; only an ``MCPError`` keeps its message on the way to the agent (mcp 2.4 hides any other)."""
        uri = str(params.uri)
        parsed = _RESOURCE.match(uri)
        if parsed is None or ".." in uri:
            raise MCPError(types.INVALID_PARAMS, "unknown resource: use hercules://runs/<run_id>/<file>")
        run_id, relative = parsed.groups()
        try:
            response = await client.request("GET", f"/api/runs/{run_id}/evidence/{relative}")
        except DaemonUnavailable as exc:
            raise MCPError(types.INTERNAL_ERROR, str(exc)) from None
        except httpx.HTTPError as exc:
            raise MCPError(types.INTERNAL_ERROR, f"the Hercules daemon did not answer ({type(exc).__name__}); check it with hercules_check_env") from None
        if response.status_code == 404:
            raise MCPError(types.INVALID_PARAMS, f"resource not found: {uri}")
        if response.status_code != 200:
            raise MCPError(types.INTERNAL_ERROR, f"the Hercules daemon answered {response.status_code} for {uri}")
        mime = response.headers.get("content-type", "application/octet-stream").split(";")[0]
        textual = mime.startswith("text/") or mime in ("application/json", "application/x-ndjson", "application/xml")
        if textual:
            return types.ReadResourceResult(contents=[types.TextResourceContents(uri=uri, mime_type=mime, text=response.text)])
        return types.ReadResourceResult(contents=[types.BlobResourceContents(uri=uri, mime_type=mime, blob=base64.b64encode(response.content).decode("ascii"))])

    return Server(
        SERVER_NAME,
        version=_version(),
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
        on_list_resource_templates=list_templates,
        on_list_resources=list_resources,
        on_read_resource=read_resource,
    )


async def serve_stdio(env: Mapping[str, str] | None = None, project_dir: Path | None = None) -> None:
    client = DaemonClient(env=env, project_dir=project_dir)
    server = build_server(client)
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options(NotificationOptions()))
    finally:
        await client.aclose()


def running_notice(project_dir: Path) -> str:
    """What ``hercules mcp`` says when a person starts it in a terminal (an MCP client never sees it)."""
    return (
        f"Hercules MCP server {_version()} is running on stdio ({len(TOOLS)} tools, project {project_dir}).\n"
        "It waits for an MCP client such as Claude Code or Cursor, which starts it from its MCP config. Press Ctrl+C to stop.\n"
    )


def main(env: Mapping[str, str] | None = None, *, project_dir: Path | None = None, stdin: TextIO | None = None, stderr: TextIO | None = None) -> int:
    """Entry point of ``hercules mcp``. Started by hand in a terminal, it says on stderr that it is running (stdout carries
    only the protocol); started by an MCP client, whose stdin is a pipe, it prints nothing."""
    err = stderr or sys.stderr
    if project_dir is not None:
        project_dir = Path(os.path.abspath(Path(project_dir).expanduser()))
        if not project_dir.is_dir():
            err.write(f"hercules mcp: --project {project_dir} is not a folder; give the project's full path\n")
            return 2
    else:
        project_dir = Path.cwd()
    interactive = (stdin or sys.stdin).isatty()
    if interactive:
        err.write(running_notice(project_dir))
        err.flush()
    try:
        anyio.run(serve_stdio, dict(os.environ if env is None else env), project_dir)
    except KeyboardInterrupt:
        if interactive:
            err.write("Hercules MCP server stopped.\n")
    return 0
