import dataclasses

import pytest
from django.core.checks import run_checks
from django.test import override_settings

from django_mcp_ucp.catalog.search import search_capability
from django_mcp_ucp.protocol.registry import CapabilityRegistry, ConfigurationError

VERSION = "2026-08-25"


def test_search_capability_matches_pinned_release():
    capability = search_capability(VERSION)
    assert capability.name == "dev.ucp.shopping.catalog.search"
    assert capability.spec == "https://ucp.dev/2026-08-25/specification/shopping/catalog/search"
    assert capability.schema == "https://ucp.dev/2026-08-25/schemas/shopping/catalog_search.json"
    assert capability.tools == ("search_catalog",)


def test_registry_is_immutable_and_maps_tools():
    capability = search_capability(VERSION)
    registry = CapabilityRegistry(VERSION, {capability: {"search_catalog"}})
    assert registry.tools["search_catalog"] is capability
    with pytest.raises(TypeError):
        registry.capabilities["x"] = capability


def test_registry_rejects_incomplete_duplicate_and_mismatched():
    capability = search_capability(VERSION)
    with pytest.raises(ConfigurationError, match="incomplete"):
        CapabilityRegistry(VERSION, {capability: set()})
    twin = dataclasses.replace(capability, spec="other")  # same name, distinct definition
    with pytest.raises(ConfigurationError, match="Duplicate"):
        CapabilityRegistry(VERSION, {capability: {"search_catalog"}, twin: {"search_catalog"}})
    with pytest.raises(ConfigurationError, match="does not match"):
        CapabilityRegistry("2026-04-08", {capability: {"search_catalog"}})
    other = dataclasses.replace(capability, name="com.example.other")
    with pytest.raises(ConfigurationError, match="claimed by"):
        CapabilityRegistry(VERSION, {capability: {"search_catalog"}, other: {"search_catalog"}})


def ids():
    return [message.id for message in run_checks()]


def test_checks_pass_by_default():
    assert ids() == []


@override_settings(DJANGO_MCP_UCP={"VERSOIN": VERSION})
def test_check_rejects_unknown_setting():
    assert ids() == ["django_mcp_ucp.E001"]


@override_settings(DJANGO_MCP_UCP={"VERSION": "2026-01-11"})
def test_check_rejects_unsupported_version():
    assert ids() == ["django_mcp_ucp.E002"]


def test_check_detects_modified_schema():
    from django_mcp_ucp.protocol.validation import schema_store

    store = schema_store(VERSION)
    target = store.root / "official/schemas/ucp.json"
    original = target.read_bytes()
    target.write_bytes(original + b" ")
    try:
        assert ids() == ["django_mcp_ucp.E003"]
    finally:
        target.write_bytes(original)
