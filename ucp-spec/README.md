# django-mcp-ucp — implementation specification

Proposed reusable Django extension for UCP Catalog Search over MCP. Start with `docs/01-architecture.md`, then execute milestone zero in `IMPLEMENTATION.md`. `CLAUDE.md` defines coding-agent constraints. This archive reorganizes the preceding specification into implementation-oriented Markdown files; it is not an implemented or tested package.

- [Architecture and scope](docs/01-architecture.md)
- [Protocol foundation](docs/02-protocol.md)
- [Catalog capabilities](docs/03-catalog.md)
- [Security and operations](docs/04-security-operations.md)
- [Testing and acceptance](docs/05-testing.md)
- [Implementation backlog](IMPLEMENTATION.md)
- [ADR template](docs/adr/TEMPLATE.md)

References: [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [UCP repository](https://github.com/Universal-Commerce-Protocol/ucp), [catalog MCP binding](https://ucp.dev/specification/shopping/catalog/mcp/), [MCP specification](https://modelcontextprotocol.io/specification/).

All proposed APIs, schema examples and version identifiers must be verified against pinned upstream revisions. No conformance is claimed. Integration architecture: [ADR 0001](docs/adr/0001-base-framework-integration.md) (Option A: `mcp` SDK directly, no django-mcp-server).
