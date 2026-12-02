"""Django view adapter for an `mcp` SDK low-level `Server` (ADR 0001, Option A).

One async view serves WSGI (Django wraps it in `async_to_sync`) and ASGI. MCP protocol handling stays in the
SDK; this module only translates the Django request/response and owns HTTP-level decisions (auth status).
"""

import contextvars
import json

from django.http import HttpResponse
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from .protocol.errors import UNAUTHORIZED, http_status_for

current_request = contextvars.ContextVar("django_mcp_ucp_request")


def _scope(request):
    return {
        "type": "http",
        "http_version": "1.1",
        "method": request.method,
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in request.headers.items()],
        "path": request.path,
        "raw_path": request.get_full_path().encode(),
        "query_string": request.META.get("QUERY_STRING", "").encode("latin-1"),
        "scheme": request.scheme,
        "client": (request.META.get("REMOTE_ADDR"), 0),
        "server": (request.get_host(), request.get_port()),
    }


async def handle(request, server):
    body = request.body  # raw bytes, never re-serialized: Content-Digest and signatures stay verifiable

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    started, chunks = {}, []

    async def send(message):
        if message["type"] == "http.response.start":
            started.update(message)
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    # shortcut: one stateless manager per request (run() is single-use and WSGI has no long-lived loop);
    # measure against the overhead target in Milestone 4 before keeping it.
    manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
    token = current_request.set(request)
    try:
        async with manager.run():
            await manager.handle_request(_scope(request), receive, send)
    finally:
        current_request.reset(token)
    content = b"".join(chunks)
    response = HttpResponse(content, status=_status(started.get("status", 500), content))
    for key, value in started.get("headers", []):
        if key.lower() != b"content-length":
            response[key.decode("latin-1")] = value.decode("latin-1")
    return response


def _status(status, content):
    """UCP: "servers MUST return the corresponding HTTP status code alongside the JSON-RPC error"."""
    if status != 200:
        return status
    try:
        message = json.loads(content)
    except ValueError:
        return status
    error = message.get("error") if isinstance(message, dict) else None
    return (http_status_for(error) or status) if isinstance(error, dict) else status


def unauthorized():
    """UCP MCP binding: HTTP status is the primary signal, JSON-RPC -32000 the secondary one."""
    body = {"jsonrpc": "2.0", "id": None, "error": {"code": UNAUTHORIZED[0], "message": UNAUTHORIZED[1]}}
    return HttpResponse(json.dumps(body), status=401, content_type="application/json")


def mcp_view(server, authenticate=None):
    """`authenticate(request)` returns a principal, or None to answer 401. The principal is stored on
    `request.ucp_principal`. Without `authenticate` the endpoint is public."""

    async def view(request):
        if authenticate is not None:
            principal = authenticate(request)
            if principal is None:
                return unauthorized()
            request.ucp_principal = principal
        return await handle(request, server)

    # The attribute, not @csrf_exempt: before Django 5.0 the decorator wraps async views in a sync function.
    view.csrf_exempt = True
    return view
