# Protocol foundation

## Normative sources
Official pinned UCP specification overrides this design. Record conflicts in ADRs. Pin an immutable upstream revision, import schemas with license notices and checksums, resolve references locally, and generate typed Pydantic models only where useful. Evaluate existing UCP SDK first. JSON Schema validation remains authoritative; generated models may lose constraints. No runtime remote schema resolution. Validate raw requests before coercion, semantic invariants, and serialized responses. Test aliases, nullability and optional fields.

## Registry and server
CapabilityDefinition contains name, version, specification URL, schema URL, required tools and service. Registry is per server, immutable after initialization, rejects duplicates and incomplete implementations. UCPServer owns one low-level `mcp.server.Server` and its Django view, coordinates registry, negotiation, validation and discovery; MCP protocol handling stays in the SDK. Proposed methods: register_toolset, get_profile, discovery_view, check_configuration. Multiple instances must isolate policies, data and caches.

## Discovery
Expose GET `/.well-known/ucp` as a Django JSON view. Generate deterministic profile from actual registered capabilities, including version, services, MCP endpoint and schema references per official schema. Never advertise unsupported capabilities. Explicit configured public URL, never untrusted Host header. Support ETag/cache headers. Validate the entire profile against the pinned schema. Mount MCP endpoint using audited base API.

## Negotiation and platform profiles
Resolve agent profile metadata when required by the official specification. Implement injectable ProfileResolver with static test implementation and secured HTTP implementation. Cache validated profiles with bounded TTL and policy-aware keys. Negotiate exact compatible versions and capabilities using upstream rules; do not infer compatibility from date ordering. Initially support one version. MCP and UCP version negotiation are independent. Negotiation is not authentication.

Internal immutable UCPRequestContext: request_id, negotiated version/capabilities, principal, tenant, locale and currency where applicable. Never store in mutable globals.

## Tool lifecycle
1. Authenticate and authorize according to endpoint policy; validate raw arguments and metadata.
2. Resolve platform profile safely and negotiate capability.
3. Construct typed request and request-scoped context.
4. Execute merchant hook with deadline.
5. Construct official UCP response and metadata.
6. Validate serialized payload and return native MCP structuredContent.

Exact input/output schemas, tool names and JSON-RPC behavior must be verified on the wire. No proprietary wrappers or JSON-in-text-only responses. Publish exact schemas via the SDK's public `Tool(input_schema, output_schema)` and return `CallToolResult` with `structuredContent` plus JSON text (ADR 0001).

## Errors
Separate transport/protocol failures, normal commerce outcomes (empty results, unknown identifiers), and internal failures. Implemented without a central translator: discovery and version failures are `UCPTransportError` (`-32001`), authentication and authorization failures are `-32000`, and `capabilities_incompatible` is a result (all in ADR 0007). Invalid input and cursors are `InvalidSearchRequest` (`-32602`, HTTP 400). Every unexpected or invalid merchant output becomes a generic `-32603` with HTTP 500 (ADR 0008). No invented wire codes. Never expose stack traces, SQL, credentials or internal index names. Test oversized lookup requests and malformed arguments against normative rules.

## Configuration
Endpoint URLs and profile policy are per-instance constructor arguments, not settings (ADR 0007), so several servers keep separate policies:
```python
from django_mcp_ucp.protocol.profiles import CachedProfileResolver, HttpProfileResolver
from django_mcp_ucp.server import UCPServer

commerce = UCPServer(
    name='shop', public_base_url='https://shop.example.com', mcp_path='/ucp/mcp',
    toolsets=[ShopCatalog()],
    profile_resolver=CachedProfileResolver(
        HttpProfileResolver('2026-08-25', allowed_hosts={'agent.example'}),  # timeout=3, max_bytes=256 KiB
        key_prefix='shop', ttl=300),
)
urlpatterns = [path('', include(commerce.urls))]  # /.well-known/ucp and /ucp/mcp at the site root
```
The default resolver accepts no platform. `allow_any_public_host=True` enables permissionless fetching.

Settings that remain (`VERSION` is implemented; the rest are proposals for later milestones):
```python
DJANGO_MCP_UCP = {
 'VERSION': '2026-08-25',
 'VALIDATE_REQUESTS': True, 'VALIDATE_RESPONSES': True,
 'DEFAULT_PAGE_SIZE': 20,
 'MAX_PAGE_SIZE': 50, 'MAX_QUERY_LENGTH': 1024, 'CURSOR_TTL': 900,
 'MAX_RESPONSE_BYTES': 2097152, 'SEARCH_TIMEOUT': 5,
 'ENABLE_TELEMETRY': True,
}
```
Defaults are proposals; official limits take precedence. Django system checks should reject unsupported versions, missing URLs/schemas, duplicate or incomplete capabilities and incompatible dependencies; warn on insecure configuration, disabled validation and non-shared cache where relevant. Version upgrades require new pinned schemas, model generation, semantic diff, conformance tests and documented compatibility. Package, MCP SDK, MCP protocol and UCP versions are independent.
