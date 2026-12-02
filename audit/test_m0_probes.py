"""Milestone 0 probes: observed behaviour of django-mcp-server @1b50744 on mcp 2.3.0.

Each test asserts what the base framework does TODAY, so ADR 0001 can cite it. A test that asserts a
limitation (marked LIMITATION) is expected to flip when the matching generic base change lands.

Run from the base repo's example project (it provides Django settings):
    cd vendor/django-mcp-server/examples/mcpexample
    ../../.venv/bin/python -m pytest -q ../../../../audit/test_m0_probes.py -p no:cacheprovider
"""
import json
import threading
from typing import Any

import pytest
from django.test import RequestFactory
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, TextContent

from mcp_server.djangomcp import DjangoMCP, MCPToolset, ToolsetMeta
from mcp_server.views import MCPServerStreamableHttpView

MODERN_META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
               "io.modelcontextprotocol/clientCapabilities": {},
               "io.modelcontextprotocol/clientInfo": {"name": "probe", "version": "0"}}


def rpc(server, method, params=None, **extra_headers):
    params = dict(params or {}, _meta=MODERN_META)
    headers = {"HTTP_ACCEPT": "application/json, text/event-stream", "HTTP_MCP_PROTOCOL_VERSION": "2026-07-28",
               "HTTP_MCP_METHOD": method, **extra_headers}
    if method == "tools/call":
        headers["HTTP_MCP_NAME"] = params["name"]
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    response = MCPServerStreamableHttpView.as_view(mcp_server=server)(
        RequestFactory().post("/mcp", body, content_type="application/json", **headers))
    return response.status_code, json.loads(response.content)


def tools(server):
    return {t["name"]: t for t in rpc(server, "tools/list")[1]["result"]["tools"]}


def call(server, name, arguments, **headers):
    return rpc(server, "tools/call", {"name": name, "arguments": arguments}, **headers)


# --- registration --------------------------------------------------------------------------------

def test_public_methods_published_private_hooks_excluded_inherited_methods_included():
    server = DjangoMCP("p1", stateless=True)

    class P1Base(MCPToolset):
        def search_catalog(self, catalog: dict) -> dict[str, Any]:
            return self._search(catalog)

        def _search(self, catalog):
            raise NotImplementedError

    class P1Shop(P1Base):
        def _search(self, catalog):
            return {"impl": "shop"}

    server.register_mcptoolset(P1Shop())
    names = set(tools(server))
    assert names == {"get_server_instructions", "search_catalog"}  # tool name == method name; _search hidden
    assert call(server, "search_catalog", {"catalog": {}})[1]["result"]["structuredContent"] == {"impl": "shop"}


def test_LIMITATION_abstract_base_toolset_is_auto_registered_and_duplicate_name_breaks_the_tool():
    """ToolsetMeta registers EVERY subclass by __name__; init() instantiates each. An abstract base is
    registered too. ToolManager.add_tool returns the EXISTING tool for a duplicate name and
    MCPToolset._add_tools_to then overwrites its fn and context_kwarg, so the published tool crashes."""
    server = DjangoMCP("p2", stateless=True)

    class P2Base(MCPToolset):
        mcp_server = server

        def search_catalog(self, catalog: dict) -> dict[str, Any]:
            return self._search(catalog)

        def _search(self, catalog):
            return {"impl": "base"}

    class P2Shop(P2Base):
        def _search(self, catalog):
            return {"impl": "shop"}

    assert ToolsetMeta.registry["P2Base"] is P2Base  # abstract base is in the global registry
    for cls in (P2Base, P2Shop):  # what init() does, in registry (definition) order
        server.register_mcptoolset(cls())
    result = call(server, "search_catalog", {"catalog": {}})[1]["result"]
    assert result["isError"] and result["content"][0]["text"] == "Error executing tool search_catalog"
    # Root cause, observed in logs: TypeError ... got an unexpected keyword argument '_context'.


def test_LIMITATION_toolset_registry_is_keyed_by_bare_class_name():
    def make():
        class SameName(MCPToolset):
            mcp_server = DjangoMCP("p3", stateless=True)
        return SameName
    first, second = make(), make()
    assert ToolsetMeta.registry["SameName"] is second and first is not second  # first silently dropped


def test_LIMITATION_every_server_gets_get_server_instructions_tool():
    assert "get_server_instructions" in tools(DjangoMCP("p4", stateless=True))  # global setting, not per server


def test_servers_have_independent_tool_registries():
    a, b = DjangoMCP("pa", stateless=True), DjangoMCP("pb", stateless=True)

    class PAOnly(MCPToolset):
        mcp_server = a

        def internal_admin(self) -> str:
            return "x"

    a.register_mcptoolset(PAOnly())
    assert "internal_admin" in tools(a) and "internal_admin" not in tools(b)


