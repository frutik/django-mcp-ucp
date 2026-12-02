"""UCP error envelopes, exactly as overview/index.md "Error Handling" defines them (v2026-08-25)."""

from mcp.shared.exceptions import MCPError

NEGOTIATION_ERROR = -32001
# code -> (JSON-RPC message from the spec's MCP examples, HTTP status from the REST column)
_TRANSPORT_CODES = {
    "invalid_profile_url": ("UCP discovery failed", 400),
    "profile_unreachable": ("UCP discovery failed", 424),
    "profile_malformed": ("UCP discovery failed", 422),
    "version_unsupported": ("Protocol version not supported", 422),
}
# JSON-RPC error -> HTTP status, for the view: "servers MUST return the corresponding HTTP status code
# alongside the JSON-RPC error" (MCP binding of Error Handling).
# -32602 pairs with HTTP 400 in catalog/lookup.md "Batch Size" (ADR 0008).
INTERNAL_ERROR_STATUS = {-32602: 400, -32603: 500}
PROTOCOL_ERROR = -32000
UNAUTHORIZED = (PROTOCOL_ERROR, "Unauthorized")
FORBIDDEN = (PROTOCOL_ERROR, "Forbidden")
# -32000 covers 401/403/409/429/503; only this package emits it, so its own messages identify the status.
_PROTOCOL_STATUS = {UNAUTHORIZED[1]: 401, FORBIDDEN[1]: 403}


class UCPTransportError(Exception):
    """A discovery or version failure: a JSON-RPC error, not a business outcome."""

    def __init__(self, code, content, continue_url=None):
        if code not in _TRANSPORT_CODES:
            raise ValueError(f"not a UCP transport error code: {code!r}")
        super().__init__(content)
        self.code, self.content, self.continue_url = code, content, continue_url

    def to_mcp_error(self):
        data = {"code": self.code, "content": self.content}
        if self.continue_url:
            data["continue_url"] = self.continue_url
        return MCPError(code=NEGOTIATION_ERROR, message=_TRANSPORT_CODES[self.code][0], data=data)


def http_status_for(error):
    """HTTP status for a JSON-RPC `error` object, or None to keep the SDK's."""
    if error.get("code") == NEGOTIATION_ERROR:
        entry = _TRANSPORT_CODES.get((error.get("data") or {}).get("code"))
        return entry[1] if entry else None
    if error.get("code") == PROTOCOL_ERROR:
        return _PROTOCOL_STATUS.get(error.get("message"))
    return INTERNAL_ERROR_STATUS.get(error.get("code"))


def error_result(version, code, content, continue_url=None):
    """A business-outcome error (`common/types/error_response.json`), e.g. `capabilities_incompatible`."""
    payload = {
        "ucp": {"version": version, "status": "error"},
        "messages": [{"type": "error", "code": code, "content": content, "severity": "unrecoverable"}],
    }
    if continue_url:
        payload["continue_url"] = continue_url
    return payload
