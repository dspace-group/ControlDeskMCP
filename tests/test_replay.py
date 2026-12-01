from unittest.mock import AsyncMock

import pytest

from controldesk_mcp.models.base import ToolInput
from controldesk_mcp.server.replay import ReplayCall, replay_calls
from controldesk_mcp.server.server import MCPServer


class _RenameInput(ToolInput):
    name: str


def _server(monkeypatch, quit_service, preview_service, mutations):
    from controldesk_mcp.models.application import AppQuitResult
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service.return_value = AppQuitResult(timestamp_utc="2024-01-01T00:00:00Z")
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    monkeypatch.setattr(application_service, "dry_run_quit_application", preview_service)
    server = MCPServer(name="replay-contract")
    server.tool(name="app_stop")(stop_controldesk)

    @server.tool(name="status_read", annotations={"readOnlyHint": True, "destructiveHint": False})
    async def status_read() -> dict:
        return {"state": "idle"}

    @server.tool(name="item_rename")
    async def item_rename(params: _RenameInput) -> dict:
        mutations.append(params.name)
        return {"renamed": params.name}

    return server


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_replay_executes_only_read_only_and_dry_run_calls(mode, monkeypatch):
    from controldesk_mcp.models.base import DryRunPreviewResult

    quit_service = AsyncMock()
    preview = DryRunPreviewResult(
        tool="app_stop", action="quit", target="ControlDesk", would_execute=True, message="preview"
    )
    preview_service = AsyncMock(return_value=preview)
    mutations: list[str] = []
    server = _server(monkeypatch, quit_service, preview_service, mutations)

    outcomes = await replay_calls(
        server,
        [
            ReplayCall("status_read"),
            ReplayCall("app_stop", {"params": {}}),
            ReplayCall("app_stop", {"params": {"dry_run": True}}),
            ReplayCall("item_rename", {"params": {"name": "x"}}),
            ReplayCall("item_rename", {"params": {"name": "x", "dry_run": True}}),
            ReplayCall("missing_tool"),
        ],
        mode=mode,
    )

    assert [(o.index, o.tool, o.status) for o in outcomes] == [
        (0, "status_read", "executed"),
        (1, "app_stop", "skipped_side_effect"),
        (2, "app_stop", "executed"),
        (3, "item_rename", "skipped_side_effect"),
        (4, "item_rename", "executed"),
        (5, "missing_tool", "skipped_unknown_tool"),
    ]
    assert outcomes[0].is_error is False
    assert "idle" in outcomes[0].text
    assert outcomes[2].is_error is False
    assert '"would_execute":true' in outcomes[2].text.replace(" ", "")
    assert outcomes[4].is_error is True
    quit_service.assert_not_awaited()
    preview_service.assert_awaited_once()
    assert mutations == []


@pytest.mark.asyncio
async def test_replay_rejects_non_mapping_records_without_executing(monkeypatch):
    mutations: list[str] = []
    server = _server(monkeypatch, AsyncMock(), AsyncMock(), mutations)

    outcomes = await replay_calls(server, [ReplayCall("status_read", "not-a-mapping"), {"tool": "item_rename"}])

    assert [o.status for o in outcomes] == ["skipped_invalid_record", "skipped_invalid_record"]
    assert mutations == []


@pytest.mark.asyncio
async def test_replay_requires_in_process_server():
    with pytest.raises(TypeError):
        await replay_calls("python -m controldesk_mcp", [])