# --- schemas -------------------------------------------------------------------------------------

def test_input_schema_is_derived_from_signature_and_unknown_args_are_dropped():
    server = DjangoMCP("p5", stateless=True)
    seen = {}

    class P5(MCPToolset):
        def search_catalog(self, meta: dict, catalog: dict) -> dict[str, Any]:
            seen.update(meta=meta, catalog=catalog)
            return {}

    server.register_mcptoolset(P5())
    schema = tools(server)["search_catalog"]["inputSchema"]
    assert schema["required"] == ["meta", "catalog"]
    assert schema["properties"]["meta"] == {"additionalProperties": True, "title": "Meta", "type": "object"}
    status, body = call(server, "search_catalog", {"meta": {}, "catalog": {"query": "x"}, "bogus": 1})
    assert status == 200 and "bogus" not in seen  # extra top-level argument silently ignored
    # Claude-Desktop workaround in the SDK: an object passed as a JSON string is parsed, not rejected.
    call(server, "search_catalog", {"meta": "{}", "catalog": '{"query": "s"}'})
    assert seen["catalog"] == {"query": "s"}


def test_output_schema_is_derived_from_return_annotation_only():
    server = DjangoMCP("p6", stateless=True)

    class P6(MCPToolset):
        def as_dict(self) -> dict[str, Any]:
            return {"a": 1}

        def bare_dict(self) -> dict:  # bare `dict` has no type hints: SDK treats it as unstructured
            return {"a": 1}

        def unannotated(self):
            return {"a": 1}

    server.register_mcptoolset(P6())
    listed = tools(server)
    assert listed["as_dict"]["outputSchema"] == {"additionalProperties": True, "title": "as_dictDictOutput",
                                                 "type": "object"}
    assert "outputSchema" not in listed["bare_dict"] and "outputSchema" not in listed["unannotated"]
    result = call(server, "as_dict", {})[1]["result"]
    assert result["structuredContent"] == {"a": 1}  # native structuredContent
    assert json.loads(result["content"][0]["text"]) == {"a": 1}  # plus serialized JSON in content[]


def test_explicit_schemas_can_be_set_only_through_sdk_internals_today():
    """No public API takes input_schema/output_schema. Patching Tool objects returned by
    register_mcptoolset works on mcp 2.3.0 but relies on SDK internals (Tool.parameters,
    FuncMetadata.output_schema, cached Tool.output_schema)."""
    server = DjangoMCP("p7", stateless=True)
    official_in = {"type": "object", "required": ["meta", "catalog"], "additionalProperties": False,
                   "properties": {"meta": {"type": "object"}, "catalog": {"type": "object"}}}
    official_out = {"type": "object", "required": ["ucp", "products"]}

    class P7(MCPToolset):
        def search_catalog(self, meta: dict, catalog: dict) -> CallToolResult:
            payload = {"ucp": {"version": "2026-08-25"}, "products": []}
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))],
                                  structured_content=payload)

    (tool,) = [t for t in server.register_mcptoolset(P7()) if t.name == "search_catalog"]
    tool.parameters = official_in
    tool.fn_metadata.output_schema = official_out  # published, NOT validated by the SDK (no output_model)
    listed = tools(server)["search_catalog"]
    assert listed["inputSchema"] == official_in and listed["outputSchema"] == official_out
    result = call(server, "search_catalog", {"meta": {}, "catalog": {}})[1]["result"]
    assert result["structuredContent"]["products"] == []
    # The published inputSchema is NOT what validates: the pydantic arg model from the signature does.
    status, body = call(server, "search_catalog", {"meta": {}, "catalog": {}, "extra": 1})
    assert "error" not in body and not body["result"].get("isError")  # additionalProperties:false ignored


# --- errors --------------------------------------------------------------------------------------

def test_mcperror_from_sync_toolset_reaches_wire_as_jsonrpc_error_with_custom_code_and_data():
    server = DjangoMCP("p8", stateless=True)

    class P8(MCPToolset):
        def search_catalog(self, catalog: dict) -> dict[str, Any]:
            raise MCPError(code=-32001, message="UCP discovery failed",
                           data={"code": "profile_unreachable", "content": "timeout"})

    server.register_mcptoolset(P8())
    status, body = call(server, "search_catalog", {"catalog": {}})
    assert body["error"] == {"code": -32001, "message": "UCP discovery failed",
                             "data": {"code": "profile_unreachable", "content": "timeout"}}
    assert status == 200  # LIMITATION: no way to choose the HTTP status (e.g. 429/503) from a tool


