import json
from types import SimpleNamespace

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings

from django_mcp_ucp.catalog.search import search_capability
from django_mcp_ucp.protocol.validation import schema_store
from django_mcp_ucp.server import UCPServer

VERSION = "2026-08-25"
SEARCH = SimpleNamespace(capability=search_capability(VERSION), tools={"search_catalog": None})
server = UCPServer(name="shop", public_base_url="https://shop.example", toolsets=[SEARCH])

# Django's default `startproject` stack: discovery must survive it unchanged.
DEFAULT_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
pytestmark = pytest.mark.urls("tests.discovery_urls")


def test_profile_is_the_official_business_shape():
    assert server.profile == {
        "ucp": {
            "version": VERSION,
            "services": {
                "dev.ucp.shopping": [
                    {
                        "version": VERSION,
                        "spec": "https://ucp.dev/2026-08-25/specification/overview/",
                        "transport": "mcp",
                        "schema": "https://ucp.dev/2026-08-25/services/shopping/mcp.openrpc.json",
                        "endpoint": "https://shop.example/ucp/mcp",
                    }
                ]
            },
            "capabilities": {
                "dev.ucp.shopping.catalog.search": [
                    {
                        "version": VERSION,
                        "spec": "https://ucp.dev/2026-08-25/specification/shopping/catalog/search",
                        "schema": "https://ucp.dev/2026-08-25/schemas/shopping/catalog_search.json",
                    }
                ]
            },
            "payment_handlers": {},
        }
    }
    validator = schema_store(VERSION).validator("https://ucp.dev/schemas/profile.json#/$defs/business_schema")
    assert list(validator.iter_errors(server.profile)) == []


def test_no_capabilities_are_advertised_without_toolsets():
    assert UCPServer(name="empty", public_base_url="https://shop.example").profile["ucp"]["capabilities"] == {}


@pytest.mark.parametrize("middleware", [[], DEFAULT_MIDDLEWARE])
def test_discovery_view_headers_and_conditional_get(middleware):
    with override_settings(MIDDLEWARE=middleware):
        response = Client().get("/.well-known/ucp")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"
        assert response["Cache-Control"] == "public, max-age=300"
        assert "Vary" not in response or "Cookie" not in response["Vary"]
        assert json.loads(response.content) == server.profile
        etag = response["ETag"]
        assert Client().get("/.well-known/ucp", headers={"If-None-Match": etag}).status_code == 304
        assert Client().post("/.well-known/ucp").status_code == 405
        assert Client().get("/.well-known/ucp/").status_code == 404  # no redirect, no alternate path


def test_profile_bytes_are_deterministic_across_instances():
    other = UCPServer(name="shop", public_base_url="https://shop.example", toolsets=[SEARCH])
    assert other.profile_bytes == server.profile_bytes and other.profile_etag == server.profile_etag


@pytest.mark.parametrize(
    "kwargs",
    [
        {"public_base_url": "http://shop.example"},
        {"public_base_url": "https://shop.example/"},
        {"public_base_url": "https://user:pw@shop.example"},
        {"public_base_url": "https://shop.example?x=1"},
        {"mcp_path": "ucp/mcp"},
        {"mcp_path": "/ucp/mcp/"},
        {"discovery_max_age": 59},
        {"version": "2026-01-11"},
        {"toolsets": [SimpleNamespace(capability=search_capability(VERSION), tools={})]},
        {"authenticate": lambda request: "x"},  # Identity Binding hook missing
    ],
)
def test_invalid_configuration_is_refused(kwargs):
    with pytest.raises(ImproperlyConfigured):
        UCPServer(**{"name": "x", "public_base_url": "https://shop.example", **kwargs})
