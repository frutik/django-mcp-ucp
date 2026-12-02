"""Spike evidence for ADR 0001 alternative: plain mcp SDK + our own Django view, no django-mcp-server, no DRF.

    cd audit && ../vendor/django-mcp-server/.venv/bin/python -m pytest -q direct_sdk -p no:cacheprovider
"""
import asyncio
import hashlib
import json
import os
import sys
import threading

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "direct_sdk.settings")
django.setup()

from django.test import AsyncClient, Client  # noqa: E402

MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
          "io.modelcontextprotocol/clientCapabilities": {},
          "io.modelcontextprotocol/clientInfo": {"name": "spike", "version": "0"}}
ACCEPT = "application/json, text/event-stream"


def modern(method, params=None):
    params = dict(params or {}, _meta=MODERN)
    headers = {"Accept": ACCEPT, "MCP-Protocol-Version": "2026-07-28", "MCP-Method": method}
    if method == "tools/call":
        headers["MCP-Name"] = params["name"]
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}), headers


def search(catalog, **extra):
    body, headers = modern("tools/call", {"name": "search_catalog",
                                          "arguments": {"meta": {"ucp-agent": {"profile": "https://p.example/x"}},
                                                        "catalog": catalog}})
    return body, {**headers, **extra}


def post(path, body, headers, client=None):
    r = (client or Client()).post(path, body, content_type="application/json", headers=headers)
    return r.status_code, json.loads(r.content)


def test_no_base_framework_or_drf_loaded():
    assert "mcp_server" not in sys.modules and "rest_framework" not in sys.modules


def test_wsgi_modern_protocol_lists_exact_schemas_and_returns_structured_content():
    _, listed = post("/ucp/mcp", *modern("tools/list"))
    (tool,) = listed["result"]["tools"]
    assert tool["name"] == "search_catalog"
    assert tool["inputSchema"]["required"] == ["meta", "catalog"]
    assert tool["outputSchema"] == {"type": "object", "required": ["ucp", "products"]}
    status, body = post("/ucp/mcp", *search({"query": "boots"}))
    result = body["result"]
    assert status == 200 and result["structuredContent"]["products"] == []
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]


def test_wsgi_legacy_2025_initialize_then_call_stateless():
    init = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                  "clientInfo": {"name": "spike", "version": "0"}}})
    status, body = post("/ucp/mcp", init, {"Accept": ACCEPT})
    assert status == 200 and body["result"]["protocolVersion"] == "2025-11-25"
    assert "Mcp-Session-Id" not in Client().post("/ucp/mcp", init, content_type="application/json",
                                                 headers={"Accept": ACCEPT}).headers  # stateless: no session
    call = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                       "params": {"name": "search_catalog", "arguments": {"meta": {}, "catalog": {"query": "x"}}}})
    status, body = post("/ucp/mcp", call, {"Accept": ACCEPT, "MCP-Protocol-Version": "2025-11-25"})
    assert status == 200 and body["result"]["structuredContent"]["seen"]["catalog"] == {"query": "x"}


def test_raw_request_bytes_reach_the_tool_unchanged():
    body, headers = search({"query": "spaced   json"})
    body = body.replace('"jsonrpc": "2.0"', '"jsonrpc":   "2.0"')  # formatting a re-serializer would lose
    _, response = post("/ucp/mcp", body, headers)
    assert response["result"]["structuredContent"]["seen"]["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()


def test_jsonrpc_errors_and_hidden_crashes():
    status, body = post("/ucp/mcp", *search("fail-discovery"))
    assert body["error"] == {"code": -32001, "message": "UCP discovery failed",
                             "data": {"code": "profile_unreachable", "content": "timeout"}}
    status, body = post("/ucp/mcp", *search("crash"))
    assert "secret" not in json.dumps(body)
    print("crash ->", status, body)  # recorded in the ADR: what the low-level server does with a crash


def test_view_owns_auth_status_and_jsonrpc_body():
    status, body = post("/secure/mcp", *search({"query": "x"}))
    assert status == 401 and body["error"] == {"code": -32000, "message": "Unauthorized"}
    status, body = post("/secure/mcp", *search({"query": "x"}, Authorization="Bearer ok"))
    assert status == 200 and "result" in body


def test_wsgi_threads_isolated_and_orm_usable():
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


def test_asgi_concurrent_calls_isolated_and_orm_usable():
    async def one(i):
        body, headers = search({"i": i}, **{"X-Probe": str(i)})
        r = await AsyncClient().post("/ucp/mcp", body, content_type="application/json", headers=headers)
        return i, r.status_code, json.loads(r.content)

    async def main():
        return await asyncio.wait_for(asyncio.gather(*[one(i) for i in range(32)]), 30)

    for i, status, body in asyncio.run(main()):
        assert status == 200 and body["result"]["structuredContent"]["seen"]["probe"] == str(i)
