# Catalog capabilities

## Search (v0.1)
Capability `dev.ucp.shopping.catalog.search`, tool `search_catalog` (verified against the pinned spec; ADR 0008). The merchant hook receives the validated `catalog` dict with `pagination.limit` set to the effective page size (default 10, clamped to `max_limit`) and returns `SearchPage(products, pagination, messages, policies)` of plain JSON values. Requests failing the published input schema, or with neither a non-empty `query` nor `filters`, are JSON-RPC `-32602` (HTTP 400); merchants raise `InvalidSearchRequest` for stricter rules. Responses are validated against `search_response`; a violation is a generic `-32603` (HTTP 500) and is logged by location only. Search and lookup are independently adoptable. The toolset owns validation, negotiation, response metadata and errors. Internal hooks must not be published as MCP tools.

Example illustrative request (validate fields against upstream before use):
```json
{"meta":{"ucp-agent":{"profile":"https://platform.example/profile.json"}},"catalog":{"query":"waterproof hiking boots","context":{"address_country":"NL"},"filters":{"price":{"max":15000}},"pagination":{"limit":20}}}
```
Support queryless browsing where required. Preserve backend ordering, no implicit reranking or deduplication. Empty results are successful structured responses. Apply all required filters; never silently drop unsupported filters. Variant constraints must match the same variant: black size 42 and blue size 44 must not satisfy black size 44. Merchant owns visibility and backend execution.

## Pagination
`CursorCodec` (implemented, ADR 0008) signs with `django.core.signing` and binds cursors to `query`, `filters`, `context`, protocol version, platform profile, principal and a namespace; `limit`, `signals` and `attribution` are not bound. Invalid, expired or cross-context cursors are `-32602`. Original proposal: provide optional CursorCodec using Django signing or equivalent. Bind cursor to normalized query/filter hash, tenant, principal/visibility scope, protocol version and expiry. Opaque to clients; signing alone does not conceal sensitive state, so use encryption or server-side state when needed. Reject tampered, expired and cross-context cursors. Use stable keyset for ORM, search_after with optional PIT for OpenSearch/Elasticsearch, wrapped upstream cursor for external APIs. Stable tie-breaker required. Document consistency under catalog changes and PIT cleanup.

## Product mapping
Use generated official types for products, variants, prices, availability, media, options, categories, seller and policies as applicable. Merchant maps source data; never invent missing price, availability or identifiers. Required-field failures must be controlled and documented. Stable product and variant identities; preserve distinction between product, variant and merchant offer. Money uses currency-specific minor units and Decimal or integer values, never binary floating point. Document multi-merchant mapping separately, including future checkout identity compatibility.

## Lookup (v0.2)
Proposed identifier `dev.ucp.shopping.catalog.lookup`; required tools `lookup_catalog` and `get_product`. Advertise only when both are implemented. Merchant hooks `_lookup` and `_get_product`. Support product and variant identifiers, correlation with requested IDs, partial success, unknown IDs, duplicate IDs, batch limits, selected options and preference relaxation as specified. Variant selection is not search ranking.

## Example applications
Django example: Product(name, description, brand, category, published); Variant(product FK, SKU, color, size, price_minor, currency, in_stock). Use deterministic fixture data, published-only visibility, correct same-variant filtering, stable pagination and prefetch to avoid N+1. Run via Docker Compose without LLM keys or GPU.

OpenSearch example: optional dependency, BM25 over name^3, brand^2, description; nested variant filters and search_after with tie-breaker. Map product_id/name/description/brand/variants/categories to official types. Hybrid retrieval optional; switching ranking must not change protocol implementation. Demonstrate same client request against both backends.
