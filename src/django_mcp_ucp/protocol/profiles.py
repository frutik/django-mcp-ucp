"""Platform profile resolution (overview/index.md "Profile Requirements" > "Fetching", v2026-08-25).

Resolvers return a validated platform profile or raise UCPTransportError with one of the spec's codes.
Profile URLs and bodies come from untrusted clients: see ADR 0007 for the SSRF controls.
"""

import hashlib
import http.client
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
from urllib.parse import urlsplit

from django.core.cache import caches
from django.core.exceptions import ImproperlyConfigured

from .errors import UCPTransportError
from .validation import schema_store

logger = logging.getLogger(__name__)

PLATFORM_SCHEMA = "https://ucp.dev/schemas/profile.json#/$defs/platform_schema"
META_SCHEMA = "https://ucp.dev/services/shopping/mcp.openrpc.json#/components/schemas/meta"
MIN_MAX_BYTES = 128 * 1024  # spec: SHOULD set the body bound no lower than 128 KiB
MIN_CACHE_TTL = 60  # spec: SHOULD cache with a minimum TTL floor of 60 seconds


def profile_url_from_meta(version, meta):
    """`meta["ucp-agent"]["profile"]`, or invalid_profile_url when missing or malformed (C008)."""
    if not isinstance(meta, dict) or list(schema_store(version).validator(META_SCHEMA).iter_errors(meta)):
        raise UCPTransportError("invalid_profile_url", "meta.ucp-agent.profile is missing or malformed")
    return meta["ucp-agent"]["profile"]


def validate_platform_profile(version, profile):
    """Full validation for our protocol version. A profile for another version only needs `ucp.version`, so that
    negotiation can answer version_unsupported instead of profile_malformed."""
    if not isinstance(profile, dict) or not isinstance((profile.get("ucp") or {}).get("version"), str):
        raise UCPTransportError("profile_malformed", "Platform profile has no ucp.version")
    if profile["ucp"]["version"] == version:
        errors = list(schema_store(version).validator(PLATFORM_SCHEMA).iter_errors(profile))
        if errors:
            raise UCPTransportError("profile_malformed", "Platform profile violates the UCP platform schema")
    return profile


class StaticProfileResolver:
    """Pre-approved platforms (spec: businesses SHOULD keep such a registry). Unknown URLs are refused."""

    def __init__(self, profiles, version):
        self.version = version
        try:
            self.profiles = {url: validate_platform_profile(version, p) for url, p in dict(profiles).items()}
        except UCPTransportError as exc:
            raise ImproperlyConfigured(f"Static platform profile is invalid: {exc}") from exc

    def resolve(self, url):
        try:
            return self.profiles[url]
        except KeyError:
            raise UCPTransportError("invalid_profile_url", "Platform profile URL is not recognized") from None


def _is_public(address, allow_loopback):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:  # e.g. a scoped IPv6 sockaddr we do not expect
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return allow_loopback
    # Predicates differ slightly across Python versions; any one of them is enough to refuse.
    return ip.is_global and not (
        ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_link_local or ip.is_private
    )


