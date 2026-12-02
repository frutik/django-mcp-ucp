"""search_catalog on the wire: published schemas, validation, response construction, cursors (ADR 0008)."""

import json
import time
from decimal import Decimal
from unittest import mock
from urllib.parse import urldefrag, urljoin

import pytest
from django.core.exceptions import ImproperlyConfigured
from jsonschema.validators import validator_for
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from django_mcp_ucp.catalog import CatalogSearchToolset, CursorCodec, InvalidSearchRequest, SearchPage
from django_mcp_ucp.protocol.profiles import StaticProfileResolver
from django_mcp_ucp.server import UCPRequestContext, UCPServer

from .test_profiles import PLATFORM
from .test_schemas import FIXTURES

VERSION = "2026-08-25"
REQUEST = json.loads((FIXTURES / "mcp_L124_request.json").read_text())
RESPONSE = json.loads((FIXTURES / "mcp_L162_response.json").read_text())
PROFILE = REQUEST["params"]["arguments"]["meta"]["ucp-agent"]["profile"]
OTHER_PROFILE = "https://other.example/profile.json"
INCOMPATIBLE = "https://incompatible.example/profile.json"
OFFICIAL_PRODUCT = RESPONSE["result"]["structuredContent"]["products"][0]


class Shop(CatalogSearchToolset):
    """Fake merchant: the query selects behaviour; records what the toolset handed it."""

    seen = []
    codec = CursorCodec()

    def _search(self, request, context):
        from django.db import connection

        with connection.cursor() as cursor:  # sync hooks may use the ORM
            cursor.execute("SELECT 1")
        self.seen.append(request)
        query = request.get("query")
        if query == "blue running shoes":
            return SearchPage(
                products=[OFFICIAL_PRODUCT], pagination=RESPONSE["result"]["structuredContent"]["pagination"]
            )
        if query == "ordered":
            return SearchPage(products=[{**OFFICIAL_PRODUCT, "id": i} for i in ("c", "a", "b")])
        if query == "no price":
            return SearchPage(products=[{k: v for k, v in OFFICIAL_PRODUCT.items() if k != "price_range"}])
        if query == "decimal":
            return SearchPage(products=[{**OFFICIAL_PRODUCT, "rating": {"value": Decimal("4.5"), "scale_max": 5}}])
        if query == "not a page":
            return {"products": []}
        if query == "merchant rule":
            raise InvalidSearchRequest("Queries must be at least 3 characters")
        if query == "paged":
            offset = self.codec.decode(request, context) or 0
            return SearchPage(
                products=[],
                pagination={"has_next_page": True, "cursor": self.codec.encode(offset + 1, request, context)},
            )
        return SearchPage(products=[])


class AsyncShop(CatalogSearchToolset):
    async def _search(self, request, context):
        return SearchPage(products=[{**OFFICIAL_PRODUCT, "id": "async"}])


INCOMPATIBLE_PROFILE = {**PLATFORM, "ucp": {**PLATFORM["ucp"], "capabilities": {}}}
server = UCPServer(
    name="catalog",
    public_base_url="https://shop.example",
    toolsets=[Shop(VERSION, max_limit=25)],
    profile_resolver=StaticProfileResolver(
        {PROFILE: PLATFORM, OTHER_PROFILE: PLATFORM, INCOMPATIBLE: INCOMPATIBLE_PROFILE}, VERSION
    ),
)
pytestmark = [pytest.mark.urls("tests.catalog_urls"), pytest.mark.django_db(transaction=True)]
from .test_server import rpc  # noqa: E402 - shares the wire helper


def call(catalog, profile=PROFILE):
    return rpc(
        "tools/call",
        {"name": "search_catalog", "arguments": {"meta": {"ucp-agent": {"profile": profile}}, "catalog": catalog}},
    )


def published_tool():
    status, body = rpc("tools/list")
    assert status == 200
    (tool,) = body["result"]["tools"]
    return tool


def client_validator(schema):
    """What the MCP SDK client does: compile against an empty registry (mcp/client/session.py)."""
    cls = validator_for(schema)
    cls.check_schema(schema)
    return cls(schema, registry=Registry())


# --- published tool ------------------------------------------------------------------------------------


def test_exactly_one_tool_with_official_name_and_description():
    tool = published_tool()
    assert tool["name"] == "search_catalog"
    assert tool["description"] == "Search for products using query text, filters, and pagination."
    assert tool["inputSchema"]["type"] == tool["outputSchema"]["type"] == "object"


