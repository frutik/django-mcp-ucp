"""Spike server on the SDK's public low-level `Server`: we publish exact schemas and own every result."""
import hashlib
import json

from asgiref.sync import sync_to_async
from django.db import connection
from django.urls import path
from mcp.server import Server
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, ListToolsResult, TextContent, Tool

from .view import current_request, mcp_view

INPUT_SCHEMA = {"type": "object", "required": ["meta", "catalog"],
                "properties": {"meta": {"type": "object"}, "catalog": {"type": "object"}}}
OUTPUT_SCHEMA = {"type": "object", "required": ["ucp", "products"]}
SEARCH = Tool(name="search_catalog", description="Search for products.", input_schema=INPUT_SCHEMA,
              output_schema=OUTPUT_SCHEMA)


def _merchant_search(catalog):
    """Stands in for the merchant hook: sync, uses the Django ORM connection."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    request = current_request.get()
    return {"probe": request.headers.get("X-Probe"),
            "body_sha256": hashlib.sha256(request.body).hexdigest(), "catalog": catalog}


async def list_tools(ctx, params):
    return ListToolsResult(tools=[SEARCH])


async def call_tool(ctx, params):
    if params.name != "search_catalog":
        raise MCPError(code=INVALID_PARAMS, message=f"Unknown tool: {params.name}")
    catalog = (params.arguments or {}).get("catalog")
    if catalog == "fail-discovery":
        raise MCPError(code=-32001, message="UCP discovery failed",
                       data={"code": "profile_unreachable", "content": "timeout"})
    if catalog == "crash":
        raise RuntimeError("SELECT secret FROM internal_index")
    seen = await sync_to_async(_merchant_search, thread_sensitive=True)(catalog)
    payload = {"ucp": {"version": "2026-08-25"}, "products": [], "seen": seen}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))], structured_content=payload)


server = Server("commerce", on_list_tools=list_tools, on_call_tool=call_tool)

urlpatterns = [
    path("ucp/mcp", mcp_view(server)),
    path("secure/mcp", mcp_view(server, authenticate=lambda r: r.headers.get("Authorization") == "Bearer ok")),
]
