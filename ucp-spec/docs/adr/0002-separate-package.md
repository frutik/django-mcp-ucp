# ADR 0002 — Separate package

Status: Accepted (follows from ADR 0001, Option A)

## Context

UCP support could live in three places:

- inside an MCP framework for Django (originally django-mcp-server)
- in merchant code
- in a package of its own

`01-architecture.md` requires the following:

- The MCP layer stays domain-agnostic.
- Dependency direction never reverses.
- No mandatory database or search engine.
- Search and lookup can be adopted independently.

ADR 0001 removed django-mcp-server as a dependency. The extension now builds on the official `mcp` SDK
and a Django view it owns.

## Decision

UCP support ships as its own distribution:

- distribution name `django-mcp-ucp`
- import package `django_mcp_ucp`
- its own repository layout (`src/`, `tests/`, `scripts/`), CI and versioning

Its runtime dependencies are only Django, `mcp>=2.3,<3` and `jsonschema`. It has no models or migrations.
Merchant search and mapping code stays in the merchant's project and is called through hooks.

## Alternatives

- **Add UCP to django-mcp-server.** Rejected. It would put commerce semantics into a generic MCP framework,
  and ADR 0001 found the framework's registration model unsuitable. Distribution of the fork is also
  unresolved.
- **A UCP module copied into each merchant project.** Rejected: there would be no shared conformance
  tests, and no single place to upgrade pinned schemas.
- **Split into `ucp-core` and Django packages now.** Deferred. Only Django is a target, and an extra
  package layer is not justified until a second framework needs the protocol code.

## Consequences

- Package, MCP SDK, MCP protocol and UCP versions are versioned independently (`02-protocol.md`).
- Releases need only PyPI dependencies, so ADR 0010 (distribution) is a plain packaging task.
- The package is MIT licensed (decided 2026-12-02; `LICENSE`, metadata `MIT AND Apache-2.0`), and the bundled UCP schemas are
  Apache-2.0 (ADR 0003).

## Verification

- `pyproject.toml` declares exactly the dependencies above.
- `tests/test_transport.py::test_no_django_mcp_server_or_drf_loaded` passes.
- The wheel builds and contains the pinned schemas (checked in Milestone 1).
