"""Entry point for the ControlDesk MCP server.

The server runs over stdio. ``MCP_TRANSPORT=streamable-http`` is refused at
startup: HTTP is not supported yet. See ``controldesk_mcp.config.settings``
for all options.

Inspection flags (no ControlDesk connection required):
    --version         Print the server version and exit.
    --list-tools      Print tool names available under the current settings and exit.
    --list-resources  Print all registered resource URIs (static and templates) and exit.
    --list-prompts    Print all registered prompt names and exit.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from pydantic import ValidationError
from pydantic_settings import SettingsError

from controldesk_mcp import __version__
from controldesk_mcp.config.settings import Settings, get_settings
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="controldesk-mcp",
        description="dSPACE ControlDesk MCP Server",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print the server version and exit.",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="Print tool names available under the current settings and exit (no ControlDesk connection required).",
    )
    parser.add_argument(
        "--list-resources",
        action="store_true",
        help="Print all registered resource URIs (static and templates) and exit.",
    )
    parser.add_argument(
        "--list-prompts",
        action="store_true",
        help="Print all registered prompt names and exit.",
    )
    return parser.parse_args()


def _run_inspection(args: argparse.Namespace) -> None:
    """Print the requested MCP inventory and exit. No server is started."""
    import controldesk_mcp.server.registry  # noqa: F401 — side-effect: registers all tools
    from controldesk_mcp.server.app import mcp

    if args.version:
        # The package constant, which the release check compares with the tag. Installed
        # metadata can be stale in a checkout and is absent from the executable.
        print(f"controldesk-mcp {__version__}")  # noqa: T201

    if args.list_tools:
        tools = sorted(t.name for t in mcp.listed_tools())
        print(f"Tools ({len(tools)}):")  # noqa: T201
        for name in tools:
            print(f"  {name}")  # noqa: T201

    if args.list_resources:
        static = sorted(str(r.uri) for r in asyncio.run(mcp.list_resources()))
        templates = sorted(t.uri_template for t in asyncio.run(mcp.list_resource_templates()))
        print(f"Resources ({len(static)} static, {len(templates)} templates):")  # noqa: T201
        for uri in static:
            print(f"  {uri}")  # noqa: T201
        for uri in templates:
            print(f"  {uri}  [template]")  # noqa: T201

    if args.list_prompts:
        prompts = sorted(p.name for p in mcp.listed_prompts())
        print(f"Prompts ({len(prompts)}):")  # noqa: T201
        for name in prompts:
            print(f"  {name}")  # noqa: T201


HTTP_NOT_SUPPORTED_MESSAGE = (
    "controldesk-mcp: MCP_TRANSPORT=streamable-http is not supported yet. "
    "Remove MCP_TRANSPORT (or set it to 'stdio') and let your MCP client start "
    "the server over stdio. See docs/clients.md."
)
EXIT_UNSUPPORTED_CONFIG = 2


def settings_error_lines(exc: ValidationError | SettingsError) -> list[str]:
    """Return one line per invalid setting, naming the variable and the problem."""
    if isinstance(exc, SettingsError):
        return [f"controldesk-mcp: invalid settings: {exc}"]
    lines = []
    for error in exc.errors():
        name = "_".join(str(part) for part in error["loc"]).upper() or "settings"
        message = error["msg"].removeprefix("Value error, ")
        lines.append(f"controldesk-mcp: invalid setting {name}: {message}")
    return lines


def _load_settings() -> Settings:
    """Read the settings, or stop with one line per invalid setting and exit code 2.

    Settings come from the client's ``env`` block and the ``.env`` files in
    ``config.settings.env_files``. A traceback would hide which one is wrong.
    """
    try:
        return get_settings()
    except (ValidationError, SettingsError) as exc:
        for line in settings_error_lines(exc):
            print(line, file=sys.stderr)  # noqa: T201
        print(  # noqa: T201
            "Fix it in the MCP client's env block or in the .env file, then restart the server.", file=sys.stderr
        )
        sys.exit(EXIT_UNSUPPORTED_CONFIG)


def main() -> None:
    """Start the MCP server with transport from settings."""
    args = _parse_args()
    cfg = _load_settings()

    if args.version or args.list_tools or args.list_resources or args.list_prompts:
        _run_inspection(args)
        sys.exit(0)

    _log.debug("Starting with transport=%s", cfg.mcp_transport)

    if cfg.mcp_transport != "stdio":
        print(HTTP_NOT_SUPPORTED_MESSAGE, file=sys.stderr)  # noqa: T201
        sys.exit(EXIT_UNSUPPORTED_CONFIG)

    from controldesk_mcp.server.app import mcp  # reads the settings, so only after they are checked

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
