# ADR 0007 — Discovery, negotiation and platform profile resolution

Status: Accepted (2026-12-02)

## Context

Normative sources at UCP `v2026-08-25`, all in `overview/index.md` unless noted:

- Profile Structure and Business Profile
- Hosting: HTTPS, no 3xx, `Cache-Control: public, max-age>=60`, a validator SHOULD be present
- Fetching: HTTPS, no redirects, special-use IPs refused (resolved address, DNS rebinding), timeouts,
  TTL floor of 60 s, a body bound of at least 128 KiB
- Authority Binding
- Negotiation Protocol, Intersection Algorithm, Error Handling and error codes
- Version Selection
- Identity Binding
- `catalog/mcp.md` Discovery

Profile URLs (`meta.ucp-agent.profile`) and profile bodies come from untrusted clients.

## Decision

### Discovery

1. **Per-instance configuration.** `UCPServer(name=, public_base_url=, mcp_path=, toolsets=, profile_resolver=, authenticate=, authorize_profile=, discovery_max_age=)`.
   - The constructor validates its arguments and raises `ImproperlyConfigured`.
   - This replaces the proposed global `PUBLIC_BASE_URL`, `MCP_ENDPOINT` and `PROFILE_*` settings in
     `02-protocol.md`, so several instances keep their policies separate. Only `VERSION` remains a setting.
2. **Profile.** Generated once from the capabilities actually registered:
   - `ucp.version`, one `dev.ucp.shopping` service with `transport: "mcp"` and the official OpenRPC
     `schema` URL, the `endpoint`, `capabilities` and an empty `payment_handlers`.
   - It is validated against `profile.json#/$defs/business_schema` when the server is constructed.
   - The endpoint comes from the configured `public_base_url`, never from the `Host` header.
   - No `keys[]` (no signing in v0.1) and no `supported_versions` (one version).
   - The service `spec` URL follows the Business Profile example (`…/specification/overview/`).
     `catalog/mcp.md` writes it without the trailing slash.
3. **`GET` / `HEAD /.well-known/ucp`.**
   - The body is deterministic: sorted keys and fixed separators. The `ETag` is the SHA-256 of the body,
     so it is identical across workers, and a matching `If-None-Match` returns 304.
   - `Cache-Control: public, max-age=N` with N ≥ 60. There is no redirect and no trailing-slash alias.
   - Tested under Django's default middleware stack.

### Negotiation (per tool call)

The steps, in order:

1. `meta` is validated against the OpenRPC `meta` schema. If it is missing or malformed, the call fails
   with `invalid_profile_url` (C008).
2. **Identity Binding.** When `authenticate` is configured, `authorize_profile(principal, profile_url)` is
   required. A refusal is JSON-RPC `-32000` "Forbidden" with HTTP 403. Negotiation never stands in for
   authentication.
3. The profile is resolved off the event loop (`sync_to_async(thread_sensitive=False)`).
4. **Protocol version.** It must equal ours; otherwise the call fails with `version_unsupported`
   ("Request-Time Validation": match `version` or a `supported_versions` key, which we do not publish).
5. **Capability intersection.**
   - Platform entries whose `schema` URL fails authority binding are dropped. The spec says businesses
     SHOULD do this.
   - Matching uses exact version equality.
   - Extension pruning is a no-op while no registered capability declares `extends`. This is marked as a
     shortcut in the code.
6. If the operation's capability is not in the intersection, the call returns `capabilities_incompatible`
   as a successful result: `ucp.status: "error"`, an unrecoverable message and `continue_url` =
   `public_base_url`.
7. The toolset receives an immutable `UCPRequestContext`: version, the negotiated capabilities relevant to
   this operation only, profile URL, principal and request.

### Errors and HTTP status

This resolves ADR 0001 open questions 2 and 3. The MCP binding of Error Handling says servers "MUST
return the corresponding HTTP status code alongside the JSON-RPC error". The view therefore sets:

| JSON-RPC error | `data.code` | HTTP |
|---|---|---|
| -32001 "UCP discovery failed" | `invalid_profile_url` | 400 |
| -32001 "UCP discovery failed" | `profile_unreachable` | 424 |
| -32001 "UCP discovery failed" | `profile_malformed` | 422 |
| -32001 "Protocol version not supported" | `version_unsupported` | 422 |
| -32000 "Unauthorized" / "Forbidden" | — | 401 / 403 |
| -32603 | — | 500 |

The statuses are the REST column of the spec's error table. The messages and `data` shape are copied
from the spec's MCP examples. The view maps them by reading the single JSON-RPC response body the SDK
returns (`json_response=True`). Other JSON-RPC errors keep the SDK's status, except `-32602`, which ADR 0008 maps to HTTP 400.

A host refused by policy (not allow-listed, special-use address, DNS failure) maps to
`invalid_profile_url`, the code whose description includes "unresolvable". No new code is invented.

### Profile resolvers

All resolvers implement `resolve(url) -> validated profile` and raise `UCPTransportError` otherwise.

- **`StaticProfileResolver`** is the pre-approved platform registry the spec says businesses SHOULD keep.
  Profiles are validated at construction, and unknown URLs are refused. A resolver with no entries is
  the **default**, so no outbound fetch happens unless the merchant configures one.
