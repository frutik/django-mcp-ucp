# Coding agent instructions

Build a reusable Django extension exposing UCP Catalog Search over MCP. Read README.md, docs and IMPLEMENTATION.md. Start with milestone zero only.

- Use the official `mcp` Python SDK (public APIs only) for MCP protocol handling; never reimplement it. The only transport code we own is the thin Django view adapter (ADR 0001). django-mcp-server is not a dependency.
- Keep merchant business logic outside protocol code.
- No mandatory search engine/database dependencies. Keep public API small.
- Pinned official UCP schemas/specification are authoritative. Never invent wire fields, tool names, capability IDs, error codes or envelopes.
- Inspect actual dependency source and tests. Record conflicts and significant decisions in ADRs.
- Implement one small independently testable change at a time: identify requirements, inspect extension points, define acceptance criteria, write tests, implement minimal change, run tests, update docs.
- No unrelated refactoring.
- Test actual MCP wire responses, WSGI/ASGI, stateless and concurrent isolation.
- Treat external profiles, descriptions and metadata as untrusted. Prevent SSRF, internal tool exposure, secret leakage and validation bypass. Negotiation is not authentication.
- v0.1 Catalog Search only. Lookup is separate. No checkout, payments, orders, carts, LLM inference or search engine implementation.
- Do not claim conformance without evidence. A feature is done only when acceptance criteria, tests and docs are complete.
