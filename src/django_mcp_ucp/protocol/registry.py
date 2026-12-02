"""Per-server capability registry: immutable once built."""

import json
from dataclasses import dataclass
from types import MappingProxyType

from .validation import schema_store


@dataclass(frozen=True)
class CapabilityDefinition:
    name: str
    version: str
    spec: str
    schema: str
    tools: tuple[str, ...]


def official_capability(version, schema_path, spec_path, tools):
    """A `dev.ucp.*` capability as the pinned release defines it: the name comes from the schema's `name`,
    the version is the release date (UCP-authored entries declare version D in release D), and the
    spec/schema URLs follow the profile example in catalog/mcp.md."""
    store = schema_store(version)
    name = json.loads((store.root / "official/schemas" / schema_path).read_text())["name"]
    return CapabilityDefinition(
        name=name,
        version=version,
        spec=f"https://ucp.dev/{version}/specification/{spec_path}",
        schema=f"https://ucp.dev/{version}/schemas/{schema_path}",
        tools=tuple(tools),
    )


class ConfigurationError(ValueError):
    pass


class CapabilityRegistry:
    def __init__(self, protocol_version, implementations):
        """`implementations` maps each CapabilityDefinition to the tool names actually implemented for it."""
        capabilities, tools = {}, {}
        for capability, implemented in implementations.items():
            if capability.version != protocol_version:
                raise ConfigurationError(
                    f"{capability.name} {capability.version} does not match protocol version {protocol_version}"
                )
            if capability.name in capabilities:
                raise ConfigurationError(f"Duplicate capability {capability.name}")
            missing = sorted(set(capability.tools) - set(implemented))
            if missing:
                raise ConfigurationError(f"{capability.name} is incomplete: missing tool(s) {', '.join(missing)}")
            for tool in capability.tools:
                if tool in tools:
                    raise ConfigurationError(f"Tool {tool} is claimed by {tools[tool].name} and {capability.name}")
                tools[tool] = capability
            capabilities[capability.name] = capability
        self.protocol_version = protocol_version
        self.capabilities = MappingProxyType(capabilities)
        self.tools = MappingProxyType(tools)
