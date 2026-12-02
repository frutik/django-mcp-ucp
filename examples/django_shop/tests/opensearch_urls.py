from django.urls import include, path
from project.ucp import DEMO_PLATFORM, DEMO_PLATFORM_URL, VERSION
from shop.opensearch import OpenSearchCatalog

from django_mcp_ucp.protocol.profiles import StaticProfileResolver
from django_mcp_ucp.server import UCPServer

TEST_INDEX = "shop-products-test"
server = UCPServer(
    name="example-shop-opensearch",
    public_base_url="https://shop.example",
    toolsets=[OpenSearchCatalog(VERSION, index=TEST_INDEX, max_limit=50)],
    profile_resolver=StaticProfileResolver({DEMO_PLATFORM_URL: DEMO_PLATFORM}, VERSION),
)
urlpatterns = [path("", include(server.urls))]
