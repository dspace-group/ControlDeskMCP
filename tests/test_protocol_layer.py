"""Tests for Layer 1 input validation — Pydantic model enforcement."""

from unittest.mock import AsyncMock

import pytest
from mcp import Client
from pydantic import ValidationError

from controldesk_mcp.server.server import MCPServer


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("params", "parameter", "reason"),
    [
        ({}, "action", "required"),
        ({"action": "get_state", "limti": 10}, "limti", "Extra inputs"),
        ({"action": "get_state", "limit": "invalid"}, "limit", "integer"),
        ({"action": "get_state", "limit": 0}, "limit", "greater than or equal to 1"),
        ({"action": "unknown"}, "action", "get_state"),
    ],
)
async def test_measurement_invalid_inputs_are_tool_errors(mode, params, parameter, reason, monkeypatch):
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_query

    service = AsyncMock()
    monkeypatch.setattr(measurement_service, "get_measurement_state", service)
    server = MCPServer(name="measurement-input-contract")
    server.tool(name="measurement_query")(measurement_query)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {"params": params})

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    assert parameter in text
    assert reason in text
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_valid_call_preserves_service_dispatch(mode, monkeypatch):
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_query

    service = AsyncMock(return_value={"state": "Measuring", "is_measuring": True})
    monkeypatch.setattr(measurement_service, "get_measurement_state", service)
    server = MCPServer(name="measurement-valid-contract")
    server.tool(name="measurement_query")(measurement_query)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {"params": {"action": "get_state"}})

    assert result.is_error is False
    service.assert_awaited_once()
    assert service.call_args.args[0].model_dump() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_addon_measurement_input_is_available_at_startup_and_rejects_unknown_fields(mode, monkeypatch):
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_raster_manage

    service = AsyncMock()
    monkeypatch.setattr(measurement_service, "add_raster", service)
    server = MCPServer(name="measurement-deferred-contract")
    server.tool(name="raster_manage", lazy_loading=True)(measurement_raster_manage)

    async with Client(server, mode=mode) as client:
        assert "raster_manage" in {tool.name for tool in (await client.list_tools()).tools}
        result = await client.call_tool(
            "raster_manage",
            {"params": {"action": "raster_add", "platform_name": "VEOS", "raster_interval_ms": 5, "unexpected": True}},
        )

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    assert "unexpected" in text
    assert "Extra inputs" in text
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_misspelled_dry_run_cannot_execute_destructive_tool(mode, monkeypatch):
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service = AsyncMock()
    preview_service = AsyncMock()
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    monkeypatch.setattr(application_service, "dry_run_quit_application", preview_service)
    server = MCPServer(name="application-input-contract")
    server.tool(name="app_stop")(stop_controldesk)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("app_stop", {"params": {"dryrun": True}})

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    assert "dryrun" in text
    assert "Extra inputs" in text
    quit_service.assert_not_awaited()
    preview_service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_invalid_parameter_type_names_field_and_prevents_mutation(mode, monkeypatch):
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service = AsyncMock()
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    server = MCPServer(name="application-parameter-validation")
    server.tool(name="app_stop")(stop_controldesk)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool(
            "app_stop",
            {"params": {"save_all_projects": "not-a-bool"}},
        )

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    assert "save_all_projects" in text
    assert "boolean" in text.lower()
    quit_service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_error_envelope_is_reported_as_machine_readable_tool_error(mode):
    import json

    from controldesk_mcp.models.errors import ErrorEnvelope

    server = MCPServer(name="domain-error-contract")

    @server.tool(name="domain_failure")
    async def domain_failure() -> ErrorEnvelope:
        return ErrorEnvelope(
            error_code="DOMAIN_FAILURE",
            category="PRECONDITION",
            message="The required application state is unavailable.",
            retryable=False,
            recovery_hint="Connect to the target before retrying.",
        )

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("domain_failure", {})

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    payload = json.loads(text[text.index("{") :])
    assert payload["error_code"] == "DOMAIN_FAILURE"
    assert payload["category"] == "PRECONDITION"
    assert payload["recovery_hint"] == "Connect to the target before retrying."


def test_all_tool_input_models_forbid_unknown_fields():
    import importlib
    import inspect
    import pkgutil

    from pydantic import BaseModel

    import controldesk_mcp.models as models_pkg

    permissive = []
    for module_info in pkgutil.iter_modules(models_pkg.__path__):
        module = importlib.import_module(f"{models_pkg.__name__}.{module_info.name}")
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__ or not issubclass(cls, BaseModel) or not name.endswith("Input"):
                continue
            if cls.model_config.get("extra") != "forbid":
                permissive.append(f"{module.__name__}.{name}")

    assert permissive == []


class TestErrorEnvelope:
    """ErrorEnvelope construction and Markdown rendering."""

    def _minimal(self) -> "ErrorEnvelope":  # noqa: F821
        from controldesk_mcp.models.errors import ErrorEnvelope

        return ErrorEnvelope(
            error_code="COM_DISCONNECTED",
            category="CONNECTION",
            message="ControlDesk process is not reachable.",
            retryable=True,
        )

    def test_minimal_envelope_valid(self) -> None:
        env = self._minimal()
        assert env.error_code == "COM_DISCONNECTED"
        assert env.retryable is True

    def test_to_markdown_contains_error_code(self) -> None:
        md = self._minimal().to_markdown()
        assert "COM_DISCONNECTED" in md

    def test_to_markdown_contains_category(self) -> None:
        md = self._minimal().to_markdown()
        assert "CONNECTION" in md

    def test_to_markdown_contains_retryable(self) -> None:
        md = self._minimal().to_markdown()
        assert "Yes" in md  # retryable=True

    def test_to_markdown_hresult_formatted_as_hex(self) -> None:
        from controldesk_mcp.models.errors import ErrorEnvelope

        env = ErrorEnvelope(
            error_code="COM_DISCONNECTED",
            category="CONNECTION",
            message="Disconnected.",
            retryable=True,
            hresult=0x80010108,
        )
        md = env.to_markdown()
        assert "0x80010108" in md

    def test_to_markdown_omits_empty_optional_sections(self) -> None:
        md = self._minimal().to_markdown()
        # detail, hresult, com_interface, recovery_hint, correlation_id all empty
        assert "Detail" not in md
        assert "HRESULT" not in md
        assert "COM:" not in md

    def test_invalid_category_raises(self) -> None:
        from controldesk_mcp.models.errors import ErrorEnvelope

        with pytest.raises(ValidationError):
            ErrorEnvelope(
                error_code="X",
                category="INVALID_CATEGORY",  # type: ignore[arg-type]
                message="msg",
                retryable=False,
            )
