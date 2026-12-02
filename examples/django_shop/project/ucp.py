"""The UCP endpoint of the example shop."""

import os

from shop.catalog import PUBLIC_URL, ShopCatalog

from django_mcp_ucp.protocol.profiles import StaticProfileResolver
from django_mcp_ucp.server import UCPServer

VERSION = "2026-08-25"
DEMO_PLATFORM_URL = "https://platform.example/profile.json"
# A pre-approved demo platform. Production: HttpProfileResolver with an allow-list, wrapped in CachedProfileResolver.
DEMO_PLATFORM = {
    "ucp": {
        "version": VERSION,
        "services": {
            "dev.ucp.shopping": [
                {
                    "version": VERSION,
                    "spec": f"https://ucp.dev/{VERSION}/specification/overview/",
                    "transport": "mcp",
                    "schema": f"https://ucp.dev/{VERSION}/services/shopping/mcp.openrpc.json",
                }
            ]
        },
        "capabilities": {
            "dev.ucp.shopping.catalog.search": [
                {
                    "version": VERSION,
                    "spec": f"https://ucp.dev/{VERSION}/specification/shopping/catalog/search",
                    "schema": f"https://ucp.dev/{VERSION}/schemas/shopping/catalog_search.json",
                }
            ]
        },
        "payment_handlers": {},
    }
}


def backend():
    """SHOP_BACKEND=opensearch switches the merchant search; the protocol side is identical."""
    if os.environ.get("SHOP_BACKEND") == "opensearch":
        from shop.opensearch import OpenSearchCatalog

        return OpenSearchCatalog(VERSION, max_limit=50)
    return ShopCatalog(VERSION, max_limit=50)


commerce = UCPServer(
    name="example-shop",
    public_base_url=os.environ.get("SHOP_PUBLIC_URL", PUBLIC_URL),
    toolsets=[backend()],
    profile_resolver=StaticProfileResolver({DEMO_PLATFORM_URL: DEMO_PLATFORM}, VERSION),
)
