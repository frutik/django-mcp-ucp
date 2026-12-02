# ADR 0003 — Schema authority and local schema store

Status: Proposed

## Context

`02-protocol.md` and `CLAUDE.md` make the pinned official UCP schemas authoritative and forbid runtime
remote schema resolution. ADR 0001 left two questions open:

- Open question 5: how to handle `ucp_request` and `ucp_response` annotations and the unversioned `$id`s.
- Whether to use the python-sdk models (ADR 0004).

Facts at UCP tag `v2026-08-25` (`87dd4b1`):

- Every file under `source/schemas/` has `$id` = `https://ucp.dev/schemas/<path>`. Cross-file `$ref`s are
  relative, so they resolve locally once each file is registered under its `$id`.
- `source/services/shopping/mcp.openrpc.json` defines the `search_catalog` params `meta` and `catalog`. It
  has no `$id`; its references are relative (`../../schemas/...`).
- **Request/response annotations.** The `$ref` closure of `catalog_search.json#/$defs/search_request`
  carries no `ucp_request` or `ucp_response` annotation, so the raw schema is exactly the request schema.
  This was checked by walking the closure: 47 files.
- In `search_response`, `ucp_request: "omit"` appears only on fields that are response-only anyway
  (`actions`, `map_order`, `actions.instance.id` and `actions.instance.config`). For v0.1, no
  per-direction resolution is needed.
- **Formats.** Schemas use `format` (`uri` 28 times, `date-time` 8, `date` 2, `uri-reference` 1, `uuid` 1).
  In JSON Schema 2020-12, `format` is an annotation by default.
- `schemas/transports/mcp_tool_call.json` is the official envelope for MCP `tools/call` requests and
  responses: arguments in `params.arguments`, output in `result.structuredContent`.
- The UCP conformance suite has no catalog tests, so the spec's annotated examples are the only official
  catalog fixtures.

## Decision

1. **Import from git objects at the tag.** `scripts/import_ucp_schemas.py --ucp-repo <checkout> --tag <tag>`
   copies `source/schemas/**`, `source/services/shopping/mcp.openrpc.json` and `LICENSE` (Apache-2.0)
   into `src/django_mcp_ucp/schemas/v<version>/official/`.
   - It writes `manifest.json` with the tag, commit and a SHA-256 for each file.
   - Files are read from the tag's git objects, so the checkout's working tree does not matter.
   - Re-running the script must give a byte-identical result. A CI job enforces this.
2. **Official examples become test fixtures.** The script also extracts the spec's
   `<!-- ucp:example schema=shopping/catalog_search -->` blocks from `catalog/mcp.md` and `catalog/search.md`
   into `tests/fixtures/ucp_v<version>/`.
   - It substitutes `{{ ucp_version }}`.
   - It skips examples that elide content (`...`).
   - The fixture manifest records each example's source line and its `extract` path.
3. **Local schema store** (`django_mcp_ucp.protocol.validation`).
   - One `referencing.Registry` per pinned version. Each file is registered at `https://ucp.dev/<path>`.
   - For files under `schemas/`, that URI equals their `$id` (enforced by a test).
   - For the OpenRPC document, the URI is an internal name that makes its relative references resolve. It
     is never published.
   - The registry's `retrieve` hook always fails, so an unknown URI raises instead of being fetched.
4. **Validation uses the raw official schemas** with `Draft202012Validator`. `format` is not asserted, per
   the 2020-12 default. Components that depend on a URL being safe, such as the profile resolver in
   Milestone 2, check it themselves.
5. **Defer per-direction resolution.** It is not implemented in v0.1, because the search request closure
   has no annotations. Lookup (v0.2) and any version upgrade must re-run the annotation walk before
   relying on this.
6. **No generated models in Milestone 1.** JSON Schema is the validation authority. Whether to use
   `ucp-sdk` or generated models for typed internal access stays with ADR 0004.
7. **Integrity at startup.** System check `django_mcp_ucp.E003` fails when an installed schema file no
   longer matches its manifest checksum.

## Alternatives

- **Import only the closure of the search schema.** Rejected: copying all of `source/schemas` is about
  550 KB, needs no closure logic, and is already complete for Lookup.
- **Resolve with the official `ucp-schema` tool (Rust).** Rejected for now: it would be a non-Python build
  dependency, and the search closure needs no resolution. Reconsider when annotated request fields
  appear.
- **Assert `format`** with `jsonschema`'s `FormatChecker`. Rejected: `uri` checking needs extra
  dependencies, it is not required by 2020-12, and it would be uneven across formats.
- **Fetch schemas from `ucp.dev` at runtime.** Forbidden by `02-protocol.md` (SSRF and integrity risk).

## Consequences

- The wheel carries 123 pinned files and the Apache-2.0 license (about 550 KB). The package's own license
  is still undecided; Apache-2.0 content can be bundled under either candidate license, as long as the
  `LICENSE` file is kept with it.
- Upgrading to a new UCP version means:
  - running the import script with the new tag
  - adding the new `v<version>` directory
  - re-running the annotation walk
  - running the test suite (ADR 0012).
- **Published tool schemas (Milestone 3).** Official schemas refer to each other through unversioned
  `$id`s, while profiles advertise versioned `https://ucp.dev/<version>/schemas/...` URLs. The published
  tool schemas will need self-contained bundling, as a 2020-12 compound document, so clients need not fetch
  anything. To be decided in Milestone 3.

## Verification

Tests in `tests/test_schemas.py`:
- Installed files equal the manifest exactly, with matching checksums. The pinned tag and commit are
  asserted.
- Every `$id` equals its registered URI.
- Both official search request examples validate: `catalog` against `search_request` and `meta` against
  OpenRPC `meta`.
- The official search response example validates against `search_response`.
- All three examples validate against the official `transports/mcp_tool_call.json` envelope.
- Invalid payloads are rejected, a remote `$ref` raises `Unresolvable`, and an unknown version raises
  `LookupError`.

`tests/test_registry_and_settings.py` covers the E003 tamper check. The `schemas-reproducible` CI job
re-imports the tag and runs `git diff --exit-code`.
