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

## Coverage (Milestone 4)
Test IDs are relative to the repository root. `ex:` means `examples/django_shop/tests/test_shop.py`, which runs separately with `pytest` in `examples/django_shop`. "Oracle" means `ex:test_every_task_matches_the_oracle_across_all_pages`: 54 reproducible tasks sent through the real MCP SDK client over ASGI, with every page compared against an independent pure-Python oracle.

| ID | Scenario | Tests |
|---|---|---|
| C001 | Discovery valid | `tests/test_discovery.py::test_profile_is_the_official_business_shape`, `::test_discovery_view_headers_and_conditional_get` |
| C002 | Search registered | `tests/test_catalog_search.py::test_exactly_one_tool_with_official_name_and_description`, `ex:test_discovery_advertises_search_only` |
| C003 | Incomplete capability rejected | `tests/test_registry_and_settings.py::test_registry_rejects_incomplete_duplicate_and_mismatched`, `tests/test_discovery.py::test_invalid_configuration_is_refused` |
| C004 | Exact tool name | `tests/test_catalog_search.py::test_exactly_one_tool_with_official_name_and_description` |
| C005 | Published input schema | `tests/test_catalog_search.py::test_published_schemas_are_self_contained[inputSchema]`, `::test_official_request_examples_pass_the_published_input_schema` |
| C006 | Published output schema | `tests/test_catalog_search.py::test_published_schemas_are_self_contained[outputSchema]`, `::test_every_result_passes_the_published_output_schema`, `::test_real_sdk_client_end_to_end` |
| C007 | Valid request | `tests/test_catalog_search.py::test_official_example_round_trips_exactly` |
| C008 | Missing metadata | `tests/test_server.py::test_missing_or_malformed_metadata_is_invalid_profile_url` |
| C009 | Incompatible version | `tests/test_server.py::test_incompatible_version_is_422_version_unsupported` |
| C010 | Invalid profile | `tests/test_server.py::test_unrecognized_profile_is_refused_without_fetching`, `::test_unreachable_profile_is_424_with_spec_envelope`, `tests/test_profiles.py::test_failures_map_to_spec_codes` |
| C011 | Empty results | `tests/test_catalog_search.py::test_empty_search_is_a_plain_success`, oracle |
| C012 | Browsing | `tests/test_catalog_search.py::test_filter_only_browse_is_accepted`, oracle |
| C013 | Category filter | oracle |
| C014 | Price filter | oracle (including the GBP case: filter ignored with a warning) |
| C015 | Combined filters | oracle |
| C016 | Same-variant filters | `ex:test_same_variant_constraint`, oracle |
| C017–C019 | First, next and final page | oracle (walks every page, checks for gaps and duplicates, requires a cursor whenever `has_next_page`), `tests/test_catalog_search.py::test_cursor_round_trip_over_the_wire` |
| C020 | Expired cursor | `tests/test_catalog_search.py::test_cursor_tampering_expiry_and_namespace` |
| C021 | Tampered cursor | `tests/test_catalog_search.py::test_cursor_tampering_expiry_and_namespace`, `::test_wire_rejects_forged_cursor` |
| C022 | Invalid merchant response | `tests/test_catalog_search.py::test_invalid_merchant_output_is_a_generic_internal_error` |
| C023 | Timeout | Out of scope for v0.1 (decided 2026-12-02). The package sets no deadline on the merchant hook; timeouts belong in the merchant's search backend (ADR 0008). |
| C024 | Native structured output | `tests/test_catalog_search.py::test_official_example_round_trips_exactly`, `::test_real_sdk_client_end_to_end` |
| C025 | Concurrent isolation | `tests/test_transport.py::test_asgi_concurrent_requests_are_isolated`, `tests/test_server.py::test_concurrent_asgi_calls_keep_their_own_principal_and_profile` |
| C026 | WSGI | `tests/test_transport.py::test_wsgi_threads_are_isolated`, `ex:test_wsgi_handler_serves_the_same_search` |
| C027 | ASGI | `tests/test_transport.py::test_asgi_concurrent_requests_are_isolated`, oracle |
| C028 | Stateless | `tests/test_transport.py::test_legacy_2025_initialize_then_call_is_stateless` |
| C029 | Public tool isolation | `tests/test_server.py::test_internal_tools_never_reach_the_ucp_endpoint` |
| C030 | Cross-tenant cursor | `tests/test_catalog_search.py::test_cursor_is_bound_to_its_context` (other profile and other principal), `::test_cursor_tampering_expiry_and_namespace` (other namespace) |

Security regressions (DNS rebinding, redirects, private addresses, oversized bodies): `tests/test_profiles.py`.

The OpenSearch backend runs the same 54 tasks (`examples/django_shop/tests/test_opensearch.py`, needs `OPENSEARCH_URL`). Docker Compose was verified for both backends.

Not done yet:
- Hypothesis property tests.
- A benchmark of the OpenSearch backend.
- A cold-profile-fetch benchmark.
- An OpenSearch job in CI.
