"""Catalog Search (`dev.ucp.shopping.catalog.search`, tool `search_catalog`): see ADR 0008."""

import inspect
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from django.core.exceptions import ImproperlyConfigured
from jsonschema import Draft202012Validator
from mcp.shared.exceptions import MCPError
from mcp_types import INTERNAL_ERROR, INVALID_PARAMS, Tool
from referencing import Registry

from ..protocol.registry import official_capability
from ..protocol.validation import schema_store
from ..server import result
from ..settings import ucp_settings

logger = logging.getLogger(__name__)

TOOL = "search_catalog"
SEARCH_REQUEST = "https://ucp.dev/schemas/shopping/catalog_search.json#/$defs/search_request"
SEARCH_RESPONSE = "https://ucp.dev/schemas/shopping/catalog_search.json#/$defs/search_response"
ERROR_RESPONSE = "https://ucp.dev/schemas/common/types/error_response.json"
DEFAULT_LIMIT = 10  # search.md "Page Size": a default of 10 is RECOMMENDED


def search_capability(version):
    # Tool name from catalog/mcp.md "Tools" table and the OpenRPC method `search_catalog`.
    return official_capability(version, "shopping/catalog_search.json", "shopping/catalog/search", [TOOL])


class InvalidSearchRequest(MCPError):
    """Rejects a search request: JSON-RPC -32602 (HTTP 400). Merchants raise it for their own input rules."""

    def __init__(self, message):
        super().__init__(code=INVALID_PARAMS, message=message)


@dataclass(frozen=True)
class SearchPage:
    """What `_search` returns: official `search_response` members, already mapped to plain JSON values."""

    products: Sequence[Mapping]
    pagination: Mapping | None = None
    messages: Sequence[Mapping] = ()
    policies: Sequence[Mapping] = ()


def _internal_error():
    return MCPError(code=INTERNAL_ERROR, message="Internal server error")


class CatalogSearchToolset:
    """Publishes exactly one tool, `search_catalog`, with the official schemas. Subclass and implement
    `_search(request, context) -> SearchPage` (sync or async). Sync hooks run in Django's thread-sensitive
    executor, so the ORM works.

    `request` is the validated `catalog` argument with `pagination.limit` set to the effective page size.
    Products are returned in the order the hook gives them: no reranking or deduplication here.
    """

    def __init__(self, version=None, *, default_limit=DEFAULT_LIMIT, max_limit=50, validate_responses=True):
        if not 1 <= default_limit <= max_limit:
            raise ImproperlyConfigured("CatalogSearchToolset needs 1 <= default_limit <= max_limit")
        version = version or ucp_settings()["VERSION"]
        self.default_limit, self.max_limit = default_limit, max_limit
        # Response validation is most of the protocol overhead (ADR 0008); turn off only with tests that prove
        # the mapping valid. Plain-JSON serialization is always enforced.
        self.validate_responses = validate_responses
        self.capability = search_capability(version)
        store = schema_store(version)
        method, components = store.openrpc_method(TOOL)
        input_schema = store.bundle(
            {
                "type": "object",
                "required": ["meta", "catalog"],
                "properties": {"meta": components["meta"], "catalog": {"$ref": SEARCH_REQUEST}},
            }
        )
        # The OpenRPC result is search_response, but capabilities_incompatible must be returned as a result shaped
        # as error_response (overview "Error Handling"); clients validate every non-error result (ADR 0008).
        output_schema = store.bundle({"type": "object", "anyOf": [{"$ref": SEARCH_RESPONSE}, {"$ref": ERROR_RESPONSE}]})
        self.tools = {
            TOOL: Tool(
                name=TOOL, description=method["description"], input_schema=input_schema, output_schema=output_schema
            )
        }
        # Enforce exactly what is published, resolved the way MCP clients resolve it: inside the document only.
        self._input = Draft202012Validator(input_schema, registry=Registry())
        self._response = store.validator(SEARCH_RESPONSE)

    async def call(self, name, arguments, context):
        error = next(iter(sorted(self._input.iter_errors(arguments), key=lambda e: list(e.path))), None)
        if error is not None:
            raise InvalidSearchRequest(f"Invalid search request at {error.json_path} ({error.validator})")
        request = dict(arguments["catalog"])
        # search.md "Search Inputs": MUST contain at least one recognized input.
        if not (request.get("query") or "").strip() and not request.get("filters"):
            raise InvalidSearchRequest("A search request needs a non-empty query or filters")
        pagination = dict(request.get("pagination") or {})
        pagination["limit"] = min(pagination.get("limit", self.default_limit), self.max_limit)
        request["pagination"] = pagination

        # shortcut: no deadline on the hook (a sync hook cannot be cancelled in its thread); enforce timeouts in
        # the backend client until a cancellable design is needed.
        if inspect.iscoroutinefunction(self._search):
            page = await self._search(request, context)
        else:
            page = await sync_to_async(self._search)(request, context)
        if not isinstance(page, SearchPage):
            logger.error("%s._search returned %s, not SearchPage", type(self).__name__, type(page).__name__)
            raise _internal_error()

        payload = {
            "ucp": {
                "version": context.version,
                "capabilities": {n: [{"version": c.version}] for n, c in context.capabilities.items()},
            },
            "products": list(page.products),
        }
        if page.pagination is not None:
            payload["pagination"] = page.pagination
        for key in ("messages", "policies"):
            if getattr(page, key):
                payload[key] = list(getattr(page, key))
        try:
            response = result(payload)
        except (TypeError, ValueError) as exc:
            logger.error("search_catalog response is not plain JSON: %s", type(exc).__name__)
            raise _internal_error() from None
        if not self.validate_responses:
            return response
        error = next(iter(self._response.iter_errors(response.structured_content)), None)
        if error is not None:  # log where, never the payload: it is merchant data
            logger.error(
                "search_catalog response violates search_response at %s (%s)", error.json_path, error.validator
            )
            raise _internal_error()
        return response

    def _search(self, request, context):
        raise NotImplementedError("Implement _search(request, context) -> SearchPage")
