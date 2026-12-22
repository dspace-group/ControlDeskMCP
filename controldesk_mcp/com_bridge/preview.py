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


def active_project_identity(app: Any) -> str:
    """Return a stable fingerprint for the active project and experiment context."""
    try:
        project = app.ActiveProject
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveProject") from exc

    if project is None:
        context = ["no-active-project"]
    else:
        try:
            project_name = str(project.Name)
            project_path = str(project.DirectoryName)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaActiveProject", method="DirectoryName") from exc
        try:
            experiment = app.ActiveExperiment
        except Exception as exc:
            raise map_com_error(exc, interface="IXaApplication", method="ActiveExperiment") from exc
        if experiment is None:
            experiment_name = None
        else:
            try:
                experiment_name = str(experiment.Name)
            except Exception as exc:
                raise map_com_error(exc, interface="IXaActiveExperiment", method="Name") from exc
        context = [project_path, project_name, experiment_name]

    payload = "\x1f".join("" if value is None else value for value in context)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def com_object_identity(obj: Any) -> str:
    """Read a stable identity from a COM object or refuse unsafe target binding."""
    for property_name in ("UniqueName", "Name"):
        try:
            value = getattr(obj, property_name)
        except Exception:  # COM interfaces may not expose every optional identity property.
            continue
        if isinstance(value, (str, int)) and str(value).strip():
            return f"{property_name}={value}"
    raise BridgePreconditionError(
        "Cannot create or verify a bus preview_token because the resolved physical bus access "
        "does not expose a stable identity.",
        recovery_hint=(
            "Use a ControlDesk bus access that exposes UniqueName or Name to use preview_token. "
            "Otherwise, verify the target independently before confirming the action."
        ),
    )


def require_unchanged(expected_token: str | None, scope: str, items: Iterable[str]) -> None:
    """Raise ``PREVIEW_STALE`` if *expected_token* no longer matches the current *items*."""
    if expected_token is None:
        return
    if preview_token(scope, items) != expected_token:
        raise BridgePreconditionError(
            f"The preview_token does not match the current action scope or affected items for {scope}; "
            "the target, options, or items changed since the preview. Nothing was changed.",
            error_code=PREVIEW_STALE,
            recovery_hint=(
                "Run the action again with the same target and options and dry_run=true, review the new list, "
                "then pass its preview_token."
            ),
        )


def collection_names(collection: Any, *, interface: str) -> list[str]:
    """Return the ``Name`` of every item in a zero-based COM collection."""
    try:
        return [str(collection.Item(index).Name) for index in range(int(collection.Count))]
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method="Item") from exc
