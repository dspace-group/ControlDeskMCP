"""Layer boundaries, checked on every platform (scripts/check_layer_boundaries.ps1 runs this file).

1. Code above the service layer (server, tools, resources, prompts) does not
   import COM-bridge internals; it goes through services and
   ``controldesk_mcp.com_bridge.dispatch``.
2. Only ``controldesk_mcp/server/server.py`` uses MCP SDK internals: private
   managers, the low-level server, function metadata, or the middleware order.
   The SDK is pinned exactly because of them; keeping them in one file keeps
   an SDK upgrade to one file. Other modules use the methods that file offers
   (``listed_tools``, ``is_registered_tool``, ``add_outer_middleware`` ...).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "controldesk_mcp"

ABOVE_SERVICES = ("server", "tools", "resources", "prompts")
COM_INTERNALS = re.compile(
    r"^\s*(?:from|import)\s+controldesk_mcp\.com_bridge\.(?:connection|domains|error_handling|sta_thread)\b",
    re.MULTILINE,
)

SDK_ADAPTER = PACKAGE / "server" / "server.py"
SDK_INTERNALS = re.compile(
    r"\._(?:tool_manager|resource_manager|prompt_manager|lowlevel_server|subscriptions|tool_input_schema)\b"
    r"|\bfn_metadata\b"
    r"|\.middleware\.(?:insert|append|extend|remove)\b"
    r"|^\s*(?:from|import)\s+mcp\.server\.(?:mcpserver\.utilities|mcpserver\.tools|request_state|_otel)\b",
    re.MULTILINE,
)


def _python_files(*folders: Path) -> list[Path]:
    return sorted(path for folder in folders for path in folder.rglob("*.py") if "__pycache__" not in path.parts)


def _violations(files: list[Path], pattern: re.Pattern[str]) -> list[str]:
    found = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"{path.relative_to(ROOT)}:{line}: {match.group(0).strip()}")
    return found


def test_upper_layers_do_not_import_com_bridge_internals() -> None:
    files = _python_files(*(PACKAGE / folder for folder in ABOVE_SERVICES))
    assert files
    violations = _violations(files, COM_INTERNALS)
    assert not violations, (
        "Server, tool, resource and prompt code must not import COM-bridge internals; use a service or "
        "controldesk_mcp.com_bridge.dispatch:\n" + "\n".join(violations)
    )


def test_only_the_server_module_uses_sdk_internals() -> None:
    files = [path for path in _python_files(PACKAGE, ROOT / "benchmark", ROOT / "scripts") if path != SDK_ADAPTER]
    violations = _violations(files, SDK_INTERNALS)
    assert not violations, (
        "MCP SDK internals belong in controldesk_mcp/server/server.py; add a method there and call it:\n"
        + "\n".join(violations)
    )


@pytest.mark.parametrize(
    ("pattern", "line"),
    [
        (COM_INTERNALS, "from controldesk_mcp.com_bridge.domains import measurement_com"),
        (COM_INTERNALS, "import controldesk_mcp.com_bridge.sta_thread"),
        (SDK_INTERNALS, "tools = mcp._tool_manager.list_tools()"),
        (SDK_INTERNALS, "mcp.middleware.insert(1, middleware)"),
        (SDK_INTERNALS, "from mcp.server.request_state import RequestStateBoundary"),
    ],
)
def test_rules_catch_known_violations(pattern: re.Pattern[str], line: str) -> None:
    assert pattern.search(line)


@pytest.mark.parametrize(
    ("pattern", "line"),
    [
        (COM_INTERNALS, "from controldesk_mcp.com_bridge import dispatch"),
        (COM_INTERNALS, "from controldesk_mcp.com_bridge.errors import BridgeError"),
        (SDK_INTERNALS, "tools = mcp.listed_tools()"),
        (SDK_INTERNALS, "from mcp.server.context import CallNext"),
    ],
)
def test_rules_allow_public_paths(pattern: re.Pattern[str], line: str) -> None:
    assert not pattern.search(line)
