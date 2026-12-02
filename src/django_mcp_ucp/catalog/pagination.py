"""Opaque, signed, expiring search cursors bound to their search context (03-catalog.md "Pagination")."""

import hashlib
import json

from django.core import signing

from .search import InvalidSearchRequest

BOUND_FIELDS = ("query", "filters", "context")


class CursorCodec:
    """Wraps a backend position (any JSON value: keyset values, `search_after`, an upstream cursor).

    The cursor is bound to what determines the result set (`query`, `filters`, `context`), protocol version,
    platform profile, principal and `namespace`: reusing it in another context fails like tampering, as -32602.
    Per-request `signals` (buyer IP, user agent), `attribution` and `limit` are not bound, so they may change
    between pages.

    Signed, NOT encrypted: a client can decode the position. Never put secrets or hidden state in it.
    """

    def __init__(self, *, namespace="search", max_age=900):
        self.namespace, self.max_age = namespace, max_age

    def _salt(self, request, context):
        binding = {
            "search": {k: request.get(k) for k in BOUND_FIELDS},
            "version": context.version,
            "profile": context.profile_url,
            "principal": None if context.principal is None else str(context.principal),
        }
        digest = hashlib.sha256(json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return f"django_mcp_ucp.cursor:{self.namespace}:{digest}"

    def encode(self, position, request, context):
        return signing.dumps(position, salt=self._salt(request, context), compress=True)

    def decode(self, request, context):
        """The position in `request.pagination.cursor`, or None when there is no cursor."""
        cursor = (request.get("pagination") or {}).get("cursor")
        if not cursor:
            return None
        try:
            return signing.loads(cursor, salt=self._salt(request, context), max_age=self.max_age)
        except signing.BadSignature:  # includes SignatureExpired
            raise InvalidSearchRequest("Invalid or expired pagination cursor") from None
