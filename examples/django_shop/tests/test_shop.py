"""The example shop end to end: the real MCP SDK client against the ASGI app, checked against the oracle."""

import asyncio
import json
import random

import httpx2
import pytest
from django.core.asgi import get_asgi_application
from django.test import Client
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from project.ucp import DEMO_PLATFORM_URL
from shop.catalog import ShopCatalog
from shop.data import BRANDS, CATEGORIES, COLORS, SIZES
from shop.models import Category, Product, Variant

from django_mcp_ucp.server import UCPRequestContext

from .oracle import VARIANTS_BY_SKU, expected

pytestmark = pytest.mark.django_db(transaction=False)
META = {"ucp-agent": {"profile": DEMO_PLATFORM_URL}}


def tasks():
    """At least 50 reproducible shopping tasks with hard constraints (05-testing.md "Datasets")."""
    fixed = [
        # black waterproof hiking boots, size 44, under EUR 150
        {
            "query": "waterproof boot",
            "context": {"currency": "EUR"},
            "filters": {"categories": ["hiking-boots"], "color": "black", "size": "44", "price": {"max": 15000}},
        },
        {"filters": {"categories": ["tents", "maps"]}},  # browse, OR categories
        {"query": "STRASSE"},  # folds to "strasse", matches "Straße"
        {"query": "ünïversal", "context": {"currency": "USD"}},
        {"query": "café montaña"},
        {"query": "boot", "filters": {"in_stock": True, "price": {"min": 10000, "max": 20000}}},
        {"query": "lamp", "context": {"currency": "GBP"}, "filters": {"price": {"max": 1000}}},  # price ignored
        {"query": "no such product anywhere"},
    ]
    rng = random.Random(7)
    words = ["boot", "runner", "shell", "pack", "tent", "alpine", "trail", "classic", "tough", "lightweight"]
    generated = []
    for _ in range(46):
        catalog, filters = {}, {}
        if rng.random() < 0.8:
            catalog["query"] = " ".join(rng.sample(words + [b.lower() for b in BRANDS], rng.choice([1, 1, 2])))
        if rng.random() < 0.4:
            filters["categories"] = rng.sample(CATEGORIES, rng.choice([1, 2, 3]))
        if rng.random() < 0.4:
            filters["color"] = rng.choice(COLORS)
        if rng.random() < 0.4:
            filters["size"] = rng.choice(SIZES)
        if rng.random() < 0.3:
            filters["in_stock"] = rng.random() < 0.7
        if rng.random() < 0.4:
            low = rng.randrange(0, 20000, 500)
            filters["price"] = {"min": low, "max": low + rng.randrange(1000, 20000, 500)}
        if filters or not catalog:
            catalog["filters"] = filters or {"categories": [rng.choice(CATEGORIES)]}
        if rng.random() < 0.3:
            catalog["context"] = {"currency": rng.choice(["EUR", "USD"])}
        catalog["pagination"] = {"limit": rng.choice([3, 10, 50])}
        generated.append(catalog)
    return fixed + generated


async def walk_all(session, catalog):
    """Every page of one search, following cursors to the end."""
    pages, cursor = [], None
    while True:
        pagination = {**catalog.get("pagination", {}), **({"cursor": cursor} if cursor else {})}
        result = await session.call_tool(
            "search_catalog", {"meta": META, "catalog": {**catalog, "pagination": pagination}}
        )
        content = result.structured_content
        pages.append(content)
        info = content["pagination"]
        if not info["has_next_page"]:
            return pages
        assert info["cursor"], "has_next_page without cursor"
        cursor = info["cursor"]
        assert len(pages) < 400, "pagination does not terminate"


