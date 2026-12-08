"""FastMCP instance, lifespan, and bootstrap tools."""

from __future__ import annotations

import logging
import platform
import struct
import sys
from contextlib import asynccontextmanager
from typing import Any

from controldesk_mcp.config.settings import get_settings
from controldesk_mcp.config.toolsets import parse_toolsets
from controldesk_mcp.server.observability import InvocationMiddleware
from controldesk_mcp.server.server import MCPServer
from controldesk_mcp.utils.logger import configure_root_level, get_logger

_log = get_logger(__name__)


# ── Suppress FastMCP internal logging ──────────────────────────────────────────
# FastMCP emits INFO-level logs for every protocol message.
# Suppress them to keep stderr clean on the stdio transport.
logging.getLogger("mcp.server").setLevel(logging.WARNING)
logging.getLogger("mcp.server.mcpserver").setLevel(logging.WARNING)


# ── Startup validation ────────────────────────────────────────────────────────


def _validate_runtime() -> None:
    """Raise RuntimeError if Python <3.11 or 32-bit on Windows."""
    # 1. Python version
    if sys.version_info < (3, 11):
        msg = f"Python 3.11+ required; running {sys.version}. Upgrade the Python interpreter."
        raise RuntimeError(msg)

    # 2. Process bitness — COM automation objects are 64-bit only on Windows
    if platform.system() == "Windows" and struct.calcsize("P") != 8:
        msg = (
            "A 64-bit Python interpreter is required on Windows. "
            "The COM ControlDesk automation interface does not support 32-bit clients."
        )
        raise RuntimeError(msg)


# ── Lifespan ──────────────────────────────────────────────────────────────────


@asynccontextmanager
async def _lifespan(server: MCPServer) -> Any:  # type: ignore[type-arg]
    """Configure logging, validate runtime, and bracket COM bridge lifecycle."""
    cfg = get_settings()
    configure_root_level(cfg.log_level)

    _log.debug(
        "ControlDesk MCP Server starting (transport=%s, log_level=%s)",
        cfg.mcp_transport,
        cfg.log_level,
    )

    _validate_runtime()
    _log.debug("Runtime validation passed (Python %s, 64-bit OK)", sys.version.split()[0])

    # Start only the STA thread — COM connection is deferred to the first tool call.
    # This keeps the lifespan fast so the MCP `initialize` handshake completes immediately.
    from controldesk_mcp import com_bridge  # noqa: PLC0415

    fixed_process = (
        (cfg.controldesk_version, cfg.controldesk_process_id) if cfg.controldesk_process_id is not None else None
    )
    await com_bridge.startup(default_timeout_ms=cfg.com_timeout_ms, fixed_process=fixed_process)
    _log.info("STA thread started; COM connection deferred until first tool call")

    try:
        yield {}
    finally:
        _log.debug("ControlDesk MCP Server shutting down")
        # Best-effort resolver cache reset between sessions.
        from controldesk_mcp.services.variable_service import clear_resolution_cache  # noqa: PLC0415

        clear_resolution_cache()
        await com_bridge.shutdown()


# ── FastMCP instance ──────────────────────────────────────────────────────────

_cfg = get_settings()

mcp = MCPServer(
    name="ControlDesk MCP Server",
    version=_cfg.server_version,
    instructions=(
        "Provides tools to automate dSPACE ControlDesk via COM. "
        "Read the resource `controldesk://server/info` to confirm the server version. "
        "All tools return JSON strings. "
        "On failure, tools return an error envelope with `error_code`, "
        "`retryable`, and `recovery_hint` fields. "
        "Tool names say what a tool does: `_query` and `_list` tools only read; `_manage` tools take an "
        "`action` and can change state; `_io_manage` exports and imports files; `_admin_manage` removes, "
        "renames or activates; for bus loggers, monitors, replays and filters, `_create` and `_configure` "
        "set one up before `_manage` starts it; `_start` and `_stop` tools are not idempotent, so read the "
        "state before repeating one."
    ),
    lifespan=_lifespan,
    log_level=_cfg.log_level,
    output_schemas=_cfg.mcp_output_schemas,
    toolsets=parse_toolsets(_cfg.controldesk_toolsets),
    read_only=_cfg.controldesk_read_only,
)
mcp.add_outer_middleware(InvocationMiddleware(mcp))


# ── Domain tool registration ──────────────────────────────────────────────────
# Importing registry triggers all @mcp.tool decorators, registering every domain tool.
# To add a new domain, add its import to controldesk_mcp/server/registry.py only.

import controldesk_mcp.server.registry  # noqa: E402, F401
