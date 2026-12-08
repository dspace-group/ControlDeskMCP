"""Server configuration — read from environment variables or .env file."""

from __future__ import annotations

import os
import re
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from controldesk_mcp import __version__
from controldesk_mcp.config.toolsets import CORE, format_toolsets, parse_toolsets

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ModuleNotFoundError:  # pragma: no cover - import-time guard
    warnings.warn(
        "pydantic-settings is not installed; falling back to environment-only settings. Install with: uv sync",
        RuntimeWarning,
        stacklevel=2,
    )

    SettingsConfigDict = dict

    class BaseSettings(BaseModel):
        """Minimal fallback for pydantic-settings BaseSettings.

        Reads values from environment variables using upper-case field names.
        Example: field "com_timeout_ms" maps to env var "COM_TIMEOUT_MS".
        """

        def __init__(self, **data):
            merged = {}
            for field_name in self.__class__.model_fields:
                env_name = field_name.upper()
                if env_name in os.environ and field_name not in data:
                    merged[field_name] = os.environ[env_name]
            merged.update(data)
            super().__init__(**merged)


USER_CONFIG_DIR_NAME = "ControlDeskMCP"


def env_files() -> tuple[Path, ...]:
    """Return the .env files to read, lowest precedence first.

    1. ``%APPDATA%\\ControlDeskMCP\\.env`` — per-user settings, found no matter
       which folder the MCP client starts the server in.
    2. ``.env`` in the current working directory — overrides the per-user file.

    Environment variables override both. Missing files are skipped.
    """
    files: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        files.append(Path(appdata) / USER_CONFIG_DIR_NAME / ".env")
    files.append(Path(".env"))
    return tuple(files)


class Settings(BaseSettings):
    """Typed configuration from environment variables and .env files (see ``env_files``)."""

    model_config = SettingsConfigDict(
        env_file=env_files(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",  # unknown env vars do not raise an error
    )

    # ── Transport ─────────────────────────────────────────────────────────────

    mcp_transport: Literal["stdio", "streamable-http"] = Field(
        default="stdio",
        description="MCP transport. Only 'stdio' is supported; 'streamable-http' is refused at startup "
        "with an explanatory message until HTTP support is ready.",
    )
    mcp_host: str = Field(
        default="127.0.0.1",
        description="Reserved for the HTTP transport, which is not supported yet.",
    )
    mcp_port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="Reserved for the HTTP transport, which is not supported yet.",
    )

    mcp_output_schemas: bool = Field(
        default=False,
        description="Publish tool output schemas and return structuredContent. Off by default: tools return "
        "their result as JSON text, which is what a model reads, and the schemas add about 120 KB to tools/list. "
        "Turn on for clients that consume structuredContent programmatically.",
    )

    # ── Logging ───────────────────────────────────────────────────────────────

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Python logging level for all server-side (stderr) output.",
    )

    # ── COM bridge ────────────────────────────────────────────────────────────
    # NOTE: ProgID is *internal* — never expose it here.
    # Users configure the human-readable version like "2026-A"; the bridge
    # resolves the full ProgID from the Windows Registry automatically.

    controldesk_version: str = Field(
        default="",
        description=(
            "ControlDesk version to connect to, e.g. '2026-A' or '2025-B'. "
            "Empty means auto-detect the latest installed version. "
            "Set CONTROLDESK_VERSION in the client's env block or in a .env file."
        ),
    )
    controldesk_process_id: int | None = Field(
        default=None,
        gt=0,
        le=0xFFFFFFFF,
        description="Opt in to attach-only routing to this Windows process ID. Requires CONTROLDESK_VERSION.",
    )
    com_timeout_ms: int = Field(
        default=8_000,
        ge=500,
        le=120_000,
        description="Default wall-clock timeout (ms) for a single COM call. "
        "Launch, state-change and hardware calls use their own timeouts below. "
        "Calls that exceed this budget raise BridgeTimeoutError.",
    )
    com_launch_timeout_ms: int = Field(
        default=30_000,
        ge=5_000,
        le=120_000,
        description="Max ms to wait for ControlDesk to finish initializing after launch. "
        "ControlDesk may take 10-30s to fully start before its COM objects are ready.",
    )
    com_state_change_timeout_ms: int = Field(
        default=60_000,
        ge=5_000,
        le=120_000,
        description="Wall-clock timeout (ms) for platform connect/disconnect and measurement/calibration "
        "start/stop. These calls can take tens of seconds; a timed-out call may still complete.",
    )
    com_hardware_timeout_ms: int = Field(
        default=30_000,
        ge=5_000,
        le=120_000,
        description="Wall-clock timeout (ms) for hardware registration COM calls "
        "(register_hardware_platform). These operations probe network/USB hardware "
        "and typically take much longer than regular COM calls.",
    )

    # ── Server identity ───────────────────────────────────────────────────────

    server_version: str = Field(
        default=__version__,
        description="Semantic server version reported through initialization, discovery, and the server-info resource.",
    )

    # ── Tool surface ──────────────────────────────────────────────────────────

    controldesk_toolsets: str = Field(
        default=CORE,
        description=(
            "Comma-separated toolsets to list, by ControlDesk licence: core (Main version), ecu (ECU Interface "
            "Module), bus (Bus Navigator), diagnostics (ECU Diagnostics Module), or all. core is always included."
        ),
    )
    controldesk_read_only: bool = Field(
        default=False,
        description="When True, list and run only read-only tools; tools that change ControlDesk state are refused.",
    )

    # ── Variable resolution hardening ────────────────────────────────────────

    variable_resolution_cache_ttl_seconds: float = Field(
        default=300.0,
        ge=0.0,
        description=("TTL for variable path resolver in-memory cache entries. Set to 0 to disable resolver caching."),
    )
    variable_resolution_debug_telemetry: bool = Field(
        default=False,
        description=("When True, include verbose resolver telemetry fields in responses and attempt diagnostics."),
    )

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("server_version")
    @classmethod
    def _server_semantic_version(cls, value: str) -> str:
        match = re.fullmatch(
            r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
            r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
            r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
            value,
        )
        prerelease = match.group(1) if match else None
        if match is None or (
            prerelease is not None
            and any(part.isdigit() and len(part) > 1 and part.startswith("0") for part in prerelease.split("."))
        ):
            raise ValueError("server_version must be a semantic version, e.g. 1.2.3 or 1.2.3-rc.1")
        return value

    @field_validator("controldesk_toolsets")
    @classmethod
    def _toolsets_known(cls, value: str) -> str:
        return format_toolsets(parse_toolsets(value))

    @field_validator("mcp_host")
    @classmethod
    def _host_not_empty(cls, value: str) -> str:
        if not value.strip():
            msg = "mcp_host must not be empty"
            raise ValueError(msg)
        return value

    @field_validator("controldesk_version")
    @classmethod
    def _version_format(cls, value: str) -> str:
        """Accept '' (auto-detect) or 'YYYY-L' pattern, e.g. '2026-A'."""
        if value and not re.fullmatch(r"\d{4}-[A-Za-z]", value):
            msg = (
                f"controldesk_version '{value}' is invalid. "
                "Use 'YYYY-L' format, e.g. '2026-A', or leave empty to auto-detect."
            )
            raise ValueError(msg)
        return value.upper() if value else value

    @model_validator(mode="after")
    def _fixed_process_requires_version(self) -> Settings:
        if self.controldesk_process_id is not None and not self.controldesk_version:
            raise ValueError("CONTROLDESK_PROCESS_ID requires CONTROLDESK_VERSION.")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached Settings instance.

    In tests, call get_settings.cache_clear() after changing env vars.
    """
    return Settings()
