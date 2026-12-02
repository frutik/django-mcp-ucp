# Architecture and scope

## Goal
Enable a Django merchant to expose an existing search service through UCP with one business-logic hook and product mapping. Target integration time: 30–60 minutes excluding complex mapping. Package `django_mcp_ucp`; MIT license (decided 2026-12-02; bundled UCP schemas remain Apache-2.0). Initial target UCP version `2026-08-25`, subject to verification and immutable revision pinning.

## Scope
v0.1: Catalog Search, discovery, capability negotiation, official schemas, structured MCP responses, pagination, security, example application, conformance tests. v0.2: Catalog Lookup (`lookup_catalog`, `get_product`). No checkout, payments, orders, carts, LLM inference, ranking, taxonomy, mandatory database or search engine, or new MCP transport. REST binding is deferred.

## Components
```mermaid
flowchart TD
 A[External agent] --> D[Discovery endpoint]
 A --> M[Public commerce MCP endpoint]
 M --> V[django-mcp-ucp view adapter]
 V --> B[mcp SDK low-level Server]
 B --> U[django-mcp-ucp]
 D --> U
 U --> S[Merchant search and mapping]
 S --> E[ORM / OpenSearch / external API]
```
The `mcp` SDK owns the MCP protocol (JSON-RPC, initialization, protocol versions, Streamable HTTP). The extension owns a thin Django view adapter (raw body, HTTP status, pluggable authentication), tool publication with exact official schemas, UCP discovery, schemas, negotiation, validation, error translation and response construction. Merchant owns visibility, search, ranking, inventory, pricing and mapping. Dependency direction must never reverse. Only public SDK APIs are used (ADR 0001).

## Proposed public API
```python
from django_mcp_ucp.catalog import CatalogSearchToolset, SearchPage
from django_mcp_ucp.server import UCPServer

class ShopCatalog(CatalogSearchToolset):
    def _search(self, request, context):  # request: the validated `catalog` dict
        page = product_search(query=request.get('query'), filters=request.get('filters', {}),
                              limit=request['pagination']['limit'])
        return SearchPage(products=[to_ucp_product(p) for p in page.products],
                          pagination=page.pagination)

commerce = UCPServer(name='shop-commerce', public_base_url='https://shop.example.com',
                     mcp_path='/ucp/mcp', toolsets=[ShopCatalog()])
```
Implemented in Milestone 3 (ADR 0008). `CatalogSearchToolset` is a plain class, not an MCP toolset base: the extension publishes tools by explicit name, never by method reflection (ADR 0001). Only intended public tools may be published. The commerce endpoint is its own SDK server and view, isolated from any internal MCP endpoint.

## Repository layout
```text
src/django_mcp_ucp/
  apps.py settings.py checks.py exceptions.py context.py server.py urls.py
  protocol/versions.py registry.py discovery.py negotiation.py profiles.py metadata.py validation.py responses.py
  schemas/v2026_08_25/{official,generated,manifest.json}
  catalog/search.py lookup.py models.py pagination.py filters.py
  security/profile_fetcher.py policies.py limits.py
  observability.py
scripts/import_ucp_schemas.py generate_models.py verify_schemas.py
examples/django_shop/ opensearch_shop/
tests/unit/ integration/ conformance/ security/ performance/ fixtures/
docs/adr/
```
No mandatory Django models or migrations. Use Django cache abstraction; Redis optional. Support sync merchant hooks (run via `sync_to_async(thread_sensitive=True)`) and async; WSGI, ASGI, stateless and multi-worker execution. Keep generated protocol models versioned separately from stable public abstractions.
