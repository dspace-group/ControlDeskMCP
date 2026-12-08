"""scripts/validate_mcp_tools.py (a CI gate) passes, so it is also checked by the offline suite."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools)
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import TOOLSET_ENABLE_TOOL

ROOT = Path(__file__).resolve().parents[2]


def test_tool_decorator_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/validate_mcp_tools.py"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_enable_tool_name_matches_the_server_constant() -> None:
    assert mcp._tool_manager.get_tool(TOOLSET_ENABLE_TOOL) is not None
