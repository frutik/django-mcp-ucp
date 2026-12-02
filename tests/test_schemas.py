import hashlib
import json
from pathlib import Path

import pytest
from referencing.exceptions import Unresolvable

from django_mcp_ucp.protocol.validation import schema_store

VERSION = "2026-08-25"
SEARCH = "https://ucp.dev/schemas/shopping/catalog_search.json#/$defs/"
META = "https://ucp.dev/services/shopping/mcp.openrpc.json#/components/schemas/meta"
FIXTURES = Path(__file__).parent / "fixtures/ucp_v2026_08_25"


def errors(ref, instance):
    return list(schema_store(VERSION).validator(ref).iter_errors(instance))


def official_examples(direction):
    for example in json.loads((FIXTURES / "manifest.json").read_text())["examples"]:
        if example["direction"] == direction:
            document = json.loads((FIXTURES / example["file"]).read_text())
            extracted = document
            for key in example["extract"].removeprefix("$.").split("."):
                extracted = extracted[key]
            yield example["file"], document, extracted


def test_imported_files_match_manifest_checksums_and_nothing_else_is_present():
    store = schema_store(VERSION)
    official = store.root / "official"
    on_disk = {p.relative_to(official).as_posix() for p in official.rglob("*") if p.is_file()}
    assert on_disk == set(store.manifest["files"])
    for relative, digest in store.manifest["files"].items():
        assert hashlib.sha256((official / relative).read_bytes()).hexdigest() == digest, relative
    assert store.manifest["tag"] == "v2026-08-25"
    assert store.manifest["commit"] == "87dd4b1fcff9105d68173120897237fa784c74ef"


def test_every_schema_id_matches_its_registered_uri():
    store = schema_store(VERSION)
    for relative in store.manifest["files"]:
        if relative.startswith("schemas/"):
            assert json.loads((store.root / "official" / relative).read_text())["$id"] == "https://ucp.dev/" + relative


@pytest.mark.parametrize("name,document,catalog", list(official_examples("request")))
def test_official_request_examples_validate(name, document, catalog):
    assert errors(SEARCH + "search_request", catalog) == []
    assert errors(META, document["params"]["arguments"]["meta"]) == []


@pytest.mark.parametrize("name,document,payload", list(official_examples("response")))
def test_official_response_examples_validate(name, document, payload):
    assert errors(SEARCH + "search_response", payload) == []


def test_invalid_payloads_are_rejected():
    assert errors(SEARCH + "search_request", {"query": 5})
    assert errors(SEARCH + "search_response", {"ucp": {"version": VERSION}})  # products missing
    assert errors(META, {})  # ucp-agent required


def test_no_remote_schema_resolution():
    with pytest.raises(Unresolvable):
        errors("https://example.com/remote.json", {})


def test_unknown_version_is_refused():
    with pytest.raises(LookupError):
        schema_store("2026-01-11")


@pytest.mark.parametrize("name", [e["file"] for e in json.loads((FIXTURES / "manifest.json").read_text())["examples"]])
def test_official_examples_match_the_official_mcp_tool_call_envelope(name):
    envelope = "https://ucp.dev/schemas/transports/mcp_tool_call.json"
    assert errors(envelope, json.loads((FIXTURES / name).read_text())) == []
