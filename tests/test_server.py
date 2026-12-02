"""UCPServer on the wire: negotiation outcomes, error envelopes and HTTP statuses (C007-C010)."""

import json

import pytest
from django.test import Client
from mcp.server import Server
from mcp_types import Tool

from django_mcp_ucp.catalog.search import search_capability
from django_mcp_ucp.protocol.errors import UCPTransportError
from django_mcp_ucp.protocol.profiles import StaticProfileResolver
from django_mcp_ucp.server import UCPServer, result
from django_mcp_ucp.transport import mcp_view

from .test_profiles import PLATFORM

VERSION = "2026-08-25"
GOOD = "https://platform.example/profile.json"
NO_SEARCH = "https://nosearch.example/profile.json"
OLD = "https://old.example/profile.json"
UNREACHABLE = "https://down.example/profile.json"


class FakeSearch:
    capability = search_capability(VERSION)
    tools = {"search_catalog": Tool(name="search_catalog", description="t", input_schema={"type": "object"})}

    async def call(self, name, arguments, context):
        if arguments.get("catalog") == "crash":
            raise RuntimeError("SELECT secret FROM internal_index")
        return result(
            {
                "version": context.version,
                "capabilities": sorted(context.capabilities),
                "principal": context.principal,
                "profile": context.profile_url,
            }
        )


class Resolver(StaticProfileResolver):
    def resolve(self, url):
        if url == UNREACHABLE:
            raise UCPTransportError("profile_unreachable", "Unable to fetch agent profile: connection timeout")
        return super().resolve(url)


PROFILES = {
    GOOD: PLATFORM,
    NO_SEARCH: {**PLATFORM, "ucp": {**PLATFORM["ucp"], "capabilities": {}}},
    OLD: {"ucp": {"version": "2026-04-08"}},
}
public = UCPServer(
    name="pub",
    public_base_url="https://shop.example",
    toolsets=[FakeSearch()],
    profile_resolver=Resolver(PROFILES, VERSION),
)
secure = UCPServer(
    name="sec",
    public_base_url="https://shop.example",
    mcp_path="/ucp/mcp",
    toolsets=[FakeSearch()],
    profile_resolver=Resolver(PROFILES, VERSION),
    authenticate=lambda request: "agent-1" if request.headers.get("Authorization") == "Bearer ok" else None,
    authorize_profile=lambda principal, url: (principal, url) == ("agent-1", GOOD),
)


async def _internal_tools(ctx, params):
    from mcp_types import ListToolsResult

    return ListToolsResult(
        tools=[Tool(name="reindex_catalog", description="internal", input_schema={"type": "object"})]
    )


async def _internal_call(ctx, params):
    return result({"done": True})


internal_view = mcp_view(Server("internal", on_list_tools=_internal_tools, on_call_tool=_internal_call))
pytestmark = pytest.mark.urls("tests.server_urls")
MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"},
}


def rpc(method, params=None, path="/ucp/mcp", **headers):
    params = dict(params or {}, _meta=MODERN)
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "MCP-Method": method,
        **headers,
    }
    if method == "tools/call":
        headers["MCP-Name"] = params["name"]
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    response = Client().post(path, body, content_type="application/json", headers=headers)
    return response.status_code, json.loads(response.content)


def search(meta, catalog=None, name="search_catalog", **kwargs):
    return rpc(
        "tools/call", {"name": name, "arguments": {"meta": meta, "catalog": catalog or {"query": "x"}}}, **kwargs
    )


def agent(url):
    return {"ucp-agent": {"profile": url}}


def test_advertised_endpoint_is_routed_and_lists_tools():
    assert public.profile["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"] == "https://shop.example/ucp/mcp"
    status, body = rpc("tools/list")
    assert status == 200 and [t["name"] for t in body["result"]["tools"]] == ["search_catalog"]


def test_negotiated_call_gets_immutable_scoped_context():
    status, body = search(agent(GOOD))
    assert status == 200
    assert body["result"]["structuredContent"] == {
        "version": VERSION,
        "capabilities": ["dev.ucp.shopping.catalog.search"],
        "principal": None,
        "profile": GOOD,
    }


@pytest.mark.parametrize("meta", [None, {}, {"ucp-agent": {}}, {"ucp-agent": {"profile": 7}}])
def test_missing_or_malformed_metadata_is_invalid_profile_url(meta):
    status, body = search(meta)
    assert status == 400
    assert body["error"]["code"] == -32001 and body["error"]["data"]["code"] == "invalid_profile_url"


def test_unrecognized_profile_is_refused_without_fetching():
    status, body = search(agent("https://unknown.example/p.json"))
    assert status == 400 and body["error"]["data"]["code"] == "invalid_profile_url"


