from django.urls import include, path

from .test_server import internal_view, public, secure

urlpatterns = [
    path("", include(public.urls)),
    path("secure/", include(secure.urls)),
    path("internal/mcp", internal_view),  # an unrelated, internal MCP endpoint in the same project
]
