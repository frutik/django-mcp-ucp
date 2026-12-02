"""In-process benchmark: direct merchant search vs the same search through UCP over ASGI.

Usage: python bench.py [--requests 200]. Seeds a throwaway SQLite catalog first. Results are for this
machine and this process only: no network, no real server, the static (warm) profile resolver.
"""

import argparse
import asyncio
import json
import os
import tempfile
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")
os.environ.setdefault("SHOP_DB", os.path.join(tempfile.mkdtemp(), "bench.sqlite3"))

import django  # noqa: E402

django.setup()

import httpx2  # noqa: E402
from asgiref.sync import sync_to_async  # noqa: E402
from django.core.asgi import get_asgi_application  # noqa: E402
from django.core.management import call_command  # noqa: E402
from project.ucp import DEMO_PLATFORM_URL, VERSION, commerce  # noqa: E402
from shop.catalog import ShopCatalog  # noqa: E402

from django_mcp_ucp.server import UCPRequestContext  # noqa: E402

CATALOG = {"query": "boot", "filters": {"in_stock": True}}
HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2026-07-28",
    "MCP-Method": "tools/call",
    "MCP-Name": "search_catalog",
    "Content-Type": "application/json",
}
MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "bench", "version": "0"},
}


def percentiles(samples):
    ordered = sorted(samples)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000  # noqa: E731
    return {"p50": round(pick(0.50), 2), "p95": round(pick(0.95), 2), "p99": round(pick(0.99), 2)}


async def timed(fn, requests, concurrency):
    samples, errors = [], 0
    semaphore = asyncio.Semaphore(concurrency)

    async def one():
        nonlocal errors
        async with semaphore:
            start = time.perf_counter()
            ok = await fn()
            samples.append(time.perf_counter() - start)
            errors += not ok

    started = time.perf_counter()
    await asyncio.gather(*(one() for _ in range(requests)))
    elapsed = time.perf_counter() - started
    return {**percentiles(samples), "rps": round(requests / elapsed, 1), "errors": errors}


async def main(requests):
    toolset = ShopCatalog(VERSION)
    context = UCPRequestContext(VERSION, {}, DEMO_PLATFORM_URL, None, None)
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=get_asgi_application()), base_url="https://testserver")
    rows = []
    async with http:
        for limit in (10, 20, 50):
            catalog = {**CATALOG, "pagination": {"limit": limit}}
            body = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "search_catalog",
                        "arguments": {"meta": {"ucp-agent": {"profile": DEMO_PLATFORM_URL}}, "catalog": catalog},
                        "_meta": MODERN,
                    },
                }
            )

            async def direct(catalog=catalog, limit=limit):
                page = await sync_to_async(toolset._search)(catalog, context)
                return len(page.products) == limit

            async def ucp(body=body, limit=limit):
                response = await http.post("/ucp/mcp", content=body, headers=HEADERS)
                content = response.json()["result"]["structuredContent"]
                return response.status_code == 200 and len(content["products"]) == limit

            await direct(), await ucp()  # warm up
            for concurrency in (1, 10, 50):
                rows.append(
                    {
                        "limit": limit,
                        "concurrency": concurrency,
                        "path": "direct",
                        **await timed(direct, requests, concurrency),
                    }
                )
                rows.append(
                    {
                        "limit": limit,
                        "concurrency": concurrency,
                        "path": "ucp",
                        **await timed(ucp, requests, concurrency),
                    }
                )
                served = commerce.toolsets["search_catalog"]
                served.validate_responses = False
                rows.append(
                    {
                        "limit": limit,
                        "concurrency": concurrency,
                        "path": "ucp, no response validation",
                        **await timed(ucp, requests, concurrency),
                    }
                )
                served.validate_responses = True
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=200)
    args = parser.parse_args()
    call_command("migrate", verbosity=0)
    call_command("seed_catalog")
    rows = asyncio.run(main(args.requests))
    print("| limit | conc | path | p50 ms | p95 ms | p99 ms | req/s | errors |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        keys = ("limit", "concurrency", "path", "p50", "p95", "p99", "rps", "errors")
        print("| " + " | ".join(str(r[k]) for k in keys) + " |")
    by = {(r["limit"], r["concurrency"], r["path"]): r for r in rows}
    print("\nUCP overhead at concurrency 1 (ucp minus direct):")
    for limit in (10, 20, 50):
        d, u, f = by[(limit, 1, "direct")], by[(limit, 1, "ucp")], by[(limit, 1, "ucp, no response validation")]
        print(
            f"limit {limit} without response validation: p50 +{round(f['p50'] - d['p50'], 2)} ms, "
            f"p95 +{round(f['p95'] - d['p95'], 2)} ms"
        )
        print(f"limit {limit}: p50 +{round(u['p50'] - d['p50'], 2)} ms, p95 +{round(u['p95'] - d['p95'], 2)} ms")