def test_unreachable_profile_is_424_with_spec_envelope():
    status, body = search(agent(UNREACHABLE))
    assert status == 424
    assert body["error"] == {
        "code": -32001,
        "message": "UCP discovery failed",
        "data": {"code": "profile_unreachable", "content": "Unable to fetch agent profile: connection timeout"},
    }


def test_incompatible_version_is_422_version_unsupported():
    status, body = search(agent(OLD))
    assert status == 422
    assert body["error"]["message"] == "Protocol version not supported"
    assert body["error"]["data"]["code"] == "version_unsupported"


def test_no_shared_capability_is_a_business_outcome():
    status, body = search(agent(NO_SEARCH))
    assert status == 200
    assert body["result"]["structuredContent"] == {
        "ucp": {"version": VERSION, "status": "error"},
        "messages": [
            {
                "type": "error",
                "code": "capabilities_incompatible",
                "content": "No compatible capabilities in the intersection",
                "severity": "unrecoverable",
            }
        ],
        "continue_url": "https://shop.example",
    }


def test_unknown_tool_and_crash():
    status, body = search(agent(GOOD), name="checkout")
    assert status == 400 and body["error"]["code"] == -32602
    status, body = search(agent(GOOD), catalog="crash")
    assert status == 500 and body["error"] == {"code": -32603, "message": "Internal server error"}


def test_identity_binding():
    status, body = search(agent(GOOD), path="/secure/ucp/mcp")
    assert status == 401 and body["error"] == {"code": -32000, "message": "Unauthorized"}
    status, body = search(agent(NO_SEARCH), path="/secure/ucp/mcp", Authorization="Bearer ok")
    assert status == 403 and body["error"] == {"code": -32000, "message": "Forbidden"}
    status, body = search(agent(GOOD), path="/secure/ucp/mcp", Authorization="Bearer ok")
    assert status == 200 and body["result"]["structuredContent"]["principal"] == "agent-1"


def test_mcp_endpoint_works_behind_default_middleware():
    from django.test import override_settings

    from .test_discovery import DEFAULT_MIDDLEWARE

    with override_settings(MIDDLEWARE=DEFAULT_MIDDLEWARE):
        status, body = search(agent(GOOD))
        assert status == 200 and "result" in body
        status, body = search(agent(GOOD), path="/secure/ucp/mcp", Authorization="Bearer ok")
        assert status == 200 and body["result"]["structuredContent"]["principal"] == "agent-1"


ENVELOPE = "https://ucp.dev/schemas/transports/mcp_tool_call.json"


@pytest.mark.parametrize("url", [GOOD, NO_SEARCH])
def test_results_match_the_official_mcp_tool_call_envelope(url):
    from django_mcp_ucp.protocol.validation import schema_store

    _, body = search(agent(url))
    validator = schema_store(VERSION).validator(ENVELOPE)
    assert list(validator.iter_errors({"jsonrpc": "2.0", "id": 1, "result": body["result"]})) == []


@pytest.mark.django_db(transaction=True)
def test_concurrent_asgi_calls_keep_their_own_principal_and_profile():
    import asyncio

    from django.test import AsyncClient

    async def call(authorization, url):
        params = {
            "name": "search_catalog",
            "arguments": {"meta": agent(url), "catalog": {"query": "x"}},
            "_meta": MODERN,
        }
        response = await AsyncClient().post(
            "/secure/ucp/mcp",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}),
            content_type="application/json",
            headers={
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2026-07-28",
                "MCP-Method": "tools/call",
                "MCP-Name": "search_catalog",
                "Authorization": authorization,
            },
        )
        return response.status_code, json.loads(response.content)

    async def main():
        return await asyncio.gather(*[call("Bearer ok", GOOD) if i % 2 else call("Bearer no", GOOD) for i in range(20)])

    for i, (status, body) in enumerate(asyncio.run(main())):
        if i % 2:
            assert status == 200 and body["result"]["structuredContent"]["principal"] == "agent-1"
            assert body["result"]["structuredContent"]["profile"] == GOOD
        else:
            assert status == 401


def test_internal_tools_never_reach_the_ucp_endpoint():  # C029
    status, body = rpc("tools/list", path="/internal/mcp")
    assert status == 200 and [t["name"] for t in body["result"]["tools"]] == ["reindex_catalog"]
    status, body = rpc("tools/list")
    assert [t["name"] for t in body["result"]["tools"]] == ["search_catalog"]
    status, body = rpc("tools/call", {"name": "reindex_catalog", "arguments": {"meta": agent(GOOD)}})
    assert status == 400 and body["error"]["code"] == -32602
