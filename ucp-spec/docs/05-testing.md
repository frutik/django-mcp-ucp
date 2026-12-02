# Testing and acceptance criteria

## Strategy
Unit tests for schema registry, negotiation, discovery, errors, cursor, money and mapping. Django integration tests with the real `mcp` SDK through our view under WSGI and ASGI. Independent MCP client tests inspect tools/list and tools/call wire responses, exact schemas and native structuredContent. Import official fixtures where licensing permits; distinguish project fixtures. Property tests with Hypothesis for cursors, money, nested inputs and pagination. All applicable upstream normative requirements must map to tests.

## Conformance matrix
| ID | Scenario |
|---|---|
| C001–003 | Discovery valid, search registered, incomplete capability rejected |
| C004–006 | Exact tool name and published input/output schemas |
| C007–010 | Valid request, missing metadata, incompatible version, invalid profile |
| C011–016 | Empty results, browsing, category, price, combined and same-variant filters |
| C017–021 | First/next/final page, expired and tampered cursors |
| C022–024 | Invalid merchant response, timeout, native structured output |
| C025–030 | Concurrent isolation, WSGI, ASGI, stateless, public tool isolation, cross-tenant cursor |

Expand each grouped ID into separate tests and add lookup cases in v0.2. Security regression tests include DNS rebinding, redirects, private addresses, oversized requests and cross-tenant access.

## Datasets
Deterministic synthetic catalog: 1,000 products, 5,000 variants, 20 categories; unavailable variants, missing optional data, multiple currencies, tied scores, Unicode, long descriptions and deliberately invalid records. Optional Amazon ESCI (https://github.com/amazon-science/esci-data) for ranking parity, not transactional conformance. At least 50 reproducible shopping tasks with deterministic assertions for product existence, price, availability and hard constraints. Example: black waterproof hiking boots, size 44, under EUR 150; all returned matches must satisfy constraints. Subjective relevance optionally evaluated via Quepid or calibrated judges.

## Benchmarks
Compare direct merchant search, custom MCP, UCP warm cache, UCP cold cache and large responses. Same hardware, catalog snapshot and retrieval configuration. Test 10/20/50 products and concurrency 1/10/50. Report throughput, p50/p95/p99, CPU, memory, errors and separate cold profile fetch costs. Proposed targets: warm overhead p50 <=5ms, p95 <=15ms; end-to-end search latency increase <=10% versus baseline (report separately if baseline is very fast). 100% valid benchmark responses and ranked ID parity for equivalent requests; zero hard-filter violations, price conversion errors, invented products or unexpected reordering. These are targets, not measured results.

## CI and release gates
Ruff, formatting, static typing, unit/integration/conformance/security tests, schema reproducibility, package build and example smoke test. Derive Python/Django/MCP SDK compatibility matrix from audited dependencies. Pin `mcp` to a tested 2.x range and run wire tests against each new minor release.

Release v0.1 only when discovery, registry, negotiation, secure resolver, search, pagination, exact schemas, structured responses and error mapping pass independent wire tests; public/internal isolation and WSGI/ASGI/stateless tests pass; example works; performance evaluated; documentation, ADRs and distribution verified. No claim of full UCP commerce conformance: scope is Catalog Search over MCP for pinned version.
