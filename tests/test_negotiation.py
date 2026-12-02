import pytest

from django_mcp_ucp.catalog.search import search_capability
from django_mcp_ucp.protocol.errors import UCPTransportError, error_result, http_status_for
from django_mcp_ucp.protocol.negotiation import authority_bound, negotiate
from django_mcp_ucp.protocol.registry import CapabilityRegistry
from django_mcp_ucp.protocol.validation import schema_store

VERSION = "2026-08-25"
SEARCH = search_capability(VERSION)
REGISTRY = CapabilityRegistry(VERSION, {SEARCH: {"search_catalog"}})


@pytest.mark.parametrize(
    "name,host,accepted",
    [  # overview/index.md "Derivation algorithm" table, verbatim
        ("dev.ucp.shopping.checkout", "ucp.dev", True),
        ("dev.ucp.shopping.checkout", "shopping.ucp.dev", True),
        ("com.example.payments.installments", "example.com", True),
        ("com.example.pay", "pay.example.com", True),
        ("com.example.pay", "example.com", True),
        ("com.example.pay", "evil.example", False),
        ("dev.ucp.shopping.checkout", "evil.example", False),
        ("com.examplecorp.pay", "example.com", False),
        ("com.example.pay", "cdn.example.com", False),
    ],
)
def test_authority_binding_spec_table(name, host, accepted):
    assert authority_bound(name, f"https://{host}/schemas/x.json") is accepted


@pytest.mark.parametrize(
    "url",
    [
        "https://ucp.dev@evil.example/x.json",  # userinfo: host is evil.example
        "https://user:pw@ucp.dev/x.json",
        "http://ucp.dev/x.json",
        "https://203.0.113.10/x.json",
        "https://[::1]/x.json",
        "https://localhost/x.json",
        "https://0x7f.1/x.json",
        "https://ucp.dev\\@evil.example/x.json",
        "https://ucp.dev:99999/x.json",
        "not a url",
        None,
    ],
)
def test_authority_binding_rejects_non_domain_or_tricky_urls(url):
    assert not authority_bound("dev.ucp.shopping.catalog.search", url)


def test_authority_binding_normalizes_host():
    assert authority_bound("dev.ucp.shopping", "https://UCP.DEV./x.json")


def platform(version=VERSION, capabilities=None):
    return {"ucp": {"version": version, "services": {}, "payment_handlers": {}, "capabilities": capabilities or {}}}


def offer(version=VERSION, schema=SEARCH.schema):
    return {SEARCH.name: [{"version": version, "spec": SEARCH.spec, "schema": schema}]}


def test_negotiation_selects_mutual_capability():
    assert negotiate(REGISTRY, platform(capabilities=offer())) == {SEARCH.name: SEARCH}


def test_negotiation_excludes_other_version_and_unbound_schema():
    assert negotiate(REGISTRY, platform(capabilities=offer(version="2026-04-08"))) == {}
    assert negotiate(REGISTRY, platform(capabilities=offer(schema="https://evil.example/s.json"))) == {}
    assert negotiate(REGISTRY, platform()) == {}


def test_version_mismatch_is_a_transport_error():
    with pytest.raises(UCPTransportError) as raised:
        negotiate(REGISTRY, platform(version="2026-04-08", capabilities=offer()))
    error = raised.value.to_mcp_error().error
    assert error.code == -32001 and error.message == "Protocol version not supported"
    assert error.data["code"] == "version_unsupported"


def test_http_status_mapping():
    assert http_status_for({"code": -32001, "data": {"code": "profile_unreachable"}}) == 424
    assert http_status_for({"code": -32001, "data": {"code": "invalid_profile_url"}}) == 400
    assert http_status_for({"code": -32001, "data": {"code": "profile_malformed"}}) == 422
    assert http_status_for({"code": -32001, "data": {"code": "version_unsupported"}}) == 422
    assert http_status_for({"code": -32603}) == 500
    assert http_status_for({"code": -32602}) == 400
    assert http_status_for({"code": -32600}) is None


def test_unknown_transport_code_is_refused():
    with pytest.raises(ValueError):
        UCPTransportError("profile_not_allowed", "x")


def test_capabilities_incompatible_result_is_an_official_error_response():
    payload = error_result(
        VERSION, "capabilities_incompatible", "No compatible capabilities in the intersection", "https://shop.example"
    )
    validator = schema_store(VERSION).validator("https://ucp.dev/schemas/common/types/error_response.json")
    assert list(validator.iter_errors(payload)) == []