def test_unexpected_exception_is_hidden_and_tool_error_is_shown():
    server = DjangoMCP("p9", stateless=True)

    class P9(MCPToolset):
        def crash(self) -> dict[str, Any]:
            raise RuntimeError("SELECT secret FROM internal_index")

    server.register_mcptoolset(P9())
    result = call(server, "crash", {})[1]["result"]
    assert result["isError"] and "secret" not in json.dumps(result)


def test_invalid_arguments_are_a_tool_result_not_jsonrpc_32602():
    server = DjangoMCP("p10", stateless=True)

    class P10(MCPToolset):
        def search_catalog(self, catalog: dict) -> dict[str, Any]:
            return {}

    server.register_mcptoolset(P10())
    body = call(server, "search_catalog", {"catalog": 5})[1]
    assert "error" not in body and body["result"]["isError"]  # SDK maps pydantic failure to isError


# --- request context, isolation, concurrency ----------------------------------------------------

def test_toolset_instance_per_call_sees_its_own_django_request_under_threads():
    server = DjangoMCP("p11", stateless=True)

    class P11(MCPToolset):
        def whoami(self) -> dict[str, Any]:
            return {"probe": self.request.headers.get("X-Probe"), "toolset": id(self)}

    server.register_mcptoolset(P11())
    results, errors = {}, []

    def worker(i):
        try:
            results[i] = call(server, "whoami", {}, HTTP_X_PROBE=str(i))[1]["result"]["structuredContent"]
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(32)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert all(results[i]["probe"] == str(i) for i in range(32))


@pytest.mark.django_db
def test_asgi_stack_serves_stateless_endpoint():
    import asyncio
    from django.test import AsyncClient

    async def go():
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": MODERN_META}})
        return await AsyncClient().post("/altmcp", body, content_type="application/json",
                                        headers={"Accept": "application/json, text/event-stream",
                                                 "MCP-Protocol-Version": "2026-07-28",
                                                 "MCP-Method": "tools/list"})

    async def main():
        return await asyncio.wait_for(asyncio.gather(*[go() for _ in range(8)]), 30)

    responses = asyncio.run(main())
    assert all(r.status_code == 200 and "tools" in json.loads(r.content)["result"] for r in responses)


# --- authentication ------------------------------------------------------------------------------

@pytest.mark.django_db
def test_auth_failure_is_drf_http_401_not_jsonrpc_and_user_is_visible_to_tools():
    from django.contrib.auth.models import User
    from rest_framework.authentication import TokenAuthentication
    from rest_framework.authtoken.models import Token
    from rest_framework.permissions import IsAuthenticated

    server = DjangoMCP("p12", stateless=True)

    class P12(MCPToolset):
        def whoami(self) -> dict[str, Any]:
            return {"user": self.request.user.username}

    server.register_mcptoolset(P12())
    view = MCPServerStreamableHttpView.as_view(mcp_server=server, authentication_classes=[TokenAuthentication],
                                               permission_classes=[IsAuthenticated])
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "whoami", "arguments": {}, "_meta": MODERN_META}})
    headers = {"HTTP_ACCEPT": "application/json, text/event-stream", "HTTP_MCP_PROTOCOL_VERSION": "2026-07-28",
               "HTTP_MCP_METHOD": "tools/call", "HTTP_MCP_NAME": "whoami"}

    denied = view(RequestFactory().post("/mcp", body, content_type="application/json", **headers))
    denied.render()
    assert denied.status_code == 401
    assert json.loads(denied.content) == {"detail": "Authentication credentials were not provided."}  # not JSON-RPC

    token = Token.objects.create(user=User.objects.create(username="agent"))
    ok = view(RequestFactory().post("/mcp", body, content_type="application/json",
                                    HTTP_AUTHORIZATION=f"Token {token.key}", **headers))
    assert json.loads(ok.content)["result"]["structuredContent"] == {"user": "agent"}


# --- composition path chosen in ADR 0001 ---------------------------------------------------------

def test_composition_add_tool_with_any_params_and_remove_instructions_tool():
    server = DjangoMCP("p13", stateless=True)
    server.remove_tool("get_server_instructions")  # public SDK API, no base change
    seen = []

    def search_catalog(meta: Any = None, catalog: Any = None) -> CallToolResult:
        seen.append(catalog)
        payload = {"ucp": {"version": "2026-08-25"}, "products": []}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))],
                              structured_content=payload)

    server.add_tool(search_catalog)
    assert set(tools(server)) == {"search_catalog"}
    body = call(server, "search_catalog", {"meta": {}, "catalog": 5})[1]
    assert seen == [5] and body["result"]["structuredContent"]["products"] == []  # SDK did not reject
