import io
import json
import shutil
import socket
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest
from django.core.exceptions import ImproperlyConfigured

from django_mcp_ucp.catalog.search import search_capability
from django_mcp_ucp.protocol.errors import UCPTransportError
from django_mcp_ucp.protocol.profiles import (
    CachedProfileResolver,
    HttpProfileResolver,
    StaticProfileResolver,
    profile_url_from_meta,
)

VERSION = "2026-08-25"
SEARCH = search_capability(VERSION)
PLATFORM = {
    "ucp": {
        "version": VERSION,
        "services": {
            "dev.ucp.shopping": [
                {
                    "version": VERSION,
                    "spec": "https://ucp.dev/2026-08-25/specification/overview/",
                    "transport": "mcp",
                    "schema": "https://ucp.dev/2026-08-25/services/shopping/mcp.openrpc.json",
                }
            ]
        },
        "capabilities": {SEARCH.name: [{"version": VERSION, "spec": SEARCH.spec, "schema": SEARCH.schema}]},
        "payment_handlers": {},
    }
}


def code_of(call):
    with pytest.raises(UCPTransportError) as raised:
        call()
    return raised.value.code


# --- meta and static resolver ---------------------------------------------------------------------


def test_profile_url_from_meta():
    assert profile_url_from_meta(VERSION, {"ucp-agent": {"profile": "https://p.example/x"}}) == "https://p.example/x"
    for meta in [None, {}, {"ucp-agent": {}}, {"ucp-agent": {"profile": 5}}, "x"]:
        assert code_of(lambda m=meta: profile_url_from_meta(VERSION, m)) == "invalid_profile_url"


def test_static_resolver_is_a_preapproved_registry():
    resolver = StaticProfileResolver({"https://p.example/x": PLATFORM}, VERSION)
    assert resolver.resolve("https://p.example/x") == PLATFORM
    assert code_of(lambda: resolver.resolve("https://other.example/x")) == "invalid_profile_url"
    with pytest.raises(ImproperlyConfigured):
        StaticProfileResolver({"https://p.example/x": {"ucp": {"version": VERSION}}}, VERSION)


def test_other_version_profile_passes_through_for_version_unsupported():
    old = {"ucp": {"version": "2026-04-08"}}
    assert StaticProfileResolver({"u": old}, VERSION).resolve("u") == old


# --- HTTP resolver: policy and SSRF (no network) ---------------------------------------------------


def dns(*addresses):
    calls = []

    def getaddrinfo(host, port, **kwargs):
        calls.append(host)
        return [
            (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses
        ]

    getaddrinfo.calls = calls
    return getaddrinfo


def http(getaddrinfo, **kwargs):
    return HttpProfileResolver(VERSION, allowed_hosts={"profile.test"}, getaddrinfo=getaddrinfo, **kwargs)


@pytest.mark.parametrize(
    "url",
    [
        "http://profile.test/p.json",
        "https://user@profile.test/p.json",
        "https://profile.test@evil.example/p.json",
        "https://not-allowed.example/p.json",
        "https://profile.test\\@x/p.json",
        "https://profile.test:bad/p.json",
        5,
    ],
)
def test_url_policy_refuses_before_any_dns_lookup(url):
    getaddrinfo = dns("93.184.216.34")
    assert code_of(lambda: http(getaddrinfo).resolve(url)) == "invalid_profile_url"
    assert getaddrinfo.calls == []


@pytest.mark.parametrize(
    "addresses",
    [
        ("127.0.0.1",),
        ("10.0.0.1",),
        ("172.16.0.1",),
        ("192.168.1.1",),
        ("169.254.169.254",),  # cloud metadata
        ("100.64.0.1",),  # carrier-grade NAT
        ("0.0.0.0",),
        ("224.0.0.1",),
        ("::1",),
        ("::ffff:127.0.0.1",),
        ("::ffff:169.254.169.254",),
        ("fc00::1",),
        ("fe80::1",),
        ("93.184.216.34", "127.0.0.1"),  # rebinding-style mixed answer: any refused address refuses all
    ],
)
def test_special_use_addresses_are_refused(addresses):
    getaddrinfo = dns(*addresses)
    with mock.patch("socket.create_connection") as connect:
        assert code_of(lambda: http(getaddrinfo).resolve("https://profile.test/p.json")) == "invalid_profile_url"
    connect.assert_not_called()


def test_dns_failure_is_invalid_profile_url():
    def failing(*args, **kwargs):
        raise socket.gaierror("no such host")

    assert code_of(lambda: http(failing).resolve("https://profile.test/p.json")) == "invalid_profile_url"


def test_limits_cannot_be_set_below_spec_floors():
    with pytest.raises(ImproperlyConfigured):
        HttpProfileResolver(VERSION, max_bytes=1024)
    with pytest.raises(ImproperlyConfigured):
        CachedProfileResolver(None, key_prefix="x", ttl=30)


# --- HTTP resolver against a real local TLS server --------------------------------------------------


@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("openssl not available to create a test certificate")
    directory = tmp_path_factory.mktemp("tls")
    cert, key = directory / "cert.pem", directory / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-days",
            "1",
            "-subj",
            "/CN=profile.test",
            "-addext",
            "subjectAltName=DNS:profile.test",
        ],
        check=True,
        capture_output=True,
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.server.seen.append((self.path, self.headers.get("Host")))
            routes = {
                "/profile.json": (200, json.dumps(PLATFORM).encode()),
                "/redirect": (302, b""),
                "/error": (500, b""),
                "/not-json": (200, b"<html>"),
                "/deep": (200, b"[" * 200000),
                "/invalid": (200, b'{"ucp": {"version": "2026-08-25"}}'),
                "/big": (200, b" " * (300 * 1024)),
            }
            if self.path == "/slow":
                self.send_response(200)
                self.end_headers()
                for _ in range(40):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(0.05)
                return
            status, body = routes[self.path]
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "https://profile.test/profile.json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen = []
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client_context = ssl.create_default_context(cafile=str(cert))
    yield server, client_context
    server.shutdown()


