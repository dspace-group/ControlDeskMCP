"""Base classes shared across all model files."""

from __future__ import annotations

import json
from pathlib import PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolInput(BaseModel):
    """Tool arguments reject unrecognized fields instead of ignoring them."""

    model_config = ConfigDict(extra="forbid")


def action_field(model: type[BaseModel], name: str, actions: str, **kwargs: Any) -> Any:
    """Return a consolidated-input Field documented from a per-action model's field.

    Defaults to ``default=None``; pass ``default=...`` to preserve a different existing default.
    """
    source = model.model_fields[name]
    kwargs.setdefault("default", None)
    return Field(description=f"For {actions}. {source.description}", examples=source.examples, **kwargs)


class DeprecationNotice(BaseModel):
    """Machine-readable notice returned by a deprecated tool until it is removed."""

    code: Literal["TOOL_DEPRECATED"] = Field(
        default="TOOL_DEPRECATED", description="Stable warning code.", examples=["TOOL_DEPRECATED"]
    )
    replacement_tool: str = Field(
        description="Tool to call instead.", examples=["controldesk_ecu_diagnostics_vehicle_manage"]
    )
    replacement_action: str = Field(description="Action to use on the replacement tool.", examples=["list_vehicles"])
    message: str = Field(description="Human-readable migration hint.")


class ToolInputValidationError(ValueError):
    """Input validation error whose message contains no supplied values."""


def is_safe_absolute_path(value: str) -> bool:
    """Return True if *value* is an absolute Windows path without '..' segments.

    Paths are interpreted as Windows paths on every OS, because they are passed
    to ControlDesk, which always runs on Windows.
    """
    path = PureWindowsPath(value)
    return path.is_absolute() and ".." not in path.parts


def validate_absolute_path(field_name: str, value: str) -> str:
    """Return *value* unchanged, or raise if it is relative or contains '..' segments."""
    path = PureWindowsPath(value)
    if not path.is_absolute():
        raise ToolInputValidationError(f"{field_name} must be an absolute path.")
    if ".." in path.parts:
        raise ToolInputValidationError(f"{field_name} must not contain '..' segments.")
    return value


class DictModelMixin:
    """Makes Pydantic models subscriptable and dict-like for backward compatibility."""

    def __getitem__(self, key: str):
        try:
            val = getattr(self, key)
        except AttributeError:
            raise KeyError(key)
        return val

    def __contains__(self, key: str) -> bool:
        return hasattr(self, key)

    def get(self, key: str, default=None):
        try:
            return getattr(self, key)
        except AttributeError:
            return default


class ToolResult(DictModelMixin, BaseModel):
    """Generic result container that accepts arbitrary fields."""

    model_config = ConfigDict(extra="allow")


def make_tool_result(data) -> ToolResult:
    """Convert a service return value (model, dict, or JSON string) to ToolResult."""
    if isinstance(data, str):
        data = json.loads(data)
    elif hasattr(data, "model_dump"):
        data = data.model_dump()
    return ToolResult(**data)


class DryRunPreviewResult(DictModelMixin, BaseModel):
    """Generic preview response for any tool invoked with ``dry_run=True``.

    Returned instead of performing the mutating action. Reports what the tool
    would do — based on a read-only precondition check — without invoking the
    underlying mutating COM operation, so calling with ``dry_run=True`` is
    always safe and has no side effects.
    """

    model_config = ConfigDict(extra="allow")
    dry_run: bool = True
    tool: str
    action: str
    target: str
    would_execute: bool
    current_state: dict = {}
    message: str


class ImpactPreviewResult(DryRunPreviewResult):
    """Preview of a high-impact action: the items it would affect, read without changing anything.

    The preview is a snapshot, not a lock: pass ``preview_token`` back on
    execution to make the action fail with ``PREVIEW_STALE`` if the target,
    action options, or affected items changed in the meantime.
    """

    affected_items: list[str] = Field(description="Names of the items the action would affect.")
    affected_count: int = Field(ge=0, description="Number of affected items.")
    preview_token: str = Field(
        description="Fingerprint of the affected items; pass it back with confirm=true to execute exactly this set."
    )

    @classmethod
    def from_com(
        cls, *, tool: str, action: str, effect: str, data: dict[str, Any], note: str = ""
    ) -> ImpactPreviewResult:
        """Build a preview from a COM preview dict with ``scope``, ``items`` and ``preview_token``.

        *effect* completes "Executing would ..." for one item, e.g. ``"remove"``.
        *note* is appended to the message, e.g. for effects the preview cannot list.
        """
        items = [str(item) for item in data["items"]]
        listed = ", ".join(f"'{item}'" for item in items) if items else "nothing"
        return cls(
            tool=tool,
            action=action,
            target=str(data["scope"]),
            would_execute=True,
            affected_items=items,
            affected_count=len(items),
            preview_token=str(data["preview_token"]),
            message=(
                f"Nothing was changed. Executing would {effect} {len(items)} item(s): {listed}. "
                f"To execute exactly this set, call again with confirm=true and preview_token="
                f"'{data['preview_token']}'. The preview is a snapshot, not a lock." + (f" {note}" if note else "")
            ),
        )


def _actions_phrase(actions: tuple[str, ...]) -> str:
    return "action=" + " and ".join(f"'{action}'" for action in actions)


def preview_dry_run_field(*actions: str) -> Any:
    """Field for ``dry_run`` on the high-impact actions of a consolidated tool."""
    return Field(
        default=False,
        description=(
            f"For {_actions_phrase(actions)} only. When true, returns the items the action would affect and a "
            "preview_token, and changes nothing. confirm is not needed for the preview."
        ),
        examples=[True, False],
    )


def preview_token_field(*actions: str) -> Any:
    """Field for the optional ``preview_token`` that ties an execution to an earlier preview."""
    return Field(
        default=None,
        min_length=1,
        max_length=64,
        description=(
            f"Optional for {_actions_phrase(actions)} with confirm=true: the preview_token from a dry_run "
            "preview of the same target and options. If the target, action options, or affected items have "
            "changed since that preview, the action fails with PREVIEW_STALE and changes nothing."
        ),
    )


def require_confirmation_schema(action: str) -> dict[str, Any]:
    """Require literal confirmation for execution while allowing read-only previews."""
    return {
        "allOf": [
            {
                "if": {"properties": {"action": {"const": action}}, "required": ["action"]},
                "then": {
                    "anyOf": [
                        {"properties": {"dry_run": {"const": True}}, "required": ["dry_run"]},
                        {"properties": {"confirm": {"const": True}}, "required": ["confirm"]},
                    ]
                },
            }
        ]
    }
