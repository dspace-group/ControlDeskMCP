"""tools/list must stay within its context budget.

Every byte of tools/list is sent to the model's context on every turn. These
limits are about 10% above the size measured when they were set (2026-12-05),
so normal edits fit but real growth fails here. When growth is intended,
measure again and raise the limit in the same change, saying why.

Sizes are UTF-8 bytes of compact JSON, as sent on the wire.
"""

from __future__ import annotations

import json

import pytest

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools)
from controldesk_mcp.config.toolsets import parse_toolsets
from controldesk_mcp.server.app import mcp

# (toolsets, read_only, output_schemas) -> budget in bytes.
# Measured 2026-12-05 after the Phase 5 description rewrite: core 119,632;
# core read-only 23,916; all 193,991; all read-only 32,053; all with output
# schemas 306,047.
BUDGET_BYTES = {
    "core (default)": (("core", False, False), 132_000),
    "core, read-only": (("core", True, False), 27_000),
    "all toolsets": (("all", False, False), 214_000),
    "all toolsets, read-only": (("all", True, False), 36_000),
    "all toolsets, output schemas": (("all", False, True), 337_000),
}


async def _tools_list_bytes() -> int:
    tools = [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in await mcp.list_tools()]
    return len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("config", sorted(BUDGET_BYTES))
async def test_tools_list_within_budget(config: str, monkeypatch: pytest.MonkeyPatch) -> None:
    (toolsets, read_only, output_schemas), budget = BUDGET_BYTES[config]
    monkeypatch.setattr(mcp, "toolsets", parse_toolsets(toolsets))
    monkeypatch.setattr(mcp, "read_only", read_only)
    monkeypatch.setattr(mcp, "output_schemas", output_schemas)
    size = await _tools_list_bytes()
    assert size <= budget, (
        f"tools/list is {size:,} bytes ({config}), over the {budget:,}-byte budget "
        f"(~{size // 4:,} tokens). Shorten descriptions or schemas, or raise the budget on purpose."
    )
