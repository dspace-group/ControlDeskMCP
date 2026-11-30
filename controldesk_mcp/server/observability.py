"""Privacy-preserving invocation logs and W3C trace propagation."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterator

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, InputRequiredResult
from opentelemetry import context as otel_context
from opentelemetry import trace
from pydantic import ValidationError

from controldesk_mcp import __version__
from controldesk_mcp.utils.logger import bind_trace_parent, get_logger, reset_trace_parent

if TYPE_CHECKING:
    from controldesk_mcp.server.server import MCPServer

_log = get_logger("controldesk_mcp.invocation", audit=True)
_tracer = trace.get_tracer("controldesk_mcp.invocation")
_hash_key = secrets.token_bytes(32)
_error_code = re.compile(r"[A-Z][A-Z0-9_]{0,127}\Z")
_message = (
    "Tool {ToolName} version {ToolVersion} completed: input hash {InputHash} "
    "({InputHashStatus}), duration {DurationMs} ms, outcome {OutcomeCode}"
)


class _SDKToolLogFilter(logging.Filter):
    """Replace SDK tool-failure logs, which can include peer data, with invocation records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if _invocation.get() is None or not isinstance(record.msg, str):
            return True
        return record.msg not in {
            "Tool %r rejected arguments: %r",
            "Tool %r failed: %r",
            "Tool %r raised an unexpected exception",
        }


_sdk_tool_log_filter = _SDKToolLogFilter()


@dataclass
class _Invocation:
    outcome_code: str | None = None


_invocation: ContextVar[_Invocation | None] = ContextVar("mcp_invocation", default=None)


def record_tool_error(code: str) -> None:
    """Capture a server-defined error code without logging its message or details."""
    current = _invocation.get()
    if current is not None and current.outcome_code is None:
        current.outcome_code = code if _error_code.fullmatch(code) else "TOOL_ERROR"


def _input_hash(arguments: Any) -> tuple[str | None, str]:
    try:
        payload = json.dumps(arguments, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None, "UNAVAILABLE"
    return hmac.new(_hash_key, payload, hashlib.sha256).hexdigest(), "OK"


@contextmanager
def _invocation_span() -> Iterator[None]:
    parent = trace.get_current_span().get_span_context()
    with _tracer.start_as_current_span(
        "controldesk.tool.invoke", record_exception=False, set_status_on_exception=False
    ):
        current = trace.get_current_span().get_span_context()
        fallback_token = None
        if not current.is_valid or (
            parent.is_valid and current.trace_id == parent.trace_id and current.span_id == parent.span_id
        ):
            # The OTel API alone has a no-op provider; create an unsampled local span for log correlation.
            span_id = secrets.randbits(64)
            while not span_id or (parent.is_valid and span_id == parent.span_id):
                span_id = secrets.randbits(64)
            current = trace.SpanContext(
                trace_id=parent.trace_id if parent.is_valid else secrets.randbits(128) or 1,
                span_id=span_id,
                is_remote=False,
                trace_flags=parent.trace_flags if parent.is_valid else trace.TraceFlags.DEFAULT,
                trace_state=parent.trace_state if parent.is_valid else None,
            )
            fallback_token = otel_context.attach(trace.set_span_in_context(trace.NonRecordingSpan(current)))
        parent_token = bind_trace_parent(current.span_id, parent.span_id if parent.is_valid else None)
        try:
            yield
        finally:
            reset_trace_parent(parent_token)
            if fallback_token is not None:
                otel_context.detach(fallback_token)


class InvocationMiddleware:
    """Observe every tools/call without altering its result or logging input values."""

    def __init__(self, server: MCPServer) -> None:
        self._server = server
        logging.getLogger("mcp.server.mcpserver.server").addFilter(_sdk_tool_log_filter)

    async def __call__(self, ctx: ServerRequestContext[Any, Any], call_next: CallNext) -> HandlerResult:
        if ctx.method != "tools/call":
            return await call_next(ctx)

        started = time.perf_counter_ns()
        params = ctx.params or {}
        requested_name = params.get("name")
        tool_name = "<invalid>"
        if isinstance(requested_name, str):
            tool_name = requested_name if self._server._tool_input_schema(requested_name) is not None else "<unknown>"
        digest, hash_status = _input_hash(params.get("arguments"))
        invocation = _Invocation()
        token = _invocation.set(invocation)
        try:
            with _invocation_span():
                outcome = "INTERNAL_ERROR"
                try:
                    result = await call_next(ctx)
                    failed = (isinstance(result, dict) and result.get("isError") is True) or (
                        isinstance(result, CallToolResult) and result.is_error
                    )
                    input_required = isinstance(result, InputRequiredResult) or (
                        isinstance(result, dict) and result.get("resultType") == "input_required"
                    )
                    if input_required:
                        outcome = "INPUT_REQUIRED"
                    elif failed:
                        outcome = invocation.outcome_code or "TOOL_ERROR"
                    else:
                        outcome = "OK"
                    return result
                except asyncio.CancelledError:
                    outcome = "CANCELLED"
                    raise
                except MCPError as exc:
                    outcome = f"PROTOCOL_{exc.error.code}"
                    raise
                except ValidationError:
                    outcome = "INVALID_REQUEST"
                    raise
                except Exception:
                    outcome = "INTERNAL_ERROR"
                    raise
                finally:
                    properties = {
                        "ToolName": tool_name,
                        "ToolVersion": __version__,
                        "InputHash": digest,
                        "InputHashStatus": hash_status,
                        "DurationMs": round((time.perf_counter_ns() - started) / 1_000_000, 3),
                        "OutcomeCode": outcome,
                    }
                    level = logging.INFO if outcome in {"OK", "CANCELLED", "INPUT_REQUIRED"} else logging.ERROR
                    _log.log(
                        level,
                        _message,
                        extra={"event_name": "ToolInvocationCompleted", "structured_properties": properties},
                    )
        finally:
            _invocation.reset(token)