- **`HttpProfileResolver`**:
  - **URL policy.** HTTPS only, no userinfo. URLs containing whitespace or backslashes are refused,
    because `urlsplit` is not a WHATWG parser. The host must be on `allowed_hosts` unless
    `allow_any_public_host=True` is set explicitly. All of this is checked before any DNS lookup.
  - **One DNS lookup.** Every returned address must be global, and IPv4-mapped IPv6 addresses are
    unwrapped. Loopback, private, link-local (including `169.254.169.254`), CGNAT, multicast, reserved and
    unspecified addresses are refused. Loopback is allowed only with `allow_loopback=True`, the spec's
    local-development exception.
  - **Connection.** It goes to the checked address. TLS uses `server_hostname=<host>` with certificate and
    hostname verification on, so DNS rebinding cannot redirect the connection. The `Host` header is
    preserved.
  - **Limits.** Any non-200 response, every 3xx included, is `profile_unreachable`. A wall-clock deadline
    (default 3 s) covers connect and read, so a server trickling bytes cannot hold the request. The body
    is capped (default 256 KiB, floor 128 KiB) and an oversized body is `profile_malformed`.
  - **Validation.** Bodies that are not JSON, including deeply nested ones that raise `RecursionError`,
    are `profile_malformed`. Profiles are validated against `platform_schema` for our version. A profile
    for another version only needs `ucp.version`, so negotiation can answer `version_unsupported`.
  - **No new HTTP dependency.** Built on stdlib `http.client`, which follows no redirects and reads no
    proxy environment variables.
- **`CachedProfileResolver`** wraps another resolver.
  - The Django cache key includes a per-server prefix and the SHA-256 of the URL. TTL is at least 60 s.
  - Only validated profiles are stored. Failures are not cached.
  - A cache error falls through to a validated fetch.
  - Concurrent misses are not coalesced; this is marked as a shortcut.

## Alternatives

- **Global settings for URLs and profile policy** (`02-protocol.md`). Rejected because they break
  per-instance isolation, and constructor validation catches errors at startup anyway.
- **HTTP 200 for every JSON-RPC error.** Rejected: it contradicts the MCP binding's MUST quoted above.
- **`httpx` or `requests` for fetching.** Rejected: pinning the connection to the checked IP while keeping
  SNI and hostname verification is simpler with stdlib, and it adds no dependency.
- **A system check that every `UCPServer` is routed.** Rejected because instances created in tests or
  scripts would fail the project's checks. Wire tests verify that the advertised endpoint is routed.
- **Answering an unauthorized profile host with `profile_unreachable`.** Rejected: that code's
  description is "Resolved URL but fetch failed", which does not apply to a URL we refuse to fetch.

## Consequences

- Secure by default: no platform is accepted until the merchant configures a static registry or an
  HTTP resolver.
  - Permissionless onboarding requires `HttpProfileResolver(allow_any_public_host=True)`, ideally wrapped
    in `CachedProfileResolver`.
  - DNS resolution is outside the wall-clock deadline (stdlib `getaddrinfo` has no timeout).
  - The spec's discovery-budget measures (global fetch rate limit, backoff, asynchronous 503 discovery)
    are not implemented and are left to deployment.
- **Mapping `-32000` to HTTP 401 or 403 relies on the message text.** Only this package emits `-32000`, so
  that is deterministic, but a toolset that raised `-32000` itself could change the status.
- Response `ucp.capabilities` is limited to the capability of the operation being called.
- Signatures and `keys[]` are not supported. Identity comes from `authenticate` plus `authorize_profile`.

## Verification

| Area | Test file | What it covers |
|---|---|---|
| Discovery | `tests/test_discovery.py` | Exact profile and schema validation, no capabilities without toolsets, headers, 304, 405, no trailing-slash alias under both empty and default middleware, deterministic bytes, invalid configuration refused |
| Negotiation | `tests/test_negotiation.py` | The spec's 9-row authority table verbatim, tricky URLs, intersection, version mismatch, status mapping, the `capabilities_incompatible` payload validated against `error_response.json` |
| Resolvers | `tests/test_profiles.py` | Meta parsing, bare `Host` header on port 443, static registry, URL policy refused before DNS, 14 special-use or mixed address sets, real local TLS server (one DNS lookup, verified certificate, wrong-host certificate refused, redirect not followed, non-200, not JSON, deep nesting, schema violation, oversize, trickle deadline), cache scoping, no caching of failures, cache-outage fallthrough |
| Wire | `tests/test_server.py` | Routed endpoint, results valid against `transports/mcp_tool_call.json`, concurrent ASGI calls isolated, scoped immutable context, invalid metadata 400, unknown profile 400, unreachable 424, version 422, business-outcome 200, unknown tool `-32602`, crash 500, Identity Binding 401/403/200, default middleware |

All tests pass locally on Python 3.14 and Django 6.1. The CI matrix (Python 3.10 and 3.12; `ipaddress`
behaviour differs across versions) has not run yet.

### Open questions

1. Should `allow_any_public_host` come with a built-in global fetch rate limit, or is that left to the
   deployment?
2. Should a custom HTTP status for `-32000` (429, 503) be configurable for merchant hooks, or should hooks
   raise only the package's own errors?
