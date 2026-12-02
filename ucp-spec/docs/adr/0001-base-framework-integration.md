# ADR 0001 — Base framework integration

Status: Accepted — Option A (2026-12-02)

Revision 2 adds a direct-SDK option (no django-mcp-server dependency) backed by a spike, and recommends it.
It conflicts with the `CLAUDE.md` rule "Reuse django-mcp-server" and with `01-architecture.md` and
`02-protocol.md`, which assume `DjangoMCP`. They were updated when Option A was accepted.

## Context

`django-mcp-ucp` must expose UCP Catalog Search over MCP on top of `django-mcp-server` without reimplementing
MCP transport (CLAUDE.md). This ADR records what the base framework and the official UCP specification
actually do at pinned revisions, and the smallest base changes the integration needs.

### Pinned revisions inspected

| Component | Revision | Notes |
|---|---|---|
| frutik/django-mcp-server | `1b50744c704abe43ae1df44e729c6d19977bce13` (main) | HEAD commit "wip" only touches `example.sh`. Package name `django-mcp-server` 0.6.0. Not on PyPI. |
| Universal-Commerce-Protocol/ucp | tag `v2026-08-25` = `87dd4b1fcff9105d68173120897237fa784c74ef` | Apache-2.0. Normative source. |
| Universal-Commerce-Protocol/python-sdk | tag `v2026-08-25` = `b6f9b91c018f748a92166266004c8b625142cdfb` | Pydantic models, including `models/schemas/shopping/catalog_search.py`. |
| Universal-Commerce-Protocol/conformance | `c03f9f39a3479b1c745e8a7295542bc07e124aca` (main) | No catalog tests: covers checkout, order and validation only. |

Resolved environment: Python 3.14.7, Django 6.1.4, DRF 3.18.3, mcp 2.3.0, mcp-types 2.3.0, pydantic 2.14.4,
starlette 1.10.0, jsonschema 4.26.0. jsonschema comes in transitively through `mcp`. Django 6.1 is outside
the base's declared classifiers (Django 4 and 5), but the base tests pass on it.

### Normative UCP requirements relevant to integration (v2026-08-25)

These come from `docs/specification/shopping/catalog/{mcp,search}.md`, `docs/specification/overview/index.md`
and `source/services/shopping/mcp.openrpc.json`.

- **Tool name** `search_catalog`, capability `dev.ucp.shopping.catalog.search`. Lookup uses `lookup_catalog`
  and `get_product`. When Lookup is advertised, both tools MUST exist.
- **Tool arguments** are `{"meta": <meta>, "catalog": <search_request>}`, both `required` (OpenRPC
  `methods[search_catalog].params`). `meta` requires `ucp-agent.profile` (uri) and allows
  `additionalProperties`. `catalog` is `catalog_search.json#/$defs/search_request`. The input schema is
  therefore composed from OpenRPC plus the capability schema, not from `catalog_search.json` alone.
- **Result**: the UCP payload MUST be in `structuredContent`. Tools SHOULD declare `outputSchema` and SHOULD
  also return serialized JSON in `content[]`. The result schema is `search_response`, which requires `ucp`
  and `products`.
- Every response MUST include `ucp.version` and `ucp.capabilities`. Capabilities are only those negotiated
  and relevant to the operation.
- **Errors**, two layers:
  - Discovery and version failures are JSON-RPC errors. `invalid_profile_url`, `profile_unreachable`,
    `profile_malformed` and `version_unsupported` all use `-32001`, with `error.data = {code, content,
    continue_url?}`.
  - `capabilities_incompatible` is a successful result: `ucp.status: "error"` plus `messages`.
  - Protocol errors: 401, 403, 409, 429 and 503 map to `-32000`; 500 maps to `-32603`. For Streamable
    HTTP the server MUST return the matching HTTP status, and the HTTP status is the primary signal.
- **Inputs** MUST be validated against UCP schemas (MCP conformance item 5). A search MUST contain at least
  one recognized input (`query`, `filters` or an extension input). When `limit` is omitted, a default page
  size MUST apply. Pagination is cursor-based and opaque. Requests over a batch limit get `-32602`
  (applies to Lookup).
- **Negotiation**: the business MUST fetch and validate the platform profile unless it is cached. The
  intersection uses exact version equality, and the highest shared version wins. Request-time protocol
  version validation is MUST.
