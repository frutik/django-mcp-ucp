"""`DJANGO_MCP_UCP` settings. Keys are added together with the feature that reads them."""

from django.conf import settings

DEFAULTS = {
    "VERSION": "2026-08-25",
}


def ucp_settings():
    return {**DEFAULTS, **getattr(settings, "DJANGO_MCP_UCP", {})}
