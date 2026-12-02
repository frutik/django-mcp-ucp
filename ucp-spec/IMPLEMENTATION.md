# Implementation backlog

Estimated v0.1 effort: 11–17 working days, conditional on audit. Lookup: additional 3–5 days. These are planning estimates, not commitments.

## Milestone 0 — Audit (1–2 days)
- [x] Inspect actual source and tests of frutik/django-mcp-server.
- [x] Verify inherited tool registration, private hook exclusion, exact tool names, explicit input/output schemas and nested types.
- [x] Verify native structuredContent, JSON-RPC errors, request authentication context, server isolation, sync/async, WSGI/ASGI and stateless behavior.
- [x] Pin official UCP revision and identify normative requirements.
- [x] Resolve dependency distribution strategy; identify minimal generic changes and preserve existing tests.
- [x] Write ADR 0001 with source locations, executable evidence, alternatives and unresolved questions.

Do not implement UCP yet. Proposed APIs are not existing functionality.

Outcome: ADR 0001 accepted Option A — depend on the `mcp` SDK directly with an owned Django view adapter; django-mcp-server is not a dependency. ADR 0010 (distribution) reduces to normal PyPI dependencies.

## Milestone 1 — Foundation (2–3 days)
- [x] Initialize package and CI.
- [x] Import official schemas, manifest/checksums/licenses (ADR 0003). Models not generated: deferred to ADR 0004.
- [x] Implement local schema registry and validation (ADR 0003).
- [x] Implement settings, system checks and capability registry. Settings hold only `VERSION`; other keys arrive with the feature that reads them.
- [x] Port the ADR 0001 spike adapter (`django_mcp_ucp.transport`) with its D1–D8 wire tests.

## Milestone 2 — Discovery and negotiation (2–3 days)
- [x] Implement UCPServer and discovery view/profile generation (ADR 0007).
- [x] Implement static and secure HTTP profile resolvers, caching and negotiation (ADR 0007).
- [x] Test invalid profiles, version mismatch and SSRF controls.

## Milestone 3 — Search (2–3 days)
- [x] Implement base toolset, request context and CatalogSearchToolset (ADR 0008).
- [x] Implement SearchPage, response construction, error translation and cursor helpers (ADR 0008).
- [x] Verify exact wire schemas and structured responses (official example round-trips exactly).

## Milestone 4 — Tests and examples (3–4 days)
- [x] Build synthetic Django shop and mapping (`examples/django_shop`).
- [x] Add official fixtures and independent wire tests (oracle tasks through the real SDK client; matrix in 05-testing.md).
- [x] Test WSGI/ASGI, stateless, security and concurrency (C023 timeout out of scope for v0.1).
- [x] Add OpenSearch example and run benchmarks (OpenSearch backend in `examples/django_shop`, Compose verified for both backends; in-process benchmark of the ORM backend only).

## Milestone 5 — Release (1–2 days)
- [ ] Document public API, compatibility, security, conformance coverage and deployment.
- [ ] Verify package build and dependency distribution.
- [ ] Prepare demonstration and release v0.1.0.

## Milestone 6 — Lookup (3–5 days)
- [ ] Implement lookup_catalog and get_product.
- [ ] Implement correlation, variant selection and preference relaxation.
- [ ] Extend conformance tests; release v0.2.0.

## ADR backlog
0001 base integration; 0002 separate package; 0003 schema authority; 0004 generated models; 0005 registry; 0006 structured responses; 0007 profile resolution/SSRF; 0008 cursors; 0009 sync/async; 0010 distribution; 0011 multi-merchant identity; 0012 version upgrades.
