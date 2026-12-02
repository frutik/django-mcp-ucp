import hashlib

from django.conf import settings
from django.core.checks import Error, register

from .protocol.validation import schema_store
from .settings import DEFAULTS, ucp_settings


@register()
def check_settings(app_configs, **kwargs):
    unknown = sorted(set(getattr(settings, "DJANGO_MCP_UCP", {})) - set(DEFAULTS))
    if unknown:
        return [Error(f"Unknown DJANGO_MCP_UCP setting(s): {', '.join(unknown)}.", id="django_mcp_ucp.E001")]
    version = ucp_settings()["VERSION"]
    try:
        store = schema_store(version)
    except LookupError:
        return [Error(f"UCP version {version!r} has no pinned schemas in this package.", id="django_mcp_ucp.E002")]
    changed = [
        relative
        for relative, digest in store.manifest["files"].items()
        if hashlib.sha256((store.root / "official" / relative).read_bytes()).hexdigest() != digest
    ]
    if changed:
        return [
            Error(
                f"Pinned UCP schemas differ from their manifest: {', '.join(changed)}.",
                hint="Reinstall the package or re-run scripts/import_ucp_schemas.py.",
                id="django_mcp_ucp.E003",
            )
        ]
    return []
