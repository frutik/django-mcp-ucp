from django.urls import path

from django_mcp_ucp.transport import mcp_view

from .wire_server import server

urlpatterns = [
    path("ucp/mcp", mcp_view(server)),
    path(
        "secure/mcp",
        mcp_view(server, authenticate=lambda r: "agent" if r.headers.get("Authorization") == "Bearer ok" else None),
    ),
]
