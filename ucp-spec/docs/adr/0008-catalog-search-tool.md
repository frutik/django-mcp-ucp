# ADR 0008 — Catalog Search tool

Status: Accepted (2026-12-02). Amends ADR 0007: `-32602` gets HTTP 400 instead of the SDK's status.

## Context

Normative sources at UCP `v2026-08-25`:

- `shopping/catalog/search.md`: Search Inputs, Pagination, Page Size
- `shopping/catalog/mcp.md`: Tools, the `search_catalog` example, Error Handling, Conformance
- `shopping/catalog/index.md`: Messages, Empty Search
- `overview/index.md`: Response Format (dual output, `outputSchema` SHOULD), Error Handling
- the OpenRPC method `search_catalog` and `schemas/shopping/catalog_search.json`

MCP clients validate a tool's structured results against its `outputSchema`. The SDK client does this
for every result without `isError`, using an empty schema registry (`mcp/client/session.py`).

## Decision

### Published tool

- **One tool.** Exactly `search_catalog`, with the description copied from the OpenRPC method. Merchant
  hooks are never published.
- **Bundled schemas.** `inputSchema` and `outputSchema` are JSON Schema 2020-12 compound documents built
  by `SchemaStore.bundle()`.
  - Every official resource they reach (49 files, about 64 KiB each) is embedded unchanged under `$defs`,
    keeping its `$id`.
  - This keeps official relative and recursive `$ref`s working without network access or a registry.
  - A test proves statically that every `$ref` in both documents resolves inside the document.
- **`inputSchema`.** `{meta, catalog}`, both required:
  - `meta` is copied from the OpenRPC components.
  - `catalog` is `search_request`.
- **`outputSchema`** is `anyOf: [search_response, error_response]`. Approved 2026-12-02.
  - The OpenRPC result is `search_response` alone.
  - But `capabilities_incompatible` MUST be returned as a result (overview "Error Handling") with the
    `error_response` shape. That shape fails `search_response`, which requires `products`, and adding
    `products` makes it fail `error_response`.
  - Without the union, conforming MCP clients would reject our own `capabilities_incompatible` result.
  - The union combines only official schemas; nothing is invented.

### Request handling

1. **Validation.** Arguments are validated against the exact published `inputSchema`, resolved the way
   clients resolve it.
2. **Minimum input** (search.md: MUST contain at least one recognized input). The default rule rejects a
   request that has neither a non-blank `query` nor non-empty `filters`. Filter-only browsing is accepted.
3. **Rejections** are JSON-RPC `-32602` with **HTTP 400** (approved 2026-12-02).
   - The spec names no error for invalid search input. `catalog/lookup.md` pairs REST 400 with MCP
     `-32602` for an invalid request (batch limit), and ADR 0007 returns the "corresponding" HTTP status.
   - This also changes the SDK's own `-32602` errors (unknown tool, malformed params) from 200 to 400.
   - The error message names the JSON path and the failed keyword. It never echoes the submitted value.
   - Merchants raise `InvalidSearchRequest(message)` for stricter rules.
4. **Page size.** The toolset computes the effective `pagination.limit` and passes it in the request:
   - the default is 10, as `search.md` recommends;
   - it is clamped to `max_limit`, 50 by default;
   - both are constructor arguments.
   This guarantees the spec's "MUST apply a default page size".
5. **Merchant hook.** `_search(request, context) -> SearchPage`.
   - Sync hooks run through `sync_to_async` in thread-sensitive mode, so the ORM works. Async hooks are
     awaited.
   - **Shortcut:** there is no deadline on the hook. A sync hook cannot be cancelled in its thread, so
     timeouts belong in the backend client.

### Response construction

- **`ucp` member.** `{version, capabilities: {name: [{version}]}}`, built from the negotiated capabilities
  relevant to this operation (ADR 0007).
- **Payload members.**
  - `products` is passed through in the hook's order: no reranking or deduplication.
  - `pagination`, `messages` and `policies` are included only when given.
  - An empty search is `products: []` with no messages (catalog index "Empty Search").
- **Serialization.**
  - The payload is serialized once with `allow_nan=False`. `structuredContent` is parsed back from that
    same text, so it and `content[0].text` are always identical JSON.
  - Non-JSON values (`Decimal`, datetimes, `NaN`) are refused.
- **Validation.** The result is validated against `search_response`.
- **Failures** never reach the wire.
  - Any failure, including a hook returning something other than `SearchPage`, becomes JSON-RPC `-32603`
    "Internal server error" with HTTP 500.
  - The log records the type or the JSON path and keyword, never merchant data.
- **No generated models.** Products are plain JSON validated against the official schemas (ADR 0003).
  `03-catalog.md` proposed generated types; that is still deferred (ADR 0004).

### Cursors