- **Profile fetching**, MUST-level rules:
  - HTTPS only.
  - No redirects.
  - Reject special-use IP addresses (RFC 6890).
- **Profile fetching**, SHOULD-level rules:
  - Timeouts.
  - Cache TTL of at least 60 s.
  - Response body limit of at least 128 KiB.
- **Authentication**: SHOULD. Whatever the mechanism, the authenticated principal MUST be consistent with
  the claimed `ucp-agent` profile (Identity Binding). HTTP Message Signatures with `Content-Digest` over
  the raw body bytes are optional for catalog calls. Only webhooks MUST be signed.
- **Schema mechanics**:
  - Official schemas use relative cross-file `$ref`s.
  - They carry `ucp_request` and `ucp_response` annotations (133 `ucp_request` uses), which need
    per-direction resolution.
  - Their `$id`s are unversioned (`https://ucp.dev/schemas/...`), but profiles advertise versioned URLs
    (`https://ucp.dev/2026-08-25/schemas/...`).

### Base framework: source locations inspected

| Concern | Location | Observed |
|---|---|---|
| Server class | `mcp_server/djangomcp.py:307` `DjangoMCP(MCPServer)` | Subclasses SDK `MCPServer`. Constructor takes only `name`, `instructions`, `stateless` and `skills`. |
| Extra tool on every server | `djangomcp.py:334-343` | Adds `get_server_instructions` to every instance unless the global setting `DJANGO_MCP_GET_SERVER_INSTRUCTIONS_TOOL` is false. |
| Global server | `djangomcp.py:574` | `global_mcp_server` is created at import time from `DJANGO_MCP_GLOBAL_SERVER_CONFIG`. |
| Toolset registry | `djangomcp.py:577-592` `ToolsetMeta` | Registers every `MCPToolset` subclass in a global dict keyed by bare `__name__`, abstract bases included. |
| Auto-registration | `djangomcp.py:651-661` `init()`, called from `apps.py` `ready()` | Instantiates every registered class and registers it on `cls.mcp_server`, or on the global server when unset. |
| Tool discovery | `djangomcp.py:623-648` `_add_tools_to` | Iterates `inspect.getmembers(self, ismethod)`, skips names starting with `_`, so inherited public methods are published. Tool name is the method name. |
| Per-call instance | `djangomcp.py:227-255` `_ToolsetMethodCaller` | Creates a new toolset instance per call with `request=django_request_ctx.get()`. Runs the method via `sync_to_async`. |
| Request bridge | `djangomcp.py:164-224` `_call_starlette_handler` | Sets a ContextVar and rebuilds the body as `json.dumps(request.data)`, so the raw bytes are not preserved. Builds a new `StreamableHTTPSessionManager` per request. |
| Sessions | `djangomcp.py:378-406` | Stateful mode stores a Django session per `initialize`. Stateless mode accepts MCP 2025-xx and 2026-07-28. |
| View and auth | `mcp_server/views.py`, `mcp_server/urls.py` | DRF `APIView`. Auth classes come from settings for the global view only; a secondary server's view must be configured explicitly. |
| SDK tool model | `mcp/server/mcpserver/tools/base.py` | `Tool.parameters` is the published inputSchema. Validation uses the pydantic `fn_metadata.arg_model` built from the signature. `output_schema` is a `cached_property` over `fn_metadata.output_schema`. |
| SDK duplicates | `mcp/server/mcpserver/tools/tool_manager.py:39-65` | `add_tool` with an existing name logs a warning and returns the existing `Tool`. |
| SDK result conversion | `mcp/server/mcpserver/utilities/func_metadata.py:186-226` | Structured output depends on the return annotation. A returned `CallToolResult` passes through unchanged. A hand-set `output_schema` without an `output_model` is published but not validated. |
| SDK errors | `mcp/server/mcpserver/server.py:437-456`, `tools/base.py:145-210` | `MCPError` becomes a JSON-RPC error. `ToolError` becomes an `isError` result with its text. Any other exception becomes an `isError` result with a generic message. |
| SDK header validation | `mcp/server/_streamable_http_modern.py:333-372` | On 2026-07-28, `Mcp-Param-*` headers are validated against `Tool.parameters`. |

### Executable evidence

The probes are in `audit/test_m0_probes.py`, at the workspace root next to `ucp-spec/`. Each probe asserts
the behaviour observed today. Probes marked `LIMITATION` should flip if the matching base fix lands.

