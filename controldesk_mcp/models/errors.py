"""ErrorEnvelope — structured error payload for all failed tool calls."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from controldesk_mcp.models.base import DictModelMixin

# Names in hints that look like tools but are package or parameter names.
NOT_TOOL_NAMES = frozenset({"controldesk_mcp", "controldesk_version", "controldesk_version_target"})
_TOOL_NAME = re.compile(r"\bcontroldesk_[a-z0-9_]+")


def first_tool_in(text: str) -> str | None:
    """Return the first tool name in *text*, or None."""
    for name in _TOOL_NAME.findall(text):
        if name not in NOT_TOOL_NAMES and not name.startswith("controldesk_mcp"):
            return name
    return None


class ErrorEnvelope(DictModelMixin, BaseModel):
    """Structured error payload; also supports Markdown rendering for human display."""

    error_code: str = Field(
        description="Machine-readable error code, e.g. 'COM_DISCONNECTED'.",
        examples=["COM_DISCONNECTED", "BRIDGE_NO_EXPERIMENT", "INVALID_ARGUMENT"],
    )
    category: Literal[
        "CONNECTION",
        "UI_BLOCKING",
        "PRECONDITION",
        "OPERATION",
        "VERSION_MISMATCH",
        "TIMEOUT",
        "INPUT_VALIDATION",
        "SYSTEM",
        "UNKNOWN",
    ] = Field(
        description="High-level error category used for routing and display.",
    )
    message: str = Field(
        description="Human-readable English sentence describing what went wrong.",
    )
    detail: str = Field(
        default="",
        description="Technical detail such as the raw HRESULT value or IErrorInfo description string.",
    )
    hresult: int | None = Field(
        default=None,
        description="Raw unsigned HRESULT integer (e.g. 0x80010108). None when the error is not COM-originated.",
    )
    com_interface: str | None = Field(
        default=None,
        description="COM interface name where the error occurred, e.g. 'IXaMeasurementConfiguration'.",
    )
    com_method: str | None = Field(
        default=None,
        description="COM method name where the error occurred, e.g. 'Start'.",
    )
    retryable: bool = Field(
        default=False,
        description=(
            "True only when repeating the same call unchanged, after a short wait, may succeed "
            "(e.g. a timeout on a read). False when something must change first: reconnect, "
            "close a dialog, or correct the input. Tools that change state never report True."
        ),
    )
    recovery_hint: str = Field(
        default="",
        description="Actionable guidance for the LLM or user, e.g. "
        "'Call controldesk_app_start_or_attach to re-establish the COM connection.'",
    )
    next_tool: str | None = Field(
        default=None,
        description="The tool the recovery hint suggests calling next, if any, e.g. "
        "'controldesk_app_start_or_attach'. Filled from recovery_hint when not set.",
    )
    correlation_id: str = Field(
        default="",
        description="Reserved for linking this error to a ControlDesk log entry; currently always empty.",
    )

    @model_validator(mode="after")
    def _derive_next_tool(self) -> ErrorEnvelope:
        if self.next_tool is None and self.recovery_hint:
            self.next_tool = first_tool_in(self.recovery_hint)
        return self

    def to_markdown(self) -> str:
        """Render as a Markdown error card."""
        lines = [
            "## ControlDesk MCP Error",
            "",
            f"**Code:** `{self.error_code}`  ",
            f"**Category:** {self.category}  ",
            f"**Retryable:** {'Yes' if self.retryable else 'No'}  ",
            "",
            f"**Message:** {self.message}",
        ]
        if self.detail:
            lines += ["", f"**Detail:** `{self.detail}`"]
        if self.hresult is not None:
            lines += [f"**HRESULT:** `0x{self.hresult:08X}`"]
        if self.com_interface or self.com_method:
            iface = self.com_interface or "?"
            method = self.com_method or "?"
            lines += [f"**COM:** `{iface}.{method}`"]
        if self.recovery_hint:
            lines += ["", f"**Recovery:** {self.recovery_hint}"]
        if self.next_tool:
            lines += [f"**Next tool:** `{self.next_tool}`"]
        if self.correlation_id:
            lines += ["", f"**Correlation ID:** `{self.correlation_id}`"]
        return "\n".join(lines)


def preview_args_rejected(action: str, *preview_actions: str) -> ErrorEnvelope:
    """Envelope for dry_run or preview_token given with an action that has no preview.

    Rejecting (rather than ignoring) matters: a caller that sent dry_run=true
    expects nothing to change, so the action must not run.
    """
    allowed = " or ".join(f"action='{preview_action}'" for preview_action in preview_actions)
    return ErrorEnvelope(
        error_code="INVALID_ARGUMENT",
        category="INPUT_VALIDATION",
        message=f"dry_run and preview_token apply only to {allowed}, not action='{action}'. Nothing was changed.",
        recovery_hint=f"Remove dry_run and preview_token, or use {allowed}.",
    )
