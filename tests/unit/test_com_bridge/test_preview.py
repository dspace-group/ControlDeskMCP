"""Unit tests for controldesk_mcp.com_bridge.preview."""

from __future__ import annotations

from controldesk_mcp.com_bridge.preview import preview_token


def test_token_ignores_item_order() -> None:
    assert preview_token("scope", ["A", "B"]) == preview_token("scope", ["B", "A"])


def test_token_is_bound_to_its_scope() -> None:
    assert preview_token("bus logger clear_all", ["A"]) != preview_token("bus replay clear_all", ["A"])
