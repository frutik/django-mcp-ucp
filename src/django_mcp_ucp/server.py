"""UCPServer: one business endpoint — its discovery profile, capability registry and MCP view."""

import hashlib
import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.urls import path
from django.views.decorators.http import etag, require_safe
from mcp.server import Server
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, ListToolsResult, TextContent

from .protocol.errors import FORBIDDEN, UCPTransportError, error_result
from .protocol.negotiation import negotiate
from .protocol.profiles import StaticProfileResolver, profile_url_from_meta
from .protocol.registry import CapabilityRegistry, ConfigurationError
from .protocol.validation import schema_store
from .settings import ucp_settings
from .transport import current_request, mcp_view

SHOPPING_SERVICE = "dev.ucp.shopping"
DISCOVERY_PATH = ".well-known/ucp"
MIN_DISCOVERY_MAX_AGE = 60  # overview "Hosting": public, max-age of at least 60 seconds


@dataclass(frozen=True)
class UCPRequestContext:
    """Immutable per-call context handed to toolsets. Never stored in globals."""

    version: str
    capabilities: Any  # read-only {name: CapabilityDefinition} negotiated AND relevant to this operation
    profile_url: str
    principal: Any
    request: Any


def result(payload):
    """A tool result: UCP payload in structuredContent plus its JSON in content[] (MCP binding).

    Serialized once, strictly (no NaN, no non-JSON types), and structuredContent is parsed back from that text,
    so both outputs are the same JSON. Raises TypeError/ValueError for a payload that is not plain JSON.
    """
    text = json.dumps(payload, allow_nan=False)
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=json.loads(text))


def _check_public_base_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ImproperlyConfigured(f"public_base_url must be an https URL without credentials, got {url!r}")
    if parts.query or parts.fragment or url.endswith("/"):
        raise ImproperlyConfigured(f"public_base_url must have no query, fragment or trailing slash, got {url!r}")