| # | Probe | Result |
|---|---|---|
| E1 | Public methods are published; `_hooks` are hidden; inherited public methods are published; tool name equals the method name | confirmed |
| E2 | An abstract base `MCPToolset` lands in `ToolsetMeta.registry` and is registered by `init()`. Registering a subclass with the same tool name mutates the existing `Tool` (`fn`, `context_kwarg`), and every call then fails with `TypeError: unexpected keyword argument '_context'` (`isError`, generic text) | **defect** |
| E3 | The registry is keyed by bare class name: a second class with the same name replaces the first | **defect** |
| E4 | `get_server_instructions` is published on every `DjangoMCP` | limitation (removable through public `MCPServer.remove_tool`) |
| E5 | Two `DjangoMCP` instances have independent tool registries | confirmed |
| E6 | The input schema comes from the signature (`dict` → `{"type":"object","additionalProperties":true}`). Unknown top-level arguments are silently dropped. Arguments sent as JSON strings are parsed by the SDK before the tool sees them | confirmed |
| E7 | `-> dict[str, Any]` yields `outputSchema`, native `structuredContent` and a JSON copy in `content[]`. A bare `-> dict` or no annotation yields text only | confirmed |
| E8 | Official input and output schemas can be published by setting `Tool.parameters` and `Tool.fn_metadata.output_schema` on the `Tool` returned at registration. The published `inputSchema` does not drive argument validation | works, but through SDK model fields, not a base API |
| E9 | `MCPError(code=-32001, data={...})` raised in a sync tool reaches the wire unchanged as a JSON-RPC `error` | confirmed. The HTTP status is always **200**. |
| E10 | An unexpected exception is hidden from the client (no SQL or secret text) | confirmed |
| E11 | Arguments with the wrong type (`catalog: 5`) produce an `isError` result, not JSON-RPC `-32602` | confirmed |
| E12 | 32 concurrent WSGI-style threads: each call gets a fresh toolset instance and sees its own Django request | confirmed (correctness only, not parallelism) |
| E13 | ASGI stack (`AsyncClient`, 8 concurrent calls) serves a stateless endpoint | confirmed |
| E15 | Composition path: `remove_tool("get_server_instructions")` then `add_tool(search_catalog)` with `meta: Any`/`catalog: Any` returning `CallToolResult`. Only `search_catalog` is listed, `catalog: 5` reaches the tool unrejected, and `structuredContent` is returned | confirmed |
| E14 | An unauthenticated call to a `TokenAuthentication`/`IsAuthenticated` view returns HTTP 401 with the DRF body `{"detail": ...}`, not a JSON-RPC `-32000` error. When authenticated, `self.request.user` is visible in the tool | confirmed |

Baseline with no base changes: example-app pytest **40 passed** (+8 subtests), parity suite **132/132**,
SDK smoke test on both endpoints **ok**. Probes: **15 passed**.

### Executable evidence: direct-SDK spike

`audit/direct_sdk/` is a standalone Django project that loads neither `mcp_server` nor `rest_framework`:
- `view.py`: one async Django view of about 60 lines, plus a `ContextVar` for the current request.
- `urls.py`: the SDK's public low-level `mcp.server.Server`, with our own `on_list_tools`/`on_call_tool`
  handlers. It serves a `search_catalog` stand-in.
- `test_direct_sdk.py`: wire tests through Django's WSGI `Client` and ASGI `AsyncClient`.

The view builds an ASGI scope from the Django request and runs a stateless, JSON-response
`StreamableHTTPSessionManager` per request, the same pattern the base uses. Django runs the async view
through `async_to_sync` under WSGI and natively under ASGI.