`CursorCodec` uses `django.core.signing`: JSON payload, compressed, `max_age` default 900 s.

- **Binding.** The salt includes a SHA-256 of the canonical JSON of:
  - `query`, `filters` and `context`, the members that determine the result set
  - the protocol version
  - the platform profile URL
  - the principal
  - a namespace

  A cursor from another search, platform, principal or namespace fails exactly like a tampered one.
- **Not bound:** `limit`, per-request `signals` (buyer IP, user agent) and `attribution` (click IDs). These
  may change between pages.
- **Errors.** Invalid, expired and cross-context cursors are `-32602`. The spec names no cursor error.
- **Signed, not encrypted.** Clients can read the position, and the docstring says so.

## Alternatives

- **Inline every `$ref`.** Rejected: the closure contains recursive schemas, so it cannot be fully
  inlined.
- **Publish `$ref`s to `https://ucp.dev/...` without bundling.** Rejected: clients validate with an empty
  registry and would fail to resolve them, or fetch from the network.
- **Omit `outputSchema`** (allowed: it is only a SHOULD). Rejected because clients would lose result
  validation. It stays the fallback if you reject the union.
- **Set `isError: true` on `capabilities_incompatible`.** Rejected: the spec presents it as a successful
  result, and its examples have no `isError`.
- **Return invalid input as an MCP tool error (`isError`) instead of `-32602`.** Rejected because UCP's
  only stated mapping for an invalid catalog request is `-32602`.

## Consequences

- `tools/list` is about 130 KiB.
- Merchants map products to official JSON themselves. Schema violations surface as 500s, with the
  location in the logs.
- HTTP 400 now covers every JSON-RPC `-32602`, including SDK-generated ones.
- **The official MCP SDK client copes with all of this** (tested end to end over ASGI).
  - It accepts the bundled `Tool`.
  - Its own `outputSchema` check passes for both a success and a `capabilities_incompatible` result.
  - On a non-2xx `application/json` response it surfaces the JSON-RPC error in the body, so callers still
    see `-32602`, or `-32001` with `data.code`. Other clients that act on the HTTP status alone see only
    the status. The spec calls the status the primary signal.

## Verification

`tests/test_catalog_search.py` covers:

- **Published tool:** exactly one tool, with the official name and description.
- **Self-contained schemas:** both resolve statically with an empty registry, and contain no
  `ucp_response` annotations.
- **Official examples:**
  - The request examples pass the published `inputSchema`.
  - **Official example round-trip:** `mcp_L124_request.json` is sent through the real server, and the
    merchant returns the products and pagination of `mcp_L162_response.json`. Both `structuredContent`
    and `content[0].text` equal the official response exactly.
- **Output schema:** the success, empty and `capabilities_incompatible` results each pass the published
  `outputSchema`, checked the way the SDK client does it.
- **Hook behaviour:**
  - backend order is preserved
  - async hooks are awaited
  - sync hooks can query the ORM
- **Request validation:**
  - seven invalid requests return 400 / `-32602`
  - filter-only browsing is accepted
  - the default, explicit and clamped page sizes reach the hook
  - a merchant rule rejection returns 400
- **Merchant output:** a missing price, a `Decimal` value and a non-`SearchPage` return each give a
  generic 500. An error is logged, without merchant data.
- **Cursors:**
  - round trip over the wire
  - changed `signals` or `attribution` are accepted; a changed `context` is rejected
  - a cursor reused with a different search, filters, profile or principal is rejected
  - tampered, expired, other-namespace and forged cursors are rejected

- **Real SDK client:** `ClientSession` over `streamable_http_client`, against the ASGI application. It covers
  `list_tools`, a successful search, `capabilities_incompatible`, an invalid catalog (`-32602`) and missing
  `meta` (`-32001 invalid_profile_url`).

The suite has 162 tests, all passing locally on Python 3.14 and Django 6.1. CI has not run them.

## Amendment (2026-12-02, Milestone 4): response validation switch

`CatalogSearchToolset(validate_responses=True)` is the default, and stays the default (confirmed 2026-12-02).

The missing deadline on the merchant hook is accepted for v0.1 (decided 2026-12-02): timeouts are the
merchant backend's job, and C023 is out of scope.

- The in-process benchmark (`examples/django_shop/README.md`) shows that response validation is about
  85% of the protocol overhead. With it, the overhead is +9 to +32 ms at p50 for 10 to 50 products; without
  it, +4.5 to +7.7 ms.
- `validate_responses=False` skips the `search_response` check. Strict plain-JSON serialization still
  applies. Use it only when tests prove the product mapping produces valid responses.
- This was proposed as the `VALIDATE_RESPONSES` setting in `02-protocol.md`. It is a constructor argument
  for the same reason as ADR 0007.
