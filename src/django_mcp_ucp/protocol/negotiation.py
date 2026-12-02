"""Authority binding and capability negotiation (overview/index.md, v2026-08-25)."""

import ipaddress
import re
from urllib.parse import urlsplit

from .errors import UCPTransportError

_UNSAFE_URL_CHARS = re.compile(r"[\s\\]")  # urlsplit is not a WHATWG parser: refuse what they parse differently


def authority_bound(name, schema_url):
    """Namespace authority binding: the reversed `schema` host must equal `name` or be a label-aligned prefix."""
    if not isinstance(schema_url, str) or _UNSAFE_URL_CHARS.search(schema_url):
        return False
    try:
        parts = urlsplit(schema_url)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError on an invalid port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username is not None or parts.password is not None or not host:
        return False
    host = host.rstrip(".")
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return False
    labels = host.split(".")
    # WHATWG reads a host whose last label is numeric as IPv4 (e.g. 0x7f.1): not a registered domain.
    if len(labels) < 2 or "" in labels or re.fullmatch(r"(0x[0-9a-f]*|\d+)", labels[-1]):
        return False
    prefix = ".".join(reversed(labels))
    return name == prefix or name.startswith(prefix + ".")


def negotiate(registry, platform_profile):
    """Active capabilities for a validated platform profile.

    Raises UCPTransportError("version_unsupported") when the platform's protocol version is not ours (no
    `supported_versions` are published). Returns {name: CapabilityDefinition}; empty means
    `capabilities_incompatible`, a business outcome the caller reports.
    """
    platform = platform_profile["ucp"]
    if platform["version"] != registry.protocol_version:
        raise UCPTransportError(
            "version_unsupported",
            f"Protocol version {platform['version']} is not supported. "
            f"This business supports version {registry.protocol_version}.",
        )
    offered = platform.get("capabilities") or {}
    active = {}
    # shortcut: our capabilities declare no `extends`, so orphan pruning (algorithm steps 3-4) is a no-op;
    # implement it when the first extension capability is registered.
    for name, capability in registry.capabilities.items():
        versions = {
            entry.get("version")
            for entry in offered.get(name, [])
            if authority_bound(name, entry.get("schema"))  # business SHOULD exclude unbound platform entities
        }
        if capability.version in versions:  # exact equality; we offer one version, so it is also the highest
            active[name] = capability
    return active
