"""Wire tests for the Django view adapter (ADR 0001 spike D1-D8), through Django's WSGI and ASGI clients."""

import asyncio
import hashlib
import json
import sys
import threading

import pytest
from django.test import AsyncClient, Client

# The test hook runs a query, as a merchant hook would; threads need real transactions.
pytestmark = pytest.mark.django_db(transaction=True)

MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
}
ACCEPT = "application/json, text/event-stream"


def modern(method, params=None):
    params = dict(params or {}, _meta=MODERN)
    headers = {"Accept": ACCEPT, "MCP-Protocol-Version": "2026-07-28", "MCP-Method": method}
    if method == "tools/call":
        headers["MCP-Name"] = params["name"]
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}), headers


def search(catalog, **extra):
    arguments = {"meta": {"ucp-agent": {"profile": "https://p.example/x"}}, "catalog": catalog}
    body, headers = modern("tools/call", {"name": "search_catalog", "arguments": arguments})
    return body, {**headers, **extra}


def post(path, body, headers):
    response = Client().post(path, body, content_type="application/json", headers=headers)
    return response.status_code, json.loads(response.content)


def test_no_django_mcp_server_or_drf_loaded():
    assert "mcp_server" not in sys.modules and "rest_framework" not in sys.modules


def test_lists_exact_tool_schemas_and_returns_structured_content():
    _, listed = post("/ucp/mcp", *modern("tools/list"))
    (tool,) = listed["result"]["tools"]
    assert tool["name"] == "search_catalog"
    assert tool["inputSchema"] == {"type": "object", "required": ["meta", "catalog"]}
    assert tool["outputSchema"] == {"type": "object", "required": ["ucp", "products"]}
    status, body = post("/ucp/mcp", *search({"query": "boots"}))
    assert status == 200
    assert body["result"]["structuredContent"]["products"] == []
    assert json.loads(body["result"]["content"][0]["text"]) == body["result"]["structuredContent"]


def test_legacy_2025_initialize_then_call_is_stateless():
    init = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "0"},
            },
        }
    )
    response = Client().post("/ucp/mcp", init, content_type="application/json", headers={"Accept": ACCEPT})
    assert response.status_code == 200 and "Mcp-Session-Id" not in response.headers
    assert json.loads(response.content)["result"]["protocolVersion"] == "2025-11-25"
    call = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "search_catalog", "arguments": {"meta": {}, "catalog": {"query": "x"}}},
        }
    )
    status, body = post("/ucp/mcp", call, {"Accept": ACCEPT, "MCP-Protocol-Version": "2025-11-25"})
    assert status == 200 and body["result"]["structuredContent"]["seen"]["catalog"] == {"query": "x"}


def test_raw_request_bytes_reach_the_tool_unchanged():
    body, headers = search({"query": "spaced   json"})
    body = body.replace('"jsonrpc": "2.0"', '"jsonrpc":   "2.0"')
    _, response = post("/ucp/mcp", body, headers)
    assert response["result"]["structuredContent"]["seen"]["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()


def test_jsonrpc_error_passes_through_and_crash_is_hidden():
    _, body = post("/ucp/mcp", *search("fail-discovery"))
    assert body["error"] == {"code": -32001, "message": "UCP discovery failed", "data": {"code": "profile_unreachable"}}
    _, body = post("/ucp/mcp", *search("crash"))
    assert body["error"] == {"code": -32603, "message": "Internal server error"}


def test_view_owns_auth_status_body_and_principal():
    status, body = post("/secure/mcp", *search({"query": "x"}))
    assert status == 401 and body["error"] == {"code": -32000, "message": "Unauthorized"}
    status, body = post("/secure/mcp", *search({"query": "x"}, Authorization="Bearer ok"))
    assert status == 200 and body["result"]["structuredContent"]["seen"]["principal"] == "agent"


def test_wsgi_threads_are_isolated():
    results, errors = {}, []

    def worker(i):
        try:
            results[i] = post("/ucp/mcp", *search({"i": i}, **{"X-Probe": str(i)}))[1]["result"]
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(32)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert all(results[i]["structuredContent"]["seen"]["probe"] == str(i) for i in range(32))


def test_asgi_concurrent_requests_are_isolated():
    async def one(i):
        body, headers = search({"i": i}, **{"X-Probe": str(i)})
        response = await AsyncClient().post("/ucp/mcp", body, content_type="application/json", headers=headers)
        return i, response.status_code, json.loads(response.content)

    async def main():
        return await asyncio.wait_for(asyncio.gather(*[one(i) for i in range(32)]), 30)

    for i, status, body in asyncio.run(main()):
        assert status == 200 and body["result"]["structuredContent"]["seen"]["probe"] == str(i)
