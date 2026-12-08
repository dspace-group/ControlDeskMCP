"""Stderr-only JSON logger. stdout is reserved for MCP JSON-RPC transport.

Ordinary INFO/DEBUG messages are silent unless LOG_LEVEL=DEBUG. Invocation
records are always emitted, including when a higher log level is configured.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from typing import ClassVar

from opentelemetry import trace

from controldesk_mcp import __version__

_trace_parent: ContextVar[tuple[int, int | None] | None] = ContextVar("log_trace_parent", default=None)


def bind_trace_parent(span_id: int, parent_span_id: int | None) -> Token:
    """Associate the current invocation span with its parent for log records."""
    return _trace_parent.set((span_id, parent_span_id))


def reset_trace_parent(token: Token) -> None:
    _trace_parent.reset(token)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds")
        timestamp = timestamp.replace("+00:00", "Z")
        properties = getattr(record, "structured_properties", None)
        if properties is not None:
            template = str(record.msg)
            data = {
                "timestamp": timestamp,
                "level": {
                    "DEBUG": "Debug",
                    "INFO": "Information",
                    "WARNING": "Warning",
                    "ERROR": "Error",
                    "CRITICAL": "Critical",
                }.get(record.levelname, record.levelname),
                "category": record.name,
                "eventId": {"name": record.event_name},
                "message": template.format_map(properties),
                "messageTemplate": template,
                "properties": properties,
                "service": {"name": "controldesk-mcp-server", "namespace": "dSPACE", "version": __version__},
            }
        else:
            data = {
                "time": timestamp,
                "level": record.levelname,
                "logger": record.name,
                "msg": record.getMessage(),
            }
            if record.exc_info:
                data["exception"] = self.formatException(record.exc_info)
            if record.stack_info:
                data["stack"] = self.formatStack(record.stack_info)

        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            data["traceId"] = f"{span.trace_id:032x}"
            data["spanId"] = f"{span.span_id:016x}"
            parent = _trace_parent.get()
            if parent is not None and parent[0] == span.span_id and parent[1] is not None:
                data["parentSpanId"] = f"{parent[1]:016x}"
        return json.dumps(data, ensure_ascii=True, separators=(",", ":"))


class _StderrOnlyHandler(logging.StreamHandler):
    """StreamHandler hard-wired to stderr. Filters INFO/DEBUG on stdio (avoid MCP host noise)."""

    def __init__(self) -> None:
        super().__init__(stream=sys.stderr)
        # On stdio transport, only WARNING+ messages go to stderr.
        # INFO/DEBUG are silent unless explicitly enabled via LOG_LEVEL=DEBUG.
        self.addFilter(logging.Filter())
        self.setLevel(logging.WARNING)


# Module-level registry so each named logger is configured exactly once.
_configured: ClassVar[set[str]] = set()  # type: ignore
_audit_loggers: set[str] = set()


def get_logger(name: str, *, audit: bool = False) -> logging.Logger:
    """Return a named logger writing structured JSON to stderr. Safe to call multiple times."""
    logger = logging.getLogger(name)

    if name not in _configured:
        handler = _StderrOnlyHandler()
        handler.setFormatter(_JsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False  # do not forward to root logger (which may use stdout)
        _configured.add(name)
        # Default: only WARNING+ on stderr. configure_root_level() may lower this for DEBUG.
        logger.setLevel(logging.DEBUG)

    if audit:
        _audit_loggers.add(name)
        for handler in logger.handlers:
            if isinstance(handler, _StderrOnlyHandler):
                handler.setLevel(logging.INFO)

    return logger


def configure_root_level(level: str) -> None:
    """Apply *level* to every logger managed by this module. Called once at startup.

    Ordinary INFO/DEBUG messages are suppressed unless DEBUG is requested.
    Invocation records remain enabled at INFO even at higher configured levels.
    """
    numeric = getattr(logging, level.upper(), logging.INFO)
    for name in _configured:
        logger = logging.getLogger(name)
        logger.setLevel(logging.DEBUG)  # logger passes all to handler
        # Handler filter: only WARNING+ unless DEBUG is requested
        for h in logger.handlers:
            if isinstance(h, _StderrOnlyHandler):
                if name in _audit_loggers:
                    h.setLevel(min(numeric, logging.INFO))
                else:
                    h.setLevel(numeric if numeric <= logging.DEBUG else logging.WARNING)
