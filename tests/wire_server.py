"""Test-only MCP server used by the transport wire tests."""

import hashlib
import json

from asgiref.sync import sync_to_async
from django.db import connection
from mcp.server import Server
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, ListToolsResult, TextContent, Tool

from django_mcp_ucp.transport import current_request

TOOL = Tool(
    name="search_catalog",
    description="Test tool.",
    input_schema={"type": "object", "required": ["meta", "catalog"]},
    output_schema={"type": "object", "required": ["ucp", "products"]},
)


def _sync_hook(catalog):
    with connection.cursor() as cursor:  # a sync merchant hook may use the ORM
        cursor.execute("SELECT 1")
    request = current_request.get()
    return {
        "probe": request.headers.get("X-Probe"),
        "principal": getattr(request, "ucp_principal", None),
        "body_sha256": hashlib.sha256(request.body).hexdigest(),
        "catalog": catalog,
    }


async def list_tools(ctx, params):
    return ListToolsResult(tools=[TOOL])


async def call_tool(ctx, params):
    if params.name != TOOL.name:
        raise MCPError(code=INVALID_PARAMS, message=f"Unknown tool: {params.name}")
    catalog = (params.arguments or {}).get("catalog")
    if catalog == "fail-discovery":
        raise MCPError(code=-32001, message="UCP discovery failed", data={"code": "profile_unreachable"})
    if catalog == "crash":
        raise RuntimeError("SELECT secret FROM internal_index")
    seen = await sync_to_async(_sync_hook, thread_sensitive=True)(catalog)
    payload = {"ucp": {"version": "2026-08-25"}, "products": [], "seen": seen}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))], structured_content=payload)


server = Server("wire-test", on_list_tools=list_tools, on_call_tool=call_tool)
