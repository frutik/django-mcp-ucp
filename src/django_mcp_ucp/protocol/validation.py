"""Local, pinned UCP schema store. No schema is ever fetched over the network.

Every official file is registered under `https://ucp.dev/<path>`: that is the `$id` of each file under
`schemas/` (checked by tests), so the official relative `$ref`s resolve locally. The OpenRPC document has no
`$id`; registering it at its repository path makes its `../../schemas/...` references resolve the same way.
That URI is internal only and never published.

JSON Schema 2020-12 treats `format` as an annotation, and so does this store: `"format": "uri"` is not
asserted here. Callers that need a URL to be safe (profile fetching) check it themselves.
"""

import json
from functools import cache, cached_property
from pathlib import Path
from urllib.parse import urldefrag, urljoin

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"
BASE_URI = "https://ucp.dev/"
OPENRPC_URI = BASE_URI + "services/shopping/mcp.openrpc.json"


def _no_remote(uri):
    raise NoSuchResource(ref=uri)


def _refs(node):
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield node["$ref"]
        for value in node.values():
            yield from _refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _refs(value)


class SchemaStore:
    def __init__(self, version):
        self.version = version
        self.root = SCHEMAS_DIR / f"v{version.replace('-', '_')}"
        manifest = self.root / "manifest.json"
        if not manifest.is_file():
            raise LookupError(f"No pinned UCP schemas for version {version!r}")
        self.manifest = json.loads(manifest.read_text())

    @cached_property
    def registry(self):
        resources = []
        for relative in self.manifest["files"]:
            if relative.endswith(".json"):
                contents = json.loads((self.root / "official" / relative).read_text())
                resources.append((BASE_URI + relative, Resource.from_contents(contents, DRAFT202012)))
        return Registry(retrieve=_no_remote).with_resources(resources).crawl()

    @cache  # noqa: B019 - stores live for the process, one per pinned version
    def validator(self, ref):
        """Validator for an absolute reference such as `https://ucp.dev/schemas/shopping/catalog_search.json#/$defs/search_request`."""
        return Draft202012Validator({"$ref": ref}, registry=self.registry)

    def bundle(self, schema):
        """`schema` made self-contained: a JSON Schema 2020-12 compound document (spec section 9.3, "bundling").

        `schema` uses absolute references such as `https://ucp.dev/schemas/...#/$defs/x`. Every official resource
        they reach is embedded unchanged under `$defs`, keeping its `$id`, so the official relative `$ref`s
        (recursive ones included) resolve inside the document. MCP clients validate with an empty registry, so a
        published tool schema must not depend on anything outside itself.
        """
        found, pending = {}, [urldefrag(r).url for r in _refs(schema)]
        while pending:
            uri = pending.pop()
            if uri not in found:
                found[uri] = self.registry.contents(uri)
                pending.extend(urldefrag(urljoin(uri, r)).url for r in _refs(found[uri]))
        defs = {uri.removeprefix(BASE_URI): contents for uri, contents in sorted(found.items())}
        return {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema, "$defs": defs}

    def openrpc_method(self, name):
        document = self.registry.contents(OPENRPC_URI)
        return next(m for m in document["methods"] if m["name"] == name), document["components"]["schemas"]


@cache
def schema_store(version):
    return SchemaStore(version)