| # | Spike test | Result |
|---|---|---|
| D1 | Neither `mcp_server` nor `rest_framework` is imported | confirmed |
| D2 | `tools/list` publishes exactly our `Tool(input_schema=..., output_schema=...)` through public SDK types, with no patching of SDK model fields and no extra tools | confirmed |
| D3 | `tools/call` returns native `structuredContent` and a JSON copy in `content[]` | confirmed |
| D4 | MCP 2026-07-28 (no `initialize`) and 2025-11-25 (`initialize`, then call) both work statelessly, and no `Mcp-Session-Id` is issued | confirmed |
| D5 | The tool sees the raw request bytes: the SHA-256 of `request.body` equals that of the bytes sent, including whitespace a re-serializer would lose. `Content-Digest` and signatures stay verifiable | confirmed |
| D6 | `MCPError(-32001, data=...)` reaches the wire unchanged. An unexpected exception becomes JSON-RPC `-32603 "Internal server error"` (UCP's mapping for 500) with no internal text | confirmed. HTTP status 200 from the SDK, but the view owns the response and can rewrite it. |
| D7 | The view chooses the auth failure: HTTP 401 with JSON-RPC `{"code": -32000, "message": "Unauthorized"}`, matching UCP's MCP example | confirmed |
| D8 | 32 concurrent WSGI threads and 32 concurrent ASGI requests each see their own request (`X-Probe` echo). A sync merchant hook run via `sync_to_async(thread_sensitive=True)` can use the Django DB connection | confirmed (correctness only, not throughput) |

Spike: **8 passed**.

SDK surface used: `mcp.server.Server`, `StreamableHTTPSessionManager`, `mcp.shared.exceptions.MCPError`
and the `mcp_types` models (`Tool`, `ListToolsResult`, `CallToolResult`, `TextContent`). No private
attributes are used. The base framework, by contrast, reads `MCPServer._lowlevel_server`, and Option B also
sets `Tool.fn_metadata`.

## Decision

### Recommended: Option A — depend on the `mcp` SDK directly; django-mcp-server optional

1. **Dependencies.** `django`, `mcp>=2.3,<3` (which already brings `jsonschema`) and `asgiref` (a Django
   dependency). No DRF and no django-mcp-server.
2. **Server.** Each `UCPServer` owns one low-level `mcp.server.Server`.
   - It publishes only the tools of registered capabilities, with the composed official input and output
     schemas (D2).
   - `on_call_tool` dispatches by exact tool name, validates `meta`/`catalog` with `jsonschema` before any
     coercion (the SDK does none on this path), runs the merchant hook through
     `sync_to_async(thread_sensitive=True)`, validates the serialized response and returns a
     `CallToolResult` (D3, D8).
   - Merchant classes (`CatalogSearchToolset` with `_search`) are plain classes, so nothing is
     auto-registered or published by name reflection.
3. **Transport adapter.** One async Django view, ported from the base's `_call_starlette_handler`:
   - It keeps `request.body` as raw bytes (D5).
   - It is stateless with JSON responses, and serves MCP 2025-11-25 and 2026-07-28 (D4).
   - It owns the HTTP status and the error body: auth failures return 401 with `-32000` (D7), and it can
     later map rate-limit or unavailable errors to 429/503 without a base change.
4. **Authentication** is a pluggable callable on the view: takes the request, returns a principal or None.
   When DRF is installed, an optional helper can adapt DRF authentication classes. Identity Binding against
   `meta.ucp-agent` stays in the extension.
5. **Errors.** Same mapping as Option B decision 4 (D6).
6. **Interoperability with django-mcp-server.** Not part of v0.1. A later optional extra could attach UCP
   tools to an existing `DjangoMCP`, but the spec requires the commerce endpoint to be isolated anyway.
7. **Base framework changes: none**, because there is no base dependency. B1 is still worth filing upstream
   as a bug report.

Why A over B:
- It removes the distribution blocker (open question 1).
- It removes the DRF and fork dependencies.
- It keeps the raw body for signatures.
- It gives the view control of HTTP status and auth body, which settles open questions 2 and 3 without B3.
- It uses only public SDK APIs, whereas B patches SDK model fields.

Cost: we own and test about 60 lines of adapter code that the base already maintains. That includes the
header-encoding bug the fork fixed (2026-07-28 requests returning 500).

### Fallback: Option B — compose on django-mcp-server

1. **Use composition, not `MCPToolset` inheritance, for UCP tools.**
   - Each `UCPServer` owns a dedicated **stateless** `DjangoMCP`.
   - Tools are registered by name (`search_catalog`) through the SDK's public `MCPServer.add_tool`.
   - Merchant classes such as `CatalogSearchToolset` with a `_search` hook must **not** subclass
     `MCPToolset`. That avoids E2 and E3 (auto-registration of abstract bases, global name-keyed registry,
     duplicate-name corruption) and keeps commerce tools off the global server.
   - The proposed public API in `01-architecture.md` keeps its shape; only the base class changes.
2. **Publish the official schemas and validate inputs in the extension.**
   - Tool parameters are typed loosely (`meta: Any`, `catalog: Any`), so the SDK never rejects a call
     before the extension sees it (E11, E15).
   - The extension validates `meta` and `catalog` against the pinned, locally resolved schemas with
     `jsonschema`, which adds no new dependency, and chooses the UCP error itself.
   - The tool returns a `CallToolResult` carrying `structuredContent` plus JSON text (E7, E8).
   - After `add_tool`, the extension sets `Tool.parameters` and `fn_metadata.output_schema` to the composed
     official schemas (E8). The extension also validates serialized responses, because the SDK does not
     validate a hand-set schema.
   - All of this coupling to SDK internals lives in one extension function guarded by wire tests
     (C004–C006).
3. **Remove `get_server_instructions` from the commerce server** with public `MCPServer.remove_tool`,
   guarded against the setting being off, so only intended tools are published (E4, E15).
4. **Translate errors** with `mcp.shared.exceptions.MCPError` for the `-32001`, `-32000`, `-32602` and
   `-32603` codes and their `data` (E9). Business outcomes are returned as results.
5. **Mount the commerce endpoint** with `MCPServerStreamableHttpView.as_view(mcp_server=..., authentication_classes=..., permission_classes=...)`, separate from `/mcp`. Auth policy is set per view (E5, E14).
6. **Base framework changes required for v0.1: none.** Optional generic upstream proposals that do not
   block v0.1 and are each backward compatible:
   - **B1 (bug fix)**: `MCPToolset._add_tools_to` must not mutate a `Tool` that `add_tool` returned for an
     existing name. Raise `ImproperlyConfigured` on duplicate tool names instead (E2).
   - **B2**: a per-server `DjangoMCP(..., instructions_tool=None)` override of the global setting, which
     would replace decision 3.
   - **B3 (deferred)**: a way for a tool error to set the HTTP status (429, 503, 401 as a JSON-RPC body). It
     is only needed when v0.1 emits rate-limit or unavailable errors (E9, E14).

No base source was modified during the audit.

## Alternatives

- **Option B (above).** It is the fallback if `CLAUDE.md`'s "Reuse django-mcp-server" rule is kept.
- **Mount the SDK's Starlette app (`streamable_http_app()`) through Django's ASGI router.** Rejected: it is
  ASGI-only (no WSGI) and bypasses Django middleware and auth.
- **The high-level `MCPServer` instead of the low-level `Server` for Option A.** Rejected: publishing exact
  schemas would need the same `Tool` field patching as Option B (E8), and its signature-driven argument
  parsing (E6) runs before our validation.
- **Inherit from `MCPToolset`, as the original proposal did.** Rejected for now because of E2 and E3. It
  would need B1 plus an "abstract" opt-out in `ToolsetMeta`, which changes global registration behaviour
  that other users rely on.
- **Add `input_schema=` and `output_schema=` to the base registration API.** Cleaner than decision 2's
  patching, but it is a base change that only re-exposes SDK fields. Revisit if an mcp upgrade breaks
  the patching.
- **`Annotated[CallToolResult, Model]` with python-sdk models.** A public SDK path that validates output,
  but it publishes a pydantic-derived schema rather than the official one, and generated models may lose
  constraints (`02-protocol.md`). Generated models can still be used internally; that is ADR 0004.
- **Advertise no `outputSchema`.** Allowed, since outputSchema is a SHOULD, but it weakens C005 and C006.
  Rejected.
- **Use the global server, or `mcp_server.urls`.** Rejected because it mixes internal and commerce tools.

## Consequences

For Option A:
- **Compatibility**: no fork pin. Plain PyPI dependencies only (`mcp`, Django), so package distribution is
  unblocked.
- **Security**:
  - The extension sees raw arguments (no `pre_parse_json`, no dropped keys) and raw bytes, so "validate raw
    before coercion" holds fully.
  - The view decides the auth status and body.
  - The SDK already hides crash text (D6).
- **Performance**: same per-request manager pattern as the base (marked as a shortcut in the spike), so the
  same Milestone 4 measurement applies.
- **Maintenance**: we own the adapter. Wire tests D1–D8 must stay in CI and run against each mcp 2.x minor
  release.

For Option B:
- **Compatibility**: base behaviour is unchanged, and existing suites stay green. The extension depends on
  mcp 2.x model fields (`Tool.parameters`, `FuncMetadata.output_schema`; the latter is documented in the SDK
  as "read live"). Pin `mcp>=2.3,<3` and rely on wire tests.
- **Security**:
  - Commerce tools sit on an isolated server with an explicit per-view auth policy.
  - Unexpected exceptions are already hidden (E10).
  - The SDK silently drops unknown top-level arguments and parses JSON strings (E6), so "validate raw before
    coercion" holds only below the top level. That is documented, not worked around.
  - Identity Binding (principal against `ucp-agent`) is the extension's job.
  - Signature or `Content-Digest` verification cannot use the body the base hands to the SDK. It would need
    `request.body` before DRF parsing. Deferred, since it is optional for catalog calls.
- **Performance**: the base creates a `StreamableHTTPSessionManager` and runs `async_to_sync` on every
  request. Its cost against the ≤5 ms warm-overhead target is not yet measured (Milestone 4).
- **Maintenance**: one adapter module owns the SDK coupling. B1 and B2 are optional upstream PRs.

## Verification

Commands, run from `vendor/django-mcp-server` with a venv created by `pip install -e ".[skills]" pytest pytest-django djangorestframework-csv drf-excel uvicorn httpx`:

```sh
(cd examples/mcpexample && ../../.venv/bin/python -m pytest -q)               # 40 passed
PYTHON=$PWD/.venv/bin/python test/parity/bin/check                            # 132/132 + smoke ok
(cd examples/mcpexample && ../../.venv/bin/python -m pytest -q -c pytest.ini --rootdir=. \
    -p no:cacheprovider ../../../../audit/test_m0_probes.py)                    # 15 passed
(cd ../../audit && ../vendor/django-mcp-server/.venv/bin/python -m pytest -q -p no:django \
    -p no:cacheprovider direct_sdk)                                             # 8 passed (Option A spike)
```

Acceptance criteria for this ADR:

- All 15 probes and all 8 spike tests pass at the pinned revisions.
- Base suites are unchanged and green.
- Every decision above cites a probe or a source location.

Open questions for review:

0. **Resolved: Option A.** Updated accordingly: `CLAUDE.md` ("Reuse django-mcp-server"),
   `01-architecture.md` (component diagram, `UCPServer` wraps `DjangoMCP`) and `02-protocol.md`. With A,
   questions 1–3 below are resolved in the extension; questions 4–7 apply to both options.

1. **Distribution (blocker for release, not for M1).** The fork shares the PyPI name `django-mcp-server`
   with upstream, which lacks mcp 2.x support. Options:
   - pin `git+https://github.com/frutik/django-mcp-server@<sha>` (cannot be a PyPI dependency)
   - publish the fork under a new name
   - upstream the mcp 2.x changes

   Needs an owner decision (ADR 0010).
2. **Resolved in ADR 0007 (accepted 2026-12-02):** the view sets the spec's HTTP statuses. **HTTP status for `-32001`.** UCP gives REST statuses (400, 422, 424) but, for MCP, only says the HTTP
   status is primary for protocol errors. Is HTTP 200 acceptable for negotiation JSON-RPC errors? Decides
   whether B3 is needed.
3. **Resolved in ADR 0007 (accepted 2026-12-02):** HTTP 401 with JSON-RPC `-32000`. **Auth failure body.** Should 401 and 403 carry a JSON-RPC `-32000` body (needs a view subclass in the
   extension, not a base change) or the DRF `{"detail"}` body?
4. **python-sdk version.** Which UCP revision produced PyPI `ucp-sdk` 0.5.0? The `v2026-08-25` SDK tag has
   no `ucp-lock.json`, while `main` locks UCP `main@8d8a62a`. Decide whether to use the SDK or generate
   models (ADR 0004).
5. **Schema bundling.** How to resolve `ucp_request`/`ucp_response` annotations and the unversioned `$id`s
   into the published per-direction schemas: the official `ucp-schema` tool (Rust) or our own resolver
   (ADR 0003).
6. **ASGI parallelism.** Do thread-sensitive `sync_to_async` calls serialize merchant search across
   concurrent ASGI requests? E12 and E13 prove isolation, not throughput (Milestone 4 benchmark).
7. **Search error branch.** OpenRPC's `search_catalog` result is `search_response` only, but
   `capabilities_incompatible` returns an `error_response` result. Should the published `outputSchema` be a
   `oneOf` (as `catalog_get_product_result` is), or `search_response` alone?