class HttpProfileResolver:
    """Fetch platform profiles over HTTPS with SSRF controls:

    - https only, no userinfo, host must be allow-listed unless `allow_any_public_host`;
    - one DNS lookup; every resolved address must be public (RFC 6890 special-use refused), and the TLS
      connection goes to the address that was checked, so DNS rebinding cannot redirect it;
    - no redirects, wall-clock deadline, body size bound, certificate and hostname verified.
    """

    def __init__(
        self,
        version,
        *,
        allowed_hosts=(),
        allow_any_public_host=False,
        timeout=3.0,
        max_bytes=256 * 1024,
        allow_loopback=False,
        ssl_context=None,
        getaddrinfo=socket.getaddrinfo,
    ):
        if max_bytes < MIN_MAX_BYTES:
            raise ImproperlyConfigured(f"max_bytes must be at least {MIN_MAX_BYTES}")
        self.version = version
        self.allowed_hosts = {h.lower().rstrip(".") for h in allowed_hosts}
        self.allow_any_public_host = allow_any_public_host
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.allow_loopback = allow_loopback  # spec exception: local development only
        self.ssl_context = ssl_context or ssl.create_default_context()
        self.getaddrinfo = getaddrinfo

    def resolve(self, url):
        host, port, target = self._check_url(url)
        deadline = time.monotonic() + self.timeout
        address = self._resolve_address(host, port)
        body = self._fetch(host, port, target, address, deadline)
        try:
            profile = json.loads(body)
        except (ValueError, RecursionError):
            raise UCPTransportError("profile_malformed", "Platform profile is not valid JSON") from None
        return validate_platform_profile(self.version, profile)

    def _check_url(self, url):
        refused = UCPTransportError("invalid_profile_url", "Platform profile URL is not accepted")
        if not isinstance(url, str) or re.search(r"[\s\\]", url):
            raise refused
        try:
            parts = urlsplit(url)
            port = parts.port or 443
            host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        except (ValueError, UnicodeError):
            raise refused from None
        if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None:
            raise refused
        if not (self.allow_any_public_host or host in self.allowed_hosts):
            raise refused
        return host, port, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")

    def _resolve_address(self, host, port):
        # shortcut: DNS is outside the wall-clock deadline (getaddrinfo has no timeout); a hung resolver holds a
        # worker thread until the OS gives up. Use an async resolver if that matters.
        try:
            infos = self.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise UCPTransportError("invalid_profile_url", "Platform profile host does not resolve") from None
        addresses = [info[4][0] for info in infos]
        if not addresses or not all(_is_public(a, self.allow_loopback) for a in addresses):
            raise UCPTransportError("invalid_profile_url", "Platform profile host resolves to a refused address")
        return addresses[0]

    def _fetch(self, host, port, target, address, deadline):
        def remaining():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            return left

        # HTTPS class only for default_port 443 (bare Host header); connect() never runs because sock is preset.
        connection = http.client.HTTPSConnection(host, port, context=self.ssl_context)
        response = None
        try:
            raw = socket.create_connection((address, port), timeout=remaining())
            # Keep our own handle: http.client drops connection.sock once the response is read.
            tls = connection.sock = self.ssl_context.wrap_socket(raw, server_hostname=host)
            connection.request("GET", target, headers={"Accept": "application/json"})
            tls.settimeout(remaining())
            response = connection.getresponse()
            if response.status != 200:  # includes every 3xx: redirects are never followed
                raise UCPTransportError("profile_unreachable", f"Platform profile fetch returned {response.status}")
            body = bytearray()
            while len(body) <= self.max_bytes:
                left = remaining()
                if tls.fileno() != -1:  # once http.client closes it, the last timeout (<= deadline) still applies
                    tls.settimeout(left)
                chunk = response.read1(min(65536, self.max_bytes + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
            if len(body) > self.max_bytes:
                raise UCPTransportError("profile_malformed", "Platform profile exceeds the size limit")
            return bytes(body)
        except UCPTransportError:
            raise
        except (OSError, http.client.HTTPException, TimeoutError) as exc:
            logger.info("Platform profile fetch failed: %s", type(exc).__name__)
            raise UCPTransportError("profile_unreachable", "Platform profile could not be fetched") from None
        finally:
            if response is not None:  # http.client detaches a will-close response from its connection
                response.close()
            connection.close()


class CachedProfileResolver:
    """Caches validated profiles in a Django cache. A cache failure falls through to a validated fetch."""

    def __init__(self, resolver, *, key_prefix, cache_alias="default", ttl=300):
        if ttl < MIN_CACHE_TTL:
            raise ImproperlyConfigured(f"ttl must be at least {MIN_CACHE_TTL} seconds")
        self.resolver, self.key_prefix, self.cache_alias, self.ttl = resolver, key_prefix, cache_alias, ttl

    def _key(self, url):
        return f"django_mcp_ucp:profile:{self.key_prefix}:{hashlib.sha256(url.encode()).hexdigest()}"

    def resolve(self, url):
        # shortcut: concurrent misses each fetch (no coalescing); add a lock if fetch volume matters.
        if not isinstance(url, str):
            raise UCPTransportError("invalid_profile_url", "Platform profile URL is not accepted")
        cache = caches[self.cache_alias]
        try:
            cached = cache.get(self._key(url))
        except Exception:  # noqa: BLE001 - a broken cache must not block or bypass validation
            logger.warning("Profile cache read failed", exc_info=True)
            cached = None
        if cached is not None:
            return cached
        profile = self.resolver.resolve(url)
        try:
            cache.set(self._key(url), profile, self.ttl)
        except Exception:  # noqa: BLE001
            logger.warning("Profile cache write failed", exc_info=True)
        return profile