@pytest.mark.parametrize("key", ["inputSchema", "outputSchema"])
def test_published_schemas_are_self_contained(key):
    schema = published_tool()[key]
    resource = DRAFT202012.create_resource(schema)
    registry = Registry().with_resource("urn:published", resource).crawl()

    def walk(node, base):
        if isinstance(node, dict):
            base = urljoin(base, node["$id"]) if isinstance(node.get("$id"), str) else base
            if isinstance(node.get("$ref"), str):
                registry.resolver(base).lookup(node["$ref"])  # raises Unresolvable if it leaves the document
            for value in node.values():
                walk(value, base)
        elif isinstance(node, list):
            for value in node:
                walk(value, base)

    walk(schema, "urn:published")
    assert "ucp_response" not in json.dumps(schema)
    assert all(urldefrag(k).fragment == "" for k in schema["$defs"])


def test_official_request_examples_pass_the_published_input_schema():
    validator = client_validator(published_tool()["inputSchema"])
    for name in ("mcp_L67_request.json", "mcp_L124_request.json"):
        assert list(validator.iter_errors(json.loads((FIXTURES / name).read_text())["params"]["arguments"])) == []


# --- exact wire behaviour ----------------------------------------------------------------------------------


def test_official_example_round_trips_exactly():
    status, body = rpc("tools/call", REQUEST["params"])
    assert status == 200
    expected = RESPONSE["result"]["structuredContent"]
    assert body["result"]["structuredContent"] == expected
    assert json.loads(body["result"]["content"][0]["text"]) == expected
    assert "isError" not in body["result"] or body["result"]["isError"] is False
    assert Shop.seen[-1]["pagination"] == {"limit": 20}
    assert Shop.seen[-1]["context"] == REQUEST["params"]["arguments"]["catalog"]["context"]


@pytest.mark.parametrize(
    "profile,query", [(PROFILE, "blue running shoes"), (PROFILE, "nothing"), (INCOMPATIBLE, "nothing")]
)
def test_every_result_passes_the_published_output_schema(profile, query):
    validator = client_validator(published_tool()["outputSchema"])
    _, body = call({"query": query}, profile)
    assert list(validator.iter_errors(body["result"]["structuredContent"])) == []


def test_empty_search_is_a_plain_success():
    status, body = call({"query": "nothing"})
    assert status == 200
    assert body["result"]["structuredContent"] == {
        "ucp": {"version": VERSION, "capabilities": {"dev.ucp.shopping.catalog.search": [{"version": VERSION}]}},
        "products": [],
    }


def test_backend_order_is_preserved():
    _, body = call({"query": "ordered"})
    assert [p["id"] for p in body["result"]["structuredContent"]["products"]] == ["c", "a", "b"]


def test_async_hook():
    with mock.patch.object(server.toolsets["search_catalog"], "_search", AsyncShop._search.__get__(Shop(VERSION))):
        _, body = call({"query": "x"})
    assert body["result"]["structuredContent"]["products"][0]["id"] == "async"


# --- request validation ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "catalog",
    [
        {},
        {"query": "   "},
        {"filters": {}},
        {"query": 5},
        {"query": "x", "pagination": {"limit": 0}},
        {"query": "x", "filters": {"price": {"max": "cheap"}}},
        "not an object",
    ],
)
def test_invalid_requests_are_invalid_params(catalog):
    status, body = call(catalog)
    assert status == 400 and body["error"]["code"] == -32602
    assert "Traceback" not in json.dumps(body)


def test_filter_only_browse_is_accepted():
    status, _ = call({"filters": {"categories": ["Footwear"]}})
    assert status == 200


@pytest.mark.parametrize("pagination,limit", [(None, 10), ({"limit": 5}, 5), ({"limit": 500}, 25)])
def test_effective_page_size_is_handed_to_the_hook(pagination, limit):
    catalog = {"query": "nothing", **({"pagination": pagination} if pagination else {})}
    call(catalog)
    assert Shop.seen[-1]["pagination"]["limit"] == limit


def test_merchant_rule_rejection():
    status, body = call({"query": "merchant rule"})
    assert status == 400
    assert body["error"] == {"code": -32602, "message": "Queries must be at least 3 characters"}


# --- response validation: merchant mistakes never reach the wire ---------------------------------------------


@pytest.mark.parametrize("query", ["no price", "decimal", "not a page"])
def test_invalid_merchant_output_is_a_generic_internal_error(query, caplog):
    status, body = call({"query": query})
    assert status == 500
    assert body["error"] == {"code": -32603, "message": "Internal server error"}
    assert any(r.levelname == "ERROR" and r.name.startswith("django_mcp_ucp") for r in caplog.records)
    assert "Blue Runner" not in caplog.text  # logs name the location, never merchant data


def test_response_validation_can_be_disabled_but_json_is_still_enforced():
    toolset = server.toolsets["search_catalog"]
    with mock.patch.object(toolset, "validate_responses", False):
        assert call({"query": "no price"})[0] == 200  # schema violation passes through when disabled
        assert call({"query": "decimal"})[0] == 500  # non-JSON values never do


def test_invalid_configuration():
    with pytest.raises(ImproperlyConfigured):
        CatalogSearchToolset(VERSION, default_limit=60, max_limit=50)


# --- cursors -------------------------------------------------------------------------------------------------


