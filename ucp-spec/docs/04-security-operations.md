# Security and operations

## Threat model and controls
| Threat | Control |
|---|---|
| SSRF via platform profiles | HTTPS, explicit trusted hosts by default, validate resolved addresses and actual connection destination, block private/loopback/link-local/reserved/metadata targets, prevent DNS rebinding, no redirects by default, time and size limits |
| Query injection | Typed arguments, allowlisted mapping; never accept raw backend DSL |
| Cross-tenant access | Authorize before retrieval, scope context, caches and cursors |
| Expensive searches | Request limits, deadlines, rate limits, response size bounds |
| Cursor tampering | Integrity protection, expiry and context binding |
| Internal tool exposure | Independent MCP registries and endpoint policies |
| Schema reference attacks | Local pinned registry, no remote resolution |
| Host header injection | Explicit configured public URLs |
| Prompt injection | Treat descriptions and external profiles as data, not instructions; minimize unnecessary fields |
| Privacy leaks | Redact logs, minimize buyer context, no raw queries or IDs as metric labels |

Negotiation does not establish identity. Restricted profile fetching is a proposed secure default; document interoperability limitations and configuration. Do not silently bypass validation or authorization on cache failure. Public catalog must be read-only and isolated from administrative MCP tools. Downstream agent remains responsible for resisting prompt injection.

## Concurrency and deployment
Support WSGI and ASGI, stateless MCP and multiple workers. Avoid blocking async event loop with sync ORM; use audited framework execution mechanisms. No mutable global request state. Signing keys and caches must be consistent across workers. Redis optional. Coalesce concurrent profile cache misses where practical. Bound outbound fetches and backend calls; document cancellation behavior.

## Observability
Trace request validation, authorization, profile resolution/cache, negotiation, merchant search, response construction/validation and MCP serialization. Counters: requests, profile cache hits, negotiation errors, response validation errors. Histograms: request/backend/validation/profile duration, products returned, response bytes. Labels: operation, capability, version, outcome, configured backend type. No high-cardinality personal identifiers. Structured logs contain request ID, operation, version, duration, backend duration, count and outcome. OpenTelemetry optional; no mandatory monitoring service.