def local(tls_server, **kwargs):
    server, client_context = tls_server
    getaddrinfo = dns("127.0.0.1")
    resolver = http(getaddrinfo, allow_loopback=True, ssl_context=client_context, **kwargs)
    return resolver, getaddrinfo, f"https://profile.test:{server.server_address[1]}"


def test_fetches_and_validates_over_verified_tls_with_one_dns_lookup(tls_server):
    resolver, getaddrinfo, base = local(tls_server)
    assert resolver.resolve(base + "/profile.json") == PLATFORM
    assert getaddrinfo.calls == ["profile.test"]  # connected to the checked address; no second lookup
    assert tls_server[0].seen[-1] == ("/profile.json", f"profile.test:{base.rsplit(':', 1)[1]}")


def test_loopback_needs_explicit_development_opt_in(tls_server):
    server, client_context = tls_server
    resolver = http(dns("127.0.0.1"), ssl_context=client_context)
    assert code_of(lambda: resolver.resolve(f"https://profile.test:{server.server_address[1]}/profile.json")) == (
        "invalid_profile_url"
    )


@pytest.mark.parametrize(
    "path,code",
    [
        ("/redirect", "profile_unreachable"),
        ("/error", "profile_unreachable"),
        ("/not-json", "profile_malformed"),
        ("/deep", "profile_malformed"),
        ("/invalid", "profile_malformed"),
        ("/big", "profile_malformed"),
    ],
)
def test_failures_map_to_spec_codes(tls_server, path, code):
    resolver, _, base = local(tls_server)
    assert code_of(lambda: resolver.resolve(base + path)) == code


def test_redirect_is_not_followed(tls_server):
    resolver, _, base = local(tls_server)
    before = len(tls_server[0].seen)
    code_of(lambda: resolver.resolve(base + "/redirect"))
    assert [p for p, _ in tls_server[0].seen[before:]] == ["/redirect"]


def test_wall_clock_deadline_beats_trickling_server(tls_server):
    resolver, _, base = local(tls_server, timeout=0.5)
    started = time.monotonic()
    assert code_of(lambda: resolver.resolve(base + "/slow")) == "profile_unreachable"
    assert time.monotonic() - started < 1.5


def test_certificate_for_another_host_is_refused(tls_server):
    server, client_context = tls_server
    resolver = HttpProfileResolver(
        VERSION,
        allowed_hosts={"other.test"},
        allow_loopback=True,
        ssl_context=client_context,
        getaddrinfo=dns("127.0.0.1"),
    )
    url = f"https://other.test:{server.server_address[1]}/profile.json"
    assert code_of(lambda: resolver.resolve(url)) == "profile_unreachable"


# --- cache ---------------------------------------------------------------------------------------------


class CountingResolver:
    def __init__(self):
        self.calls = 0

    def resolve(self, url):
        self.calls += 1
        if url == "bad":
            raise UCPTransportError("profile_malformed", "bad")
        return PLATFORM


def test_cache_hits_are_scoped_by_prefix_and_failures_are_not_cached():
    inner = CountingResolver()
    a = CachedProfileResolver(inner, key_prefix="shop-a")
    b = CachedProfileResolver(inner, key_prefix="shop-b")
    a.resolve("https://p.example/x")
    a.resolve("https://p.example/x")
    b.resolve("https://p.example/x")
    assert inner.calls == 2
    for _ in range(2):
        code_of(lambda: a.resolve("bad"))
    assert inner.calls == 4


def test_cache_failure_falls_through_to_validated_fetch():
    inner = CountingResolver()
    resolver = CachedProfileResolver(inner, key_prefix="x")
    with mock.patch("django.core.cache.backends.locmem.LocMemCache.get", side_effect=RuntimeError("down")):
        assert resolver.resolve("https://p.example/y") == PLATFORM
    assert inner.calls == 1


def test_default_port_sends_bare_host_header():
    sent = []

    class FakeTLS:
        def sendall(self, data):
            sent.append(data)

        def settimeout(self, t):
            pass

        def fileno(self):
            return -1

        def makefile(self, mode):
            return io.BytesIO(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    context = mock.Mock(wrap_socket=mock.Mock(return_value=FakeTLS()))
    resolver = http(dns("93.184.216.34"), ssl_context=context)
    with mock.patch("socket.create_connection"):
        assert code_of(lambda: resolver.resolve("https://profile.test/p.json")) == "profile_unreachable"
    request = b"".join(sent)
    assert b"\r\nHost: profile.test\r\n" in request
    context.wrap_socket.assert_called_once()
    assert context.wrap_socket.call_args.kwargs["server_hostname"] == "profile.test"