def test_cursor_round_trip_over_the_wire():
    _, first = call({"query": "paged"})
    cursor = first["result"]["structuredContent"]["pagination"]["cursor"]
    _, second = call({"query": "paged", "pagination": {"cursor": cursor, "limit": 3}})  # limit may change
    nxt = second["result"]["structuredContent"]["pagination"]["cursor"]
    assert CursorCodec().decode({"query": "paged", "pagination": {"cursor": nxt}}, context()) == 2


def context(profile=PROFILE, principal=None, version=VERSION):
    return UCPRequestContext(version=version, capabilities={}, profile_url=profile, principal=principal, request=None)


@pytest.mark.parametrize(
    "request_,ctx",
    [
        ({"query": "other"}, context()),  # different search
        ({"query": "paged", "filters": {"categories": ["x"]}}, context()),
        ({"query": "paged"}, context(profile=OTHER_PROFILE)),
        ({"query": "paged"}, context(principal="someone")),
    ],
)
def test_cursor_is_bound_to_its_context(request_, ctx):
    codec = CursorCodec()
    cursor = codec.encode({"after": [1, "a"]}, {"query": "paged"}, context())
    with pytest.raises(InvalidSearchRequest):
        codec.decode({**request_, "pagination": {"cursor": cursor}}, ctx)


def test_cursor_tampering_expiry_and_namespace():
    codec = CursorCodec(max_age=60)
    cursor = codec.encode(7, {"query": "q"}, context())
    assert codec.decode({"query": "q", "pagination": {"cursor": cursor}}, context()) == 7
    for bad in [cursor[:-2] + "xx", "garbage", cursor + "a"]:
        with pytest.raises(InvalidSearchRequest):
            codec.decode({"query": "q", "pagination": {"cursor": bad}}, context())
    with pytest.raises(InvalidSearchRequest):
        CursorCodec(namespace="other").decode({"query": "q", "pagination": {"cursor": cursor}}, context())
    with (
        mock.patch("django.core.signing.time.time", return_value=time.time() + 120),
        pytest.raises(InvalidSearchRequest),
    ):
        codec.decode({"query": "q", "pagination": {"cursor": cursor}}, context())


def test_cursor_survives_per_request_signals_and_attribution():
    codec = CursorCodec()
    cursor = codec.encode(3, {"query": "q", "signals": {"dev.ucp.buyer_ip": "203.0.113.1"}}, context())
    later = {
        "query": "q",
        "signals": {"dev.ucp.buyer_ip": "203.0.113.2"},
        "attribution": {"gclid": "x"},
        "pagination": {"cursor": cursor},
    }
    assert codec.decode(later, context()) == 3


def test_cursor_is_bound_to_context_member():
    codec = CursorCodec()
    cursor = codec.encode(3, {"query": "q", "context": {"address_country": "US"}}, context())
    with pytest.raises(InvalidSearchRequest):
        codec.decode({"query": "q", "context": {"address_country": "NL"}, "pagination": {"cursor": cursor}}, context())


def test_wire_rejects_forged_cursor():
    status, body = call({"query": "paged", "pagination": {"cursor": "forged"}})
    assert status == 400 and body["error"]["code"] == -32602


# --- the real MCP SDK client, end to end over ASGI ---------------------------------------------------------


def test_real_sdk_client_end_to_end():
    import asyncio

    import httpx2
    from django.core.asgi import get_asgi_application
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.exceptions import MCPError

    async def main():
        http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=get_asgi_application()), base_url="https://testserver"
        )
        async with http, streamable_http_client("https://testserver/ucp/mcp", http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()  # pydantic accepts the bundled schemas
                meta = {"ucp-agent": {"profile": PROFILE}}
                ok = await session.call_tool(
                    "search_catalog", {"meta": meta, "catalog": {"query": "blue running shoes"}}
                )
                incompatible = await session.call_tool(
                    "search_catalog", {"meta": {"ucp-agent": {"profile": INCOMPATIBLE}}, "catalog": {"query": "x"}}
                )
                errors = []
                for arguments in ({"meta": meta, "catalog": {}}, {"meta": {}, "catalog": {"query": "x"}}):
                    try:
                        await session.call_tool("search_catalog", arguments)
                    except MCPError as exc:
                        errors.append(exc.error)
                return tools, ok, incompatible, errors

    tools, ok, incompatible, errors = asyncio.run(main())
    assert [t.name for t in tools.tools] == ["search_catalog"]
    # call_tool ran the client's own outputSchema validation on both results without raising
    assert ok.structured_content["products"][0]["id"] == "prod_abc123"
    assert incompatible.structured_content["messages"][0]["code"] == "capabilities_incompatible"
    # HTTP 400 responses still reach the caller as the JSON-RPC error, data included
    assert errors[0].code == -32602
    assert (errors[1].code, errors[1].data["code"]) == (-32001, "invalid_profile_url")
