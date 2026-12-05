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
from controldesk_mcp.server.app import mcp

# Measured 214,412 bytes (default) and 336,712 bytes (MCP_OUTPUT_SCHEMAS=true).
BUDGET_BYTES = {
    "default": 236_000,
    "output_schemas": 370_000,
}


async def _tools_list_bytes() -> int:
    tools = [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in await mcp.list_tools()]
    return len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("config", sorted(BUDGET_BYTES))
async def test_tools_list_within_budget(config: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "output_schemas", config == "output_schemas")
    size = await _tools_list_bytes()
    budget = BUDGET_BYTES[config]
    assert size <= budget, (
        f"tools/list is {size:,} bytes ({config}), over the {budget:,}-byte budget "
        f"(~{size // 4:,} tokens). Shorten descriptions or schemas, or raise the budget on purpose."
    )