def run(coroutine_factory):
    async def main():
        http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=get_asgi_application()), base_url="https://testserver"
        )
        async with http, streamable_http_client("https://testserver/ucp/mcp", http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await coroutine_factory(session)

    return asyncio.run(main())


def test_at_least_50_tasks():
    assert len(tasks()) >= 50


@pytest.mark.django_db(transaction=True)
def test_every_task_matches_the_oracle_across_all_pages(seeded):
    all_tasks = tasks()

    async def everything(session):
        return [await walk_all(session, catalog) for catalog in all_tasks]

    results = run(everything)
    nonempty = 0
    for catalog, pages in zip(all_tasks, results, strict=True):
        got = [(p["title"], [v["sku"] for v in p["variants"]]) for page in pages for p in page["products"]]
        assert got == expected(catalog), catalog  # same products, order, variants; no gaps or duplicates
        nonempty += bool(got)
        for page in pages:
            for product in page["products"]:
                for variant in product["variants"]:  # hard constraints hold for every returned variant
                    row = VARIANTS_BY_SKU[variant["sku"]]
                    assert variant["price"] == {"amount": row.price_minor, "currency": row.currency}
        if (catalog.get("context") or {}).get("currency") == "GBP" and "price" in catalog.get("filters", {}):
            assert pages[0]["messages"][0]["code"] == "price_filter_ignored"
    assert nonempty >= 30  # the tasks exercise real results, not mostly empty pages


@pytest.mark.django_db(transaction=True)
def test_invalid_filters_are_rejected_not_dropped(seeded):
    async def calls(session):
        errors = []
        for filters in ({"colour": "black"}, {"size": 44}):
            try:
                await session.call_tool(
                    "search_catalog", {"meta": META, "catalog": {"query": "boot", "filters": filters}}
                )
            except MCPError as exc:
                errors.append((exc.error.code, exc.error.message))
        return errors

    assert run(calls) == [(-32602, "Unsupported filters: colour"), (-32602, "Filter size must be a str")]


def test_same_variant_constraint():
    category = Category.objects.create(slug="test-only", name="Test only")
    product = Product.objects.create(name="Zyx Split Boot", brand="T", category=category)
    Variant.objects.create(product=product, sku="Z-1", color="black", size="42", price_minor=1000, currency="EUR")
    Variant.objects.create(product=product, sku="Z-2", color="blue", size="44", price_minor=1000, currency="EUR")
    toolset = ShopCatalog("2026-08-25")
    context = UCPRequestContext("2026-08-25", {}, DEMO_PLATFORM_URL, None, None)

    def titles(filters):
        page = toolset._search({"query": "zyx", "filters": filters, "pagination": {"limit": 10}}, context)
        return [(p["title"], [v["sku"] for v in p["variants"]]) for p in page.products]

    assert titles({"color": "black", "size": "44"}) == []
    assert titles({"color": "blue", "size": "44"}) == [("Zyx Split Boot", ["Z-2"])]


@pytest.mark.parametrize("limit", [5, 25])
def test_query_count_does_not_grow_with_page_size(limit, django_assert_num_queries):
    toolset = ShopCatalog("2026-08-25")
    context = UCPRequestContext("2026-08-25", {}, DEMO_PLATFORM_URL, None, None)
    with django_assert_num_queries(2):  # products page + one variant prefetch
        page = toolset._search({"filters": {"categories": CATEGORIES}, "pagination": {"limit": limit}}, context)
    assert len(page.products) == limit


def test_wsgi_handler_serves_the_same_search():
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "search_catalog",
            "arguments": {"meta": META, "catalog": {"query": "boot", "pagination": {"limit": 3}}},
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"},
            },
        },
    }
    response = Client().post(
        "/ucp/mcp",
        json.dumps(body),
        content_type="application/json",
        headers={
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2026-07-28",
            "MCP-Method": "tools/call",
            "MCP-Name": "search_catalog",
        },
    )
    assert response.status_code == 200
    titles = [p["title"] for p in json.loads(response.content)["result"]["structuredContent"]["products"]]
    assert titles == [name for name, _ in expected({"query": "boot"})][:3]


def test_discovery_advertises_search_only():
    profile = json.loads(Client().get("/.well-known/ucp").content)
    assert list(profile["ucp"]["capabilities"]) == ["dev.ucp.shopping.catalog.search"]
