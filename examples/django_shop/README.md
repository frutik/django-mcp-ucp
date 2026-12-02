# Example: Django ORM shop

A synthetic shop (1,000 products, 5,000 variants, 20 categories) served as UCP Catalog Search over MCP.
Everything in `shop/` is merchant code: the ORM query and the mapping to official UCP products. The protocol
is `django_mcp_ucp`.

## Run

```sh
pip install -e ../.. -r requirements.txt
python manage.py migrate && python manage.py seed_catalog
uvicorn project.asgi:application          # or any WSGI server with project.wsgi
```

Or `docker compose up --build` from this directory. For the OpenSearch backend, run
`SHOP_BACKEND=opensearch docker compose --profile opensearch up --build`.

`GET /.well-known/ucp` returns the business profile. `POST /ucp/mcp` serves `search_catalog`. Only
the demo platform `https://platform.example/profile.json` is accepted (`StaticProfileResolver`).

## Search rules

- Only published products, in the presentment currency: `context.currency` if it is EUR or USD,
  otherwise EUR.
- `filters.categories` matches any listed category slug (`taxonomy: "merchant"`). `filters.price` is in
  minor units. For an unsupported currency the price filter is ignored, with a `price_filter_ignored`
  warning.
- Merchant filter extensions (via `additionalProperties`, not UCP fields): `color`, `size`, `in_stock`.
  Unknown filters are rejected with `-32602`.
- A product matches only if one variant satisfies every variant constraint, so black 42 plus blue 44 never
  matches "black 44". Only matching variants are returned, cheapest first.
- Each query token must appear in the name, brand or description, compared after Unicode case folding.
  Results are ordered by the number of tokens in the name, then by id. Keyset cursors use
  `CursorCodec`.

## Tests

`pytest` here, using its own settings. The tests cover:

- **Oracle:** 54 reproducible tasks, sent through the real MCP SDK client over ASGI and compared, across
  every page, with an independent pure-Python oracle built from the generator rows.
- **Search behaviour:** same-variant filtering, rejection of unsupported filters, and a constant query count
  (no N+1).
- **Serving:** the WSGI handler and discovery.
- **OpenSearch** (`tests/test_opensearch.py`, needs `OPENSEARCH_URL`): the same 54 tasks against the
  OpenSearch backend. Browse-only tasks must equal the oracle exactly; text queries use BM25 token matching,
  so they must be a subset of the oracle's results, with identical variants.

## Benchmark (`python bench.py`)

These are in-process measurements on one machine (Apple Silicon laptop, Python 3.14, SQLite, 200
requests per row), produced by `bench.py`. There is no network and no real server, and the profile cache is
warm because the resolver is static.

- **direct** calls the merchant `_search` directly.
- **ucp** is the full MCP request through Django ASGI.

Overhead at concurrency 1, UCP minus direct:

| Page size | Full validation, p50 / p95 | Without response validation, p50 / p95 |
|---|---|---|
| 10 | +9.4 / +9.5 ms | +4.5 / +4.6 ms |
| 20 | +14.7 / +15.0 ms | +5.1 / +5.2 ms |
| 50 | +32.2 / +46.4 ms | +7.7 / +22.3 ms |

`05-testing.md` targets a p50 of at most 5 ms and a p95 of at most 15 ms. With response validation on (the
default) they are not met. Without it they are met only for small pages.

- **Validation cost.** JSON Schema validation of the response is about 85% of the overhead, so it grows
  with page size. `CatalogSearchToolset(validate_responses=False)` skips it. Plain-JSON serialization is
  still enforced.
- **Throughput.** It does not grow with concurrency in this setup: one process runs everything, and
  Django runs sync ORM hooks on a single thread. Use several worker processes in production.
- **Not measured:** a cold profile fetch over HTTPS, and a real server over a network.