class UCPServer:
    def __init__(
        self,
        *,
        name,
        public_base_url,
        mcp_path="/ucp/mcp",
        version=None,
        toolsets=(),
        profile_resolver=None,
        authenticate=None,
        authorize_profile=None,
        discovery_max_age=300,
    ):
        """
        :param toolsets: objects with `capability` (CapabilityDefinition), `tools` ({name: mcp_types.Tool}) and
            `async call(name, arguments, context) -> CallToolResult`. The registry is fixed here.
        :param profile_resolver: resolves platform profile URLs. Default: no platform is recognized.
        :param authenticate: `authenticate(request)` -> principal or None (HTTP 401). None: public endpoint.
        :param authorize_profile: `authorize_profile(principal, profile_url)` -> bool, required with
            `authenticate` (spec Identity Binding: the principal must be allowed to act for the claimed profile).
        """
        _check_public_base_url(public_base_url)
        if not mcp_path.startswith("/") or mcp_path.endswith("/") or mcp_path == f"/{DISCOVERY_PATH}":
            raise ImproperlyConfigured(f"mcp_path must start with '/' and have no trailing slash, got {mcp_path!r}")
        if discovery_max_age < MIN_DISCOVERY_MAX_AGE:
            raise ImproperlyConfigured(f"discovery_max_age must be at least {MIN_DISCOVERY_MAX_AGE} seconds")
        self.name = name
        self.version = version or ucp_settings()["VERSION"]
        self.public_base_url = public_base_url
        self.mcp_path = mcp_path
        self.discovery_max_age = discovery_max_age
        if authenticate is not None and authorize_profile is None:
            raise ImproperlyConfigured(
                f"UCP server {name!r}: authenticate requires authorize_profile (Identity Binding)"
            )
        self.authenticate, self.authorize_profile = authenticate, authorize_profile
        self.toolsets = {tool: toolset for toolset in toolsets for tool in toolset.tools}
        try:
            schema_store(self.version)
            self.registry = CapabilityRegistry(self.version, {t.capability: set(t.tools) for t in toolsets})
        except (LookupError, ConfigurationError) as exc:
            raise ImproperlyConfigured(f"UCP server {name!r}: {exc}") from exc
        self.profile = self._build_profile()
        self.profile_bytes = json.dumps(self.profile, sort_keys=True, separators=(",", ":")).encode()
        self.profile_etag = hashlib.sha256(self.profile_bytes).hexdigest()
        self.profile_resolver = profile_resolver or StaticProfileResolver({}, self.version)
        self.mcp_server = Server(name, on_list_tools=self._list_tools, on_call_tool=self._call_tool)
        self.mcp_view = mcp_view(self.mcp_server, authenticate=authenticate)
        self._discovery_view = self.discovery_view()

    @property
    def endpoint(self):
        return self.public_base_url + self.mcp_path

    def _build_profile(self):
        v = self.version
        profile = {
            "ucp": {
                "version": v,
                "services": {
                    SHOPPING_SERVICE: [
                        {
                            "version": v,
                            # Business-profile example in overview/index.md; catalog/mcp.md omits the slash.
                            "spec": f"https://ucp.dev/{v}/specification/overview/",
                            "transport": "mcp",
                            "schema": f"https://ucp.dev/{v}/services/shopping/mcp.openrpc.json",
                            "endpoint": self.endpoint,
                        }
                    ]
                },
                "capabilities": {
                    c.name: [{"version": c.version, "spec": c.spec, "schema": c.schema}]
                    for c in self.registry.capabilities.values()
                },
                "payment_handlers": {},
            }
        }
        validator = schema_store(v).validator("https://ucp.dev/schemas/profile.json#/$defs/business_schema")
        errors = [e.message for e in validator.iter_errors(profile)]
        if errors:
            raise ImproperlyConfigured(f"UCP server {self.name!r} would publish an invalid profile: {errors}")
        return profile

    def discovery_view(self):
        @require_safe
        @etag(lambda request: self.profile_etag)
        def view(request):
            response = HttpResponse(self.profile_bytes, content_type="application/json")
            response["Cache-Control"] = f"public, max-age={self.discovery_max_age}"
            return response

        return view

    @property
    def urls(self):
        """URL patterns to include at the site root: discovery and the MCP endpoint."""
        return [
            path(DISCOVERY_PATH, self._discovery_view, name=f"ucp-discovery-{self.name}"),
            path(self.mcp_path.lstrip("/"), self.mcp_view, name=f"ucp-mcp-{self.name}"),
        ]

    async def _list_tools(self, ctx, params):
        return ListToolsResult(tools=[t.tools[name] for name, t in self.toolsets.items()])

    async def _call_tool(self, ctx, params):
        toolset = self.toolsets.get(params.name)
        if toolset is None:
            raise MCPError(code=INVALID_PARAMS, message=f"Unknown tool: {params.name}")
        arguments = params.arguments or {}
        request = current_request.get()
        principal = getattr(request, "ucp_principal", None)
        try:
            profile_url = profile_url_from_meta(self.version, arguments.get("meta"))
            if self.authorize_profile is not None and not await sync_to_async(self.authorize_profile)(
                principal, profile_url
            ):
                raise MCPError(code=FORBIDDEN[0], message=FORBIDDEN[1])
            # Network I/O: not thread-sensitive, so slow fetches never queue behind ORM work.
            platform = await sync_to_async(self.profile_resolver.resolve, thread_sensitive=False)(profile_url)
            active = negotiate(self.registry, platform)
        except UCPTransportError as exc:
            raise exc.to_mcp_error() from None
        capability = self.registry.tools[params.name]
        if capability.name not in active:
            return result(
                error_result(
                    self.version,
                    "capabilities_incompatible",
                    "No compatible capabilities in the intersection",
                    self.public_base_url,
                )
            )
        context = UCPRequestContext(
            version=self.version,
            capabilities=MappingProxyType({capability.name: capability}),  # only what this operation uses
            profile_url=profile_url,
            principal=principal,
            request=request,
        )
        return await toolset.call(params.name, arguments, context)
