"""Spike: serve a plain mcp-SDK MCPServer from Django with no django-mcp-server and no DRF.

One async view works under both WSGI (Django wraps it in async_to_sync) and ASGI.
"""
import contextvars
import json

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

current_request = contextvars.ContextVar("current_request")


async def handle(request, server):
    body = request.body  # raw bytes, kept as sent (Content-Digest / signatures stay verifiable)
    scope = {
        "type": "http", "http_version": "1.1", "method": request.method,
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in request.headers.items()],
        "path": request.path, "raw_path": request.get_full_path().encode(),
        "query_string": request.META.get("QUERY_STRING", "").encode("latin-1"),
        "scheme": request.scheme, "client": (request.META.get("REMOTE_ADDR"), 0),
        "server": (request.get_host(), request.get_port()),
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    started, chunks = {}, []

    async def send(message):
        if message["type"] == "http.response.start":
            started.update(message)
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    # shortcut: one manager per request (run() is single-use and WSGI has no long-lived loop);
    # measure against the overhead target in Milestone 4 before keeping it.
    manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
    token = current_request.set(request)
    try:
        async with manager.run():
            await manager.handle_request(scope, receive, send)
    finally:
        current_request.reset(token)
    response = HttpResponse(b"".join(chunks), status=started.get("status", 500))
    for key, value in started.get("headers", []):
        if key.lower() != b"content-length":
            response[key.decode("latin-1")] = value.decode("latin-1")
    return response


def unauthorized():
    """UCP's MCP binding example for 401: HTTP status is primary, JSON-RPC -32000 is secondary."""
    body = {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": "Unauthorized"}}
    return HttpResponse(json.dumps(body), status=401, content_type="application/json")


def mcp_view(server, authenticate=None):
    @csrf_exempt
    async def view(request):
        if authenticate is not None and not authenticate(request):
            return unauthorized()
        return await handle(request, server)
    return view
