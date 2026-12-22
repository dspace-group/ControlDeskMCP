"""Preview fingerprints for high-impact actions.

A preview lists the items an action would affect and returns a token derived
from them. Passing that token back on execution proves the caller saw the
current set: the COM function recomputes it on the STA thread, in the same
call that performs the change, and refuses to act if the set has changed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any

from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgePreconditionError

PREVIEW_STALE = "PREVIEW_STALE"


def preview_token(scope: str, items: Iterable[str]) -> str:
    """Return a short, order-independent fingerprint of *items* within *scope*."""
    payload = "\x1f".join([scope, *sorted(items)])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def require_unchanged(expected_token: str | None, scope: str, items: Iterable[str]) -> None:
    """Raise ``PREVIEW_STALE`` if *expected_token* no longer matches the current *items*."""
    if expected_token is None:
        return
    if preview_token(scope, items) != expected_token:
        raise BridgePreconditionError(
            f"The preview_token does not match the items currently affected by {scope}: they changed since "
            "the preview, or the token is from a preview of a different action. Nothing was changed.",
            error_code=PREVIEW_STALE,
            recovery_hint="Run the same action with dry_run=true, review the new list, then pass its preview_token.",
        )


def collection_names(collection: Any, *, interface: str) -> list[str]:
    """Return the ``Name`` of every item in a zero-based COM collection."""
    try:
        return [str(collection.Item(index).Name) for index in range(int(collection.Count))]
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method="Item") from exc
