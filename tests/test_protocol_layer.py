"""Tests for Layer 1 input validation — Pydantic model enforcement."""

import json
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from pydantic import ValidationError

from controldesk_mcp.server.server import MCPServer


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "auto", "2026-07-28"])
async def test_server_identity_and_capabilities_are_discoverable(mode):

    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        tools = await client.list_tools()
        resource = await client.read_resource("controldesk://server/info")
        resource_version = json.loads(resource.contents[0].text)["server_version"]
        if mode == "2026-07-28":
            info = tools.meta["io.modelcontextprotocol/serverInfo"]
            advertised_version = info["version"]
        else:
            assert client.server_info is not None
            advertised_version = client.server_info.version
        if mode == "auto":
            assert client.session.initialize_result is None
            assert client.session.discover_result is not None
            assert "2026-07-28" in client.session.discover_result.supported_versions
            assert client.server_capabilities.tools is not None
            assert client.server_capabilities.resources is not None

    assert advertised_version == resource_version


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recorder_error_declarations_are_visible_in_tool_metadata(mode):
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.tools.recorder.error_codes import (
        RECORDER_TOOL_ACTIONS,
        error_code_declaration_metadata,
    )

    async with Client(mcp, mode=mode) as client:
        tools = await client.list_tools()

    recorder_tools = {tool.name: tool for tool in tools.tools if tool.name in RECORDER_TOOL_ACTIONS}
    assert set(recorder_tools) == set(RECORDER_TOOL_ACTIONS)
    for name in RECORDER_TOOL_ACTIONS:
        assert recorder_tools[name].meta["error_code_declaration"] == error_code_declaration_metadata(name)

    tool = recorder_tools["controldesk_recorder_main_manage"]
    declaration = tool.meta["error_code_declaration"]
    assert declaration["catalogue_resource_uri"] == "controldesk://server/error-catalogue"
    assert declaration["groups"] == ["request", "tool_access", "connection", "bridge", "system", "mutation"]
    assert set(declaration["actions"]) == {"configure", "invoke_trigger"}
    assert declaration["actions"]["configure"]["codes"] == [
        "BRIDGE_NO_EXPERIMENT",
        "BRIDGE_NO_PROJECT",
        "MISSING_PARAM",
        "RECORDER_CONFIGURE_OUTCOME_UNKNOWN",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_error_code_catalogue_resource_is_discoverable(mode):
    from controldesk_mcp.server.app import mcp

    uri = "controldesk://server/error-catalogue"
    async with Client(mcp, mode=mode) as client:
        resources = {str(resource.uri) for resource in (await client.list_resources()).resources}
        (content,) = (await client.read_resource(uri)).contents

    catalogue = json.loads(content.text)
    assert uri in resources
    assert catalogue["count"] == 169
    assert catalogue["codes"]["COM_TIMEOUT"]["retryable"] is False
    assert "COM_TIMEOUT" in catalogue["groups"]["connection"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_tool_error_codes_are_discoverable_from_the_description(mode):
    """Hosts that hide _meta still reach each tool's declared codes through its description."""
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.tools.recorder.error_codes import RECORDER_TOOL_ACTIONS

    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        templates = {t.uri_template for t in (await client.list_resource_templates()).resource_templates}
        pages = {
            name: json.loads(
                (await client.read_resource(f"controldesk://server/error-catalogue/{name}")).contents[0].text
            )
            for name in RECORDER_TOOL_ACTIONS
        }
        (unknown,) = (await client.read_resource("controldesk://server/error-catalogue/no_such_tool")).contents

    assert "controldesk://server/error-catalogue/{tool_name}" in templates
    for name, actions in RECORDER_TOOL_ACTIONS.items():
        assert f"controldesk://server/error-catalogue/{name}." in tools[name].description
        assert set(pages[name]["actions"]) == actions

    start = pages["controldesk_recorder_main_start"]["actions"]["default"]
    sources = [entry["source"] for entry in start]
    assert sources.index("connection") > max(i for i, source in enumerate(sources) if source == "action")
    by_code = {entry["code"]: entry for entry in start}
    assert len(by_code) == len(start) == 32
    assert by_code["RECORDER_START_REFUSED"] == {
        "code": "RECORDER_START_REFUSED",
        "source": "action",
        "categories": ["OPERATION"],
        "retryable": False,
        "summary": "Recorder start refused.",
    }
    assert by_code["COM_TIMEOUT"]["source"] == "connection"
    assert by_code["READ_ONLY_MODE"]["source"] == "mutation"
    assert "READ_ONLY_MODE" not in {
        entry["code"] for entry in pages["controldesk_recorder_query"]["actions"]["get_state"]
    }
    assert json.loads(unknown.text)["actions"] == {}
    assert "controldesk_recorder_main_start" in json.loads(unknown.text)["hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("operation", "initial", "final"), [("connect", 1, 0), ("disconnect", 0, 1)])
async def test_platform_repeat_is_no_op_after_an_unconfirmed_change_on_same_target(
    mode, operation, initial, final, monkeypatch
):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    platform = MagicMock(ConnectionState=initial, CalibrationState=0, MeasurementState=0)
    change = getattr(platform, operation.capitalize())

    def lose_response():
        platform.ConnectionState = final
        raise RuntimeError("Response lost after the operation took effect")

    change.side_effect = lose_response
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args, **kwargs):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    name = f"controldesk_platform_{operation}"
    args = {"params": {"platform_name": "Platform"}}
    async with Client(mcp, mode=mode) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == name)
        first = await client.call_tool(name, args)
        repeated = await client.call_tool(name, args)

    assert first.is_error
    error = json.loads(first.content[0].text)
    assert error["error_code"] == "PLATFORM_OPERATION_OUTCOME_UNKNOWN"
    assert error["retryable"] is False
    assert not repeated.is_error
    assert json.loads(repeated.content[0].text)[f"already_{operation}ed"] is True
    change.assert_called_once()
    assert tool.annotations.idempotent_hint is False
    assert "if the active experiment changes" in tool.description


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_active_project_root_resource_reads_live_state_without_changing_it(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from controldesk_mcp import com_bridge
    from controldesk_mcp.com_bridge.errors import BridgeConnectionError
    from controldesk_mcp.server.app import mcp

    app = MagicMock(ActiveProjectRoot=SimpleNamespace(PathName=r"C:\First"))
    get_app = MagicMock(return_value=app)
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=get_app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    monkeypatch.setattr(mcp, "read_only", True)
    uri = "controldesk://project/active-root"
    async with Client(mcp, mode=mode) as client:
        assert uri in {str(resource.uri) for resource in (await client.list_resources()).resources}
        (first,) = (await client.read_resource(uri)).contents
        app.ActiveProjectRoot = SimpleNamespace(PathName=r"C:\Second")
        (second,) = (await client.read_resource(uri)).contents
        app.ActiveProjectRoot = None
        (absent,) = (await client.read_resource(uri)).contents
        get_app.side_effect = BridgeConnectionError("Not connected")
        (disconnected,) = (await client.read_resource(uri)).contents

    assert json.loads(first.text) == {"active_root_path": r"C:\First"}
    assert json.loads(second.text) == {"active_root_path": r"C:\Second"}
    assert json.loads(absent.text) == {"active_root_path": None}
    error = json.loads(disconnected.text)
    assert error["error_code"] == "COM_DISCONNECTED"
    assert "active_root_path" not in error
    assert app.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_experiment_catalog_uses_group_metadata_and_visibility(mode, monkeypatch):
    from controldesk_mcp.config.toolsets import parse_toolsets
    from controldesk_mcp.server.app import mcp

    group_uri = "controldesk://tools/project/experiment_management"
    domain_uri = "controldesk://tools/experiment"
    name = "controldesk_project_experiment_manage"
    monkeypatch.setattr(mcp, "toolsets", parse_toolsets("core"))
    monkeypatch.setattr(mcp, "read_only", False)

    async with Client(mcp, mode=mode) as client:
        templates = {t.uri_template: t.description for t in (await client.list_resource_templates()).resource_templates}
        assert name in templates["controldesk://tools/{domain}/{group}"]
        assert "metadata" in templates["controldesk://tools/{domain}"]
        for uri in (domain_uri, group_uri):
            (data,) = (await client.read_resource(uri)).contents
            assert name in {tool["name"] for tool in json.loads(data.text)["tools"]}

    monkeypatch.setattr(mcp, "read_only", True)
    async with Client(mcp, mode=mode) as client:
        (data,) = (await client.read_resource(domain_uri)).contents
        result = json.loads(data.text)
        assert result["tools"] == []
        assert "no visible tools" in result["hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_export_prompt_requests_dsa_destination_over_wire(mode):
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        prompt = next(p for p in (await client.list_prompts()).prompts if p.name == "export_experiment")
        assert ".DSA" in prompt.description
        assert {argument.name for argument in prompt.arguments} == {"experiment_name", "output_path"}
        result = await client.get_prompt("export_experiment")

    (message,) = result.messages
    assert "export_path set to the chosen .DSA path" in message.content.text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_workflow_template_renders_arguments_as_literal_text(mode):
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        default = await client.get_prompt("manage_project_workflow")
        result = await client.get_prompt(
            "manage_project_workflow",
            {"project_path": r"C:\Projects\$Team\Example.cdxs", "project_name": "Example"},
        )

    (default_message,) = default.messages
    (message,) = result.messages
    assert default_message.role == message.role == "user"
    assert "(create new)" in default_message.content.text
    assert "`controldesk_project_manage` with action='create'" in default_message.content.text
    assert r"C:\Projects\$Team\Example.cdxs" in message.content.text
    assert "`controldesk_project_open` with name set to the project's name" in message.content.text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recent_projects_can_be_paged_across_roots(mode, monkeypatch):
    from types import SimpleNamespace

    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import project_service

    def root(path, *names):
        projects = [SimpleNamespace(Name=name, FullPath=rf"{path}\{name}\{name}.cdxs") for name in names]
        return SimpleNamespace(PathName=path, Projects=SimpleNamespace(Count=len(projects), Item=projects.__getitem__))

    roots = [root(r"C:\A", "Oldest", "Shared"), root(r"C:\B", "Shared", "New", "Newest")]
    app = SimpleNamespace(ProjectRoots=SimpleNamespace(Count=len(roots), Item=roots.__getitem__))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    mtimes = {
        "Oldest": "2000-01-01T00:00:00+00:00",
        "Shared": "2000-01-02T00:00:00+00:00",
        "New": "2000-01-03T00:00:00+00:00",
        "Newest": "2000-01-04T00:00:00+00:00",
    }
    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    monkeypatch.setattr(project_service, "_mtime_utc", lambda path: mtimes[path.split("\\")[-2]])
    monkeypatch.setattr(project_service, "_experiments_from_disk", lambda _: ["Experiment"])
    monkeypatch.setattr(mcp, "output_schemas", True)
    expected = [(r"C:\B", "Newest"), (r"C:\B", "New"), (r"C:\B", "Shared"), (r"C:\A", "Shared"), (r"C:\A", "Oldest")]
    tool_name = "controldesk_project_list_recent"

    async with Client(mcp, mode=mode) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == tool_name)
        schema = tool.output_schema
        assert schema is not None
        for args, projects, next_offset in (
            ({}, expected, None),
            ({"limit": 2}, expected[:2], 2),
            ({"limit": 2, "offset": 2}, expected[2:4], 4),
            ({"limit": 2, "offset": 4}, expected[4:], None),
            ({"limit": 2, "offset": 6}, [], None),
        ):
            response = await client.call_tool(tool_name, {"params": args} if args else {})
            assert response.is_error is False
            page = json.loads(response.content[0].text)
            assert response.structured_content == {"result": page}
            assert [(p["root_path"], p["name"]) for p in page["projects"]] == projects
            assert page["count"] == len(projects)
            assert page["total_count"] == len(expected)
            assert page["has_more"] is (next_offset is not None)
            assert page["next_offset"] == next_offset

    result_schema = schema["properties"]["result"]
    if "$ref" in result_schema:
        result_schema = schema["$defs"][result_schema["$ref"].rsplit("/", 1)[-1]]
    assert {"total_count", "has_more", "next_offset"} <= result_schema["properties"].keys()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_configured_server_version_matches_stdio_identity(mode):
    import os
    import sys
    import tempfile

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.shared.exceptions import MCPError
    from mcp_types import UNSUPPORTED_PROTOCOL_VERSION

    env = dict(os.environ)
    env.pop("CONTROLDESK_VERSION", None)
    env["SERVER_VERSION"] = "1.2.3"
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "controldesk_mcp.main"],
        cwd=os.getcwd(),
        env=env,
    )
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr:
        async with stdio_client(server, errlog=stderr) as (read, write), ClientSession(read, write) as session:
            if mode == "legacy":
                await session.initialize()
            else:
                with pytest.raises(MCPError) as exc_info:
                    await session.send_discover("2099-01-01")
                assert exc_info.value.code == UNSUPPORTED_PROTOCOL_VERSION
                await session.discover()
                assert session.initialize_result is None
            assert session.server_info is not None
            version = session.server_info.version
            resource = await session.read_resource("controldesk://server/info")

    assert version == json.loads(resource.contents[0].text)["server_version"] == "1.2.3"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unknown_tool_is_a_protocol_error(mode):
    from mcp.shared.exceptions import MCPError
    from mcp_types import INVALID_PARAMS

    server = MCPServer(name="unknown-tool-contract")
    async with Client(server, mode=mode) as client:
        with pytest.raises(MCPError) as exc_info:
            await client.call_tool("unknown-sensitive-name", {"params": {"value": "sensitive"}})

    assert exc_info.value.code == INVALID_PARAMS
    assert "unknown" in exc_info.value.message.lower()
    assert "sensitive" not in str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    "params",
    [
        {"arguments": {}},
        {"name": 123, "arguments": {}},
        {"name": "controldesk_app_get_logs", "arguments": "not-an-object"},
    ],
)
async def test_malformed_tool_requests_are_protocol_errors(mode, params):
    from mcp.shared.exceptions import MCPError
    from mcp_types import INVALID_PARAMS, CallToolResult, Request

    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        with pytest.raises(MCPError) as exc_info:
            await client.session.send_request(Request(method="tools/call", params=params), CallToolResult)

    assert exc_info.value.code == INVALID_PARAMS


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unknown_and_malformed_requests_over_stdio(mode):
    import os
    import sys
    import tempfile

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.shared.exceptions import MCPError
    from mcp_types import INVALID_PARAMS, CallToolResult, Request

    env = dict(os.environ)
    env.pop("CONTROLDESK_VERSION", None)
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "controldesk_mcp.main"],
        cwd=os.getcwd(),
        env=env,
    )
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr:
        async with stdio_client(server, errlog=stderr) as (read, write), ClientSession(read, write) as session:
            if mode == "legacy":
                await session.initialize()
            else:
                await session.discover()
            with pytest.raises(MCPError) as unknown:
                await session.call_tool("unknown-sensitive-name", {"params": {"value": "sensitive"}})
            with pytest.raises(MCPError) as malformed:
                await session.send_request(Request(method="tools/call", params={"arguments": {}}), CallToolResult)
            valid = await session.call_tool("controldesk_app_get_logs", {})
            invalid = await session.call_tool("controldesk_app_get_logs", {"unexpected": "sensitive-extra-value"})
            coerced = await session.call_tool(
                "controldesk_measurement_query", {"params": {"action": "get_state", "limit": "5"}}
            )
        stderr.seek(0)
        logs = stderr.read()

    assert unknown.value.code == malformed.value.code == INVALID_PARAMS
    assert "sensitive" not in str(unknown.value)
    assert "sensitive" not in logs
    assert not valid.is_error
    assert invalid.is_error
    assert "unexpected" in invalid.content[0].text
    assert "sensitive-extra-value" not in invalid.content[0].text
    assert json.loads(invalid.content[0].text)["error_code"] == "INVALID_ARGUMENT"
    assert coerced.is_error
    coerced_error = json.loads(coerced.content[0].text)
    assert coerced_error["error_code"] == "INVALID_ARGUMENT"
    assert coerced_error["detail"].startswith("params.limit:")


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
    payload = json.loads(text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert payload["category"] == "INPUT_VALIDATION"
    assert payload["retryable"] is False
    assert parameter in payload["detail"]
    assert reason in payload["detail"]
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_validation_errors_do_not_echo_rejected_values(mode):

    from pydantic import field_validator

    from controldesk_mcp.models.base import ToolInput

    class Input(ToolInput):
        value: str

        @field_validator("value")
        @classmethod
        def reject_value(cls, value: str) -> str:
            raise ValueError(f"Rejected secret: {value}")

    server = MCPServer(name="validation-privacy-contract")
    tool = AsyncMock()

    @server.tool(name="validate")
    async def validate(params: Input) -> str:
        await tool(params)
        return "ok"

    secret = "sensitive-value-123"
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("validate", {"params": {"value": secret}})

    assert result.is_error
    assert secret not in result.content[0].text
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "value" in payload["detail"]
    tool.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("key", ["sensitive-map-key", "action"])
async def test_validation_errors_do_not_echo_mapping_keys(mode, key, monkeypatch):

    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import trigger_manage

    create = AsyncMock()
    monkeypatch.setattr(measurement_service, "create_trigger_rule", create)
    server = MCPServer(name="mapping-validation-privacy")
    server.tool(name="trigger_manage")(trigger_manage)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool(
            "trigger_manage",
            {"params": {"action": "rule_create", "signal_mappings": {key: 123}}},
        )

    assert result.is_error
    assert key not in result.content[0].text
    payload = json.loads(result.content[0].text)
    assert "signal_mappings" in payload["detail"]
    assert "string" in payload["detail"].lower()
    create.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_validation_error_identifies_list_element_without_its_value(mode):

    from controldesk_mcp.models.base import ToolInput

    class Input(ToolInput):
        values: list[int]

    server = MCPServer(name="list-validation-privacy")

    @server.tool(name="validate")
    async def validate(params: Input) -> str:
        return "ok"

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("validate", {"params": {"values": [1, "sensitive-value"]}})

    assert result.is_error
    assert "sensitive-value" not in result.content[0].text
    payload = json.loads(result.content[0].text)
    assert "params.values.1" in payload["detail"]
    assert "integer" in payload["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_misplaced_params_hint_uses_the_tools_own_shape(mode):
    from enum import Enum
    from typing import Literal

    from controldesk_mcp.models.base import ToolInput

    class Verb(str, Enum):
        start = "start"
        stop = "stop"

    class EnumInput(ToolInput):
        action: Verb

    class LiteralInput(ToolInput):
        action: Literal["rename", "remove"]

    class PlainInput(ToolInput):
        name: str

    server = MCPServer(name="params-hint-contract")

    @server.tool(name="enum_action")
    async def enum_action(params: EnumInput) -> str:
        return "ok"

    @server.tool(name="literal_action")
    async def literal_action(params: LiteralInput) -> str:
        return "ok"

    @server.tool(name="no_action")
    async def no_action(params: PlainInput) -> str:
        return "ok"

    calls = [
        ("enum_action", {"action": "stop"}),
        ("literal_action", {"action": "remove"}),
        ("no_action", {"name": "x"}),
    ]
    async with Client(server, mode=mode) as client:
        hints = {}
        for tool, flat in calls:
            result = await client.call_tool(tool, flat)
            assert result.is_error
            hints[tool] = json.loads(result.content[0].text)["recovery_hint"]

    assert '{"params": {"action": "start"}}' in hints["enum_action"]
    assert '{"params": {"action": "rename"}}' in hints["literal_action"]
    assert '{"params": {...}}' in hints["no_action"]
    assert all("get_state" not in hint for hint in hints.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_path_validation_preserves_safe_expected_constraint(mode, monkeypatch):

    from controldesk_mcp.services import recorder_service
    from controldesk_mcp.tools.recorder.management import recorder_config_manage

    export = AsyncMock()
    monkeypatch.setattr(recorder_service, "export_recorder", export)
    server = MCPServer(name="path-validation-contract")
    server.tool(name="recorder_config_manage")(recorder_config_manage)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool(
            "recorder_config_manage",
            {"params": {"action": "export", "full_path": "sensitive-relative-path"}},
        )

    assert result.is_error
    assert "sensitive-relative-path" not in result.content[0].text
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "full_path" in payload["detail"]
    assert "absolute path" in payload["detail"]
    export.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_valid_call_preserves_service_dispatch(mode, monkeypatch):
    from controldesk_mcp.models.measurement import MeasurementGetStateResult
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_query

    service = AsyncMock(
        return_value=MeasurementGetStateResult(
            state="Measuring", is_measuring=True, timestamp_utc="2024-01-01T00:00:00Z"
        )
    )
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
async def test_replay_start_failure_is_non_retryable_unknown_outcome(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    replay = SimpleNamespace(
        Activated=False,
        Start=Mock(side_effect=RuntimeError(-2147417848, "COM disconnected")),
        State=0,
    )
    physical_bus_access = SimpleNamespace(Replays=SimpleNamespace(Item=Mock(return_value=replay)))
    app = SimpleNamespace(
        BusNavigator=SimpleNamespace(
            Systems=SimpleNamespace(
                Item=Mock(
                    return_value=SimpleNamespace(
                        BusPlatforms=SimpleNamespace(
                            Item=Mock(
                                return_value=SimpleNamespace(
                                    CANBusSystem=SimpleNamespace(
                                        PhysicalBusAccesses=SimpleNamespace(Item=Mock(return_value=physical_bus_access))
                                    )
                                )
                            )
                        )
                    )
                )
            )
        )
    )
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_bus_replay_manage",
            {"params": {"action": "start", "system_index": 0, "bus_type": "CAN", "replay_name": "Replay"}},
        )

    assert response.is_error
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "BUS_REPLAY_START_OUTCOME_UNKNOWN"
    assert payload["retryable"] is False
    assert payload["com_interface"] == "IBnReplay"
    assert payload["com_method"] == "Start"
    assert "inspect the replay" in payload["recovery_hint"].lower()
    replay.Start.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_replay_manage_rejects_repeated_start_before_com_call(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    replay = SimpleNamespace(Activated=True, Start=Mock(), State=1)
    physical_bus_access = SimpleNamespace(Replays=SimpleNamespace(Item=Mock(return_value=replay)))
    app = SimpleNamespace(
        BusNavigator=SimpleNamespace(
            Systems=SimpleNamespace(
                Item=Mock(
                    return_value=SimpleNamespace(
                        BusPlatforms=SimpleNamespace(
                            Item=Mock(
                                return_value=SimpleNamespace(
                                    CANBusSystem=SimpleNamespace(
                                        PhysicalBusAccesses=SimpleNamespace(Item=Mock(return_value=physical_bus_access))
                                    )
                                )
                            )
                        )
                    )
                )
            )
        )
    )
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_bus_replay_manage",
            {"params": {"action": "start", "system_index": 0, "bus_type": "CAN", "replay_name": "Replay"}},
        )

    assert response.is_error
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "BUS_REPLAY_ALREADY_RUNNING"
    assert payload["retryable"] is False
    replay.Start.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_diagnostics_prompts_guide_clients_to_preferred_tools(mode, monkeypatch):
    from controldesk_mcp.config.toolsets import parse_toolsets
    from controldesk_mcp.server.app import mcp

    monkeypatch.setattr(mcp, "toolsets", parse_toolsets("core,diagnostics"))
    legacy_name = "controldesk_ecu_diagnostics_link_setup"
    vehicle_name = "controldesk_ecu_diagnostics_vehicle_manage"
    link_name = "controldesk_ecu_diagnostics_link_manage"
    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        (setup,) = (await client.get_prompt("ecu_diagnostics_setup_workflow")).messages
        (link,) = (await client.get_prompt("ecu_diagnostics_link_configuration")).messages

    assert {legacy_name, vehicle_name, link_name} <= tools.keys()
    description = tools[legacy_name].description
    assert "one vehicle, logical-link or interface action per call" in description
    assert vehicle_name in description and link_name in description
    assert legacy_name not in setup.content.text and legacy_name not in link.content.text
    assert f"`{vehicle_name}` with `action='select_vehicle'" in setup.content.text
    assert f"`{link_name}` with `action='configure_link'" in setup.content.text
    assert f"`{link_name}` with `action='select_link'" in link.content.text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("tool", "action"),
    [
        ("controldesk_ecu_diagnostics_link_setup", "configure_logical_link"),
        ("controldesk_ecu_diagnostics_link_manage", "configure_link"),
    ],
)
@pytest.mark.parametrize("condition", ["unsupported", "connected", "mutation_failure"])
async def test_diagnostic_link_configuration_errors_reach_mcp(mode, tool, action, condition, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    link = Mock()
    link.Select.side_effect = RuntimeError(-2147417848, "COM disconnected")
    selection = SimpleNamespace(LogicalLinks=SimpleNamespace(Item=lambda name: link), Update=Mock())
    platform = SimpleNamespace(
        Type=27, ConnectionState=0 if condition == "connected" else 1, LogicalLinkSelection=selection
    )
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))
    get_connection = Mock(return_value=SimpleNamespace(get_app=lambda: app))
    monkeypatch.setattr(com_bridge, "get_connection", get_connection)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    params = {
        "action": action,
        "platform_name": "Diagnostic2",
        "link_name": "Link",
        "protocol": "ISO_14229_UDS",
        "physical_connection": "LIN" if condition == "unsupported" else "CAN",
    }
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(tool, {"params": params})

    assert response.is_error
    text = response.content[0].text
    payload = json.loads(text)
    assert payload["retryable"] is False
    if condition == "unsupported":
        assert payload["error_code"] == "BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION"
        get_connection.assert_not_called()
        link.Select.assert_not_called()
    elif condition == "connected":
        assert payload["error_code"] == "BRIDGE_DIAG_PLATFORM_CONNECTED"
        link.Select.assert_not_called()
        selection.Update.assert_not_called()
    else:
        assert payload["error_code"] == "DIAG_LINK_CONFIGURATION_OUTCOME_UNKNOWN"
        assert payload["hresult"] == 0x80010108
        assert payload["com_method"] == "Select"
        assert "may have changed" in payload["recovery_hint"]
        link.Select.assert_called_once()
        selection.Update.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    "tool", ["controldesk_ecu_diagnostics_link_setup", "controldesk_ecu_diagnostics_vehicle_manage"]
)
async def test_diagnostic_vehicle_selection_unknown_outcome_reaches_mcp(mode, tool, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    vehicle = SimpleNamespace(Select=Mock(side_effect=RuntimeError(-2147417848, "COM disconnected")))
    db = SimpleNamespace(
        VehicleSelection=SimpleNamespace(Vehicles=SimpleNamespace(Item=lambda _name: vehicle)),
        Update=Mock(),
    )
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=db)
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _name: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            tool,
            {"params": {"action": "select_vehicle", "platform_name": "Diagnostic2", "vehicle_name": "Vehicle"}},
        )

    assert response.is_error
    text = response.content[0].text
    payload = json.loads(text)
    assert payload["error_code"] == "DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN"
    assert payload["retryable"] is False
    assert payload["hresult"] == 0x80010108
    assert payload["com_method"] == "Select"
    assert "may have changed" in payload["recovery_hint"]
    vehicle.Select.assert_called_once()
    db.Update.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_odx_import_reports_total_separately_from_unknown_added_count(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    files = SimpleNamespace(Count=7, AddFilesFromDirectory=Mock())
    settings = SimpleNamespace(DisplayStatusInformation=True)
    db = SimpleNamespace(DatabaseFiles=files, OptimizeDatabaseEnabled=False, Update=Mock())
    platform = SimpleNamespace(Type=27, GeneralSettings=settings, ActiveDiagnosticsDatabase=db)
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_ecu_diagnostics_setup",
            {"params": {"action": "add_odx_directory", "platform_name": "Diagnostic2", "directory_path": r"C:\ODX"}},
        )

    assert response.is_error is False
    payload = json.loads(response.content[0].text)
    assert json.loads(response.content[0].text) == payload
    assert payload["files_added"] is None
    assert payload["database_file_count"] == 7
    assert any("number of files added" in warning for warning in payload["warnings"])
    files.AddFilesFromDirectory.assert_called_once_with(r"C:\ODX")
    assert settings.DisplayStatusInformation is True


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("protocol", "connection", "expected_protocol", "expected_connection"),
    [(2, 1, "ISO_14229_UDS", "CAN"), (1, 4, "KWP2000", "Ethernet"), (99, 42, None, None)],
)
async def test_diagnostic_link_query_in_read_only_mode(
    mode, protocol, connection, expected_protocol, expected_connection, monkeypatch
):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.config.toolsets import parse_toolsets
    from controldesk_mcp.server.app import mcp

    link = SimpleNamespace(Protocol=protocol, PhysicalConnection=connection)
    links = SimpleNamespace(Item={"LL_DemoECU": link}.__getitem__)
    platform = SimpleNamespace(Type=27, LogicalLinkSelection=SimpleNamespace(LogicalLinks=links))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))
    monkeypatch.setattr(mcp, "read_only", True)
    monkeypatch.setattr(mcp, "toolsets", parse_toolsets("core,diagnostics"))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    name = "controldesk_ecu_diagnostics_link_query"
    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert tools[name].annotations.read_only_hint
        assert "controldesk_ecu_diagnostics_link_manage" not in tools
        response = await client.call_tool(name, {"params": {"platform_name": "Diagnostic2", "link_name": "LL_DemoECU"}})

    assert not response.is_error
    assert json.loads(response.content[0].text) == {
        "platform_name": "Diagnostic2",
        "link_name": "LL_DemoECU",
        "protocol": expected_protocol,
        "protocol_code": protocol,
        "physical_connection": expected_connection,
        "physical_connection_code": connection,
    }
    assert vars(link) == {"Protocol": protocol, "PhysicalConnection": connection}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("tool", "action", "kind"),
    [
        ("controldesk_ecu_diagnostics_vehicle_manage", "list_vehicles", "vehicle"),
        ("controldesk_ecu_diagnostics_link_manage", "list_links", "link"),
    ],
)
async def test_unreadable_diagnostic_selection_is_an_mcp_error(mode, tool, action, kind, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    class Item:
        ShortName = "Name"
        LongName = ""
        Description = ""
        DisplayName = ""

        @property
        def IsSelected(self):  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    collection = SimpleNamespace(Count=1, Item=lambda _index: Item())
    if kind == "vehicle":
        platform = SimpleNamespace(
            Type=27,
            ActiveDiagnosticsDatabase=SimpleNamespace(VehicleSelection=SimpleNamespace(Vehicles=collection)),
        )
    else:
        platform = SimpleNamespace(Type=27, LogicalLinkSelection=SimpleNamespace(LogicalLinks=collection))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(tool, {"params": {"action": action, "platform_name": "Diagnostic2"}})

    assert response.is_error
    text = response.content[0].text
    payload = json.loads(text)
    assert payload["hresult"] == 0x80010108
    assert payload["com_method"] == "IsSelected"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("tool", "action", "kind"),
    [
        ("controldesk_ecu_diagnostics_vehicle_manage", "list_vehicles", "vehicles"),
        ("controldesk_ecu_diagnostics_link_setup", "list_vehicles", "vehicles"),
        ("controldesk_ecu_diagnostics_link_manage", "list_links", "logical_links"),
        ("controldesk_ecu_diagnostics_link_setup", "list_logical_links", "logical_links"),
        ("controldesk_ecu_diagnostics_setup", "list_odx_files", "files"),
        ("controldesk_ecu_diagnostics_db_manage", "list_files", "files"),
    ],
)
async def test_diagnostic_lists_page_through_mcp(mode, tool, action, kind, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    def item(index):
        if kind == "files":
            return rf"C:\ODX\file{index}.odx"
        return SimpleNamespace(ShortName=f"N{index}", LongName="", Description="", DisplayName="", IsSelected=False)

    collection = SimpleNamespace(Count=3, Item=item)
    db = SimpleNamespace(DatabaseFiles=collection, VehicleSelection=SimpleNamespace(Vehicles=collection))
    platform = SimpleNamespace(
        Type=27, ActiveDiagnosticsDatabase=db, LogicalLinkSelection=SimpleNamespace(LogicalLinks=collection)
    )
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    base = {"action": action, "platform_name": "Diagnostic2"}
    async with Client(mcp, mode=mode) as client:
        paged = await client.call_tool(tool, {"params": {**base, "offset": 1, "limit": 1}})
        full = await client.call_tool(tool, {"params": base})
        invalid = await client.call_tool(tool, {"params": {**base, "limit": 0}})

    page = json.loads(paged.content[0].text)
    assert paged.is_error is False
    assert len(page[kind]) == 1
    assert (page["count"], page["offset"], page["total_available"], page["has_more"], page["next_offset"]) == (
        1,
        1,
        3,
        True,
        2,
    )
    everything = json.loads(full.content[0].text)
    assert (len(everything[kind]), everything["count"], everything["has_more"]) == (3, 3, False)
    assert invalid.is_error is True


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("tool", "action", "replacement"),
    [
        (
            "controldesk_ecu_diagnostics_link_setup",
            "list_vehicles",
            ("controldesk_ecu_diagnostics_vehicle_manage", "list_vehicles"),
        ),
        (
            "controldesk_ecu_diagnostics_link_setup",
            "list_logical_links",
            ("controldesk_ecu_diagnostics_link_manage", "list_links"),
        ),
        ("controldesk_ecu_diagnostics_vehicle_manage", "list_vehicles", None),
        ("controldesk_ecu_diagnostics_link_manage", "list_links", None),
    ],
)
async def test_deprecated_link_setup_names_its_replacement(mode, tool, action, replacement, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    collection = SimpleNamespace(
        Count=1,
        Item=lambda _: SimpleNamespace(ShortName="N", LongName="", Description="", DisplayName="", IsSelected=False),
    )
    db = SimpleNamespace(VehicleSelection=SimpleNamespace(Vehicles=collection))
    platform = SimpleNamespace(
        Type=27, ActiveDiagnosticsDatabase=db, LogicalLinkSelection=SimpleNamespace(LogicalLinks=collection)
    )
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(tool, {"params": {"action": action, "platform_name": "Diagnostic2"}})

    assert response.is_error is False
    payload = json.loads(response.content[0].text)
    assert payload["count"] == 1
    if replacement is None:
        assert "deprecation" not in payload
    else:
        notice = payload["deprecation"]
        assert notice["code"] == "TOOL_DEPRECATED"
        assert (notice["replacement_tool"], notice["replacement_action"]) == replacement
        assert replacement[0] in notice["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_instrument_assignment_reaches_untyped_com_through_mcp(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    writes = []
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1

    def invoke(_dispid, _lcid, flags, _result, value):
        if flags != pythoncom.INVOKE_PROPERTYPUTREF:
            raise pythoncom.com_error(-2147352573, "Unsupported property invocation", None, None)
        writes.append(value)

    ole.Invoke.side_effect = invoke
    instrument = dynamic.CDispatch(ole, build.DispatchItem())
    instrument.__dict__["TypeString"] = "Display"
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_instrument_signal_manage",
            {"params": {"action": "connect", "instrument_name": "Display1", "variable_path": "Platform()://signal_A"}},
        )

    assert response.is_error is False
    payload = json.loads(response.content[0].text)
    assert payload["connected"] is True
    assert payload["variable_path"] == "Platform()://signal_A"
    assert writes == ["Platform()://signal_A"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_plotter_axis_selection_reaches_mcp_in_both_protocol_modes(mode, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    class Signals:
        def __init__(self):
            self.items = []

        @property
        def Count(self):  # noqa: N802
            return len(self.items)

        def Item(self, index):  # noqa: N802
            return self.items[index]

        def Add(self):  # noqa: N802
            signal = SimpleNamespace(MainVariable=None)
            self.items.append(signal)
            return signal

    class Axes:
        def __init__(self):
            self.items = []

        @property
        def Count(self):  # noqa: N802
            return len(self.items)

        def Item(self, index):  # noqa: N802
            return self.items[index]

        def Add(self):  # noqa: N802
            axis = SimpleNamespace(Signals=Signals())
            self.items.append(axis)
            return axis

    axes = Axes()
    instrument = SimpleNamespace(TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=axes))
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        add_axis = await client.call_tool(
            "controldesk_instrument_signal_manage",
            {
                "params": {
                    "action": "connect",
                    "instrument_name": "Plotter1",
                    "variable_path": "Platform()://signal_A",
                }
            },
        )
        reuse_axis = await client.call_tool(
            "controldesk_instrument_signal_manage",
            {
                "params": {
                    "action": "connect",
                    "instrument_name": "Plotter1",
                    "variable_path": "Platform()://signal_B",
                    "axis_index": 0,
                }
            },
        )

    assert add_axis.is_error is False
    assert reuse_axis.is_error is False
    assert json.loads(add_axis.content[0].text)["connected"] is True
    assert json.loads(reuse_axis.content[0].text)["connected"] is True
    assert len(axes.items) == 1
    assert [signal.MainVariable for signal in axes.items[0].Signals.items] == [
        "Platform()://signal_A",
        "Platform()://signal_B",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unreadable_instrument_connections_reach_mcp_as_an_error(mode, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    class Instrument:
        TypeString = "Display"
        Position = SimpleNamespace(X=0, Y=0, Width=100, Height=50)

        @property
        def MainVariable(self):  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    instruments = SimpleNamespace(Item=lambda _name: Instrument())
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_instrument_query", {"params": {"action": "get_info", "instrument_name": "Display1"}}
        )

    assert response.is_error
    text = response.content[0].text
    payload = json.loads(text)
    assert payload["error_code"] == "COM_DISCONNECTED"
    assert payload["hresult"] == 0x80010108


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_variable_array_disconnect_reaches_untyped_com_through_mcp(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    ole.Invoke.return_value = None
    row = dynamic.CDispatch(ole, build.DispatchItem())
    row.__dict__["MainVariable"] = "Platform()://signal_A"
    rows = SimpleNamespace(Count=1, Item=lambda _index: row)
    instrument = SimpleNamespace(TypeString="Variable Array", Rows=rows)
    app = SimpleNamespace(
        LayoutManagement=SimpleNamespace(
            ActiveLayout=SimpleNamespace(Instruments=SimpleNamespace(Item=lambda _: instrument))
        )
    )
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(
            "controldesk_instrument_signal_manage",
            {
                "params": {
                    "action": "disconnect",
                    "instrument_name": "Array1",
                    "variable_path": "Platform()://signal_A",
                }
            },
        )

    assert response.is_error is False
    assert json.loads(response.content[0].text)["disconnected"] is True
    assert ole.GetIDsOfNames.call_args.args[-1] == "Delete"
    assert [c.args[2] for c in ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_success_outputs_match_published_schemas(mode, monkeypatch):

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.models.measurement import (
        DataLoggerCreateResult,
        MeasurementBookmarkRemoveResult,
        MeasurementConfigureBufferResult,
        MeasurementGetStateResult,
        MeasurementRasterAddResult,
        MeasurementStartResult,
        MeasurementStopResult,
        TriggerRuleRemoveResult,
    )
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import measurement_service

    timestamp = "2024-01-01T00:00:00Z"
    cases = (
        (
            "controldesk_measurement_start",
            "start_measurement",
            {},
            MeasurementStartResult(started=True, platforms_measuring=["VEOS"], timestamp_utc=timestamp),
        ),
        (
            "controldesk_measurement_stop",
            "stop_measurement",
            {},
            MeasurementStopResult(stopped=True, timestamp_utc=timestamp),
        ),
        (
            "controldesk_measurement_manage",
            "configure_buffer",
            {"action": "configure_buffer", "buffer_size_seconds": 10},
            MeasurementConfigureBufferResult(
                configured=True,
                buffer_size_seconds=10,
                warning_enabled=False,
                warning_time_seconds=3,
                timestamp_utc=timestamp,
            ),
        ),
        (
            "controldesk_measurement_query",
            "get_measurement_state",
            {"action": "get_state"},
            MeasurementGetStateResult(state="Measuring", is_measuring=True, timestamp_utc=timestamp),
        ),
        (
            "controldesk_measurement_raster_manage",
            "add_raster",
            {"action": "raster_add", "platform_name": "VEOS", "raster_name": "5ms", "new_raster_name": "5ms_copy"},
            MeasurementRasterAddResult(
                added=True,
                platform_name="VEOS",
                raster_name="5ms_copy",
                original_raster_name="5ms",
                raster_interval_ms=5,
                timestamp_utc=timestamp,
            ),
        ),
        (
            "controldesk_measurement_trigger_manage",
            "remove_trigger_rule",
            {"action": "rule_remove", "rule_name": "trigger"},
            TriggerRuleRemoveResult(removed=True, rule_name="trigger", timestamp_utc=timestamp),
        ),
        (
            "controldesk_measurement_recording_manage",
            "remove_bookmark",
            {"action": "bookmark_remove", "recording_index": 0, "bookmark_index": 0},
            MeasurementBookmarkRemoveResult(removed=True, recording_index=0, bookmark_index=0, timestamp_utc=timestamp),
        ),
        (
            "controldesk_measurement_data_logger_manage",
            "create_data_logger",
            {"action": "create", "platform_name": "MABX3", "logger_name": "logger"},
            DataLoggerCreateResult(
                created=True,
                logger={
                    "platform_name": "MABX3",
                    "logger_name": "logger",
                    "guid": "g",
                    "is_active": False,
                    "is_known": True,
                },
                timestamp_utc=timestamp,
            ),
        ),
    )
    for _, method, _, expected in cases:
        monkeypatch.setattr(measurement_service, method, AsyncMock(return_value=expected))
    monkeypatch.setattr(mcp, "output_schemas", True)  # this test covers the opt-in schemas

    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        for name, method, params, expected in cases:
            assert tools[name].output_schema is not None, name
            result = await client.call_tool(name, {"params": params})
            assert result.is_error is False, (name, result.content)
            assert result.structured_content == {"result": expected.model_dump(mode="json")}
            assert json.loads(result.content[0].text) == expected.model_dump(mode="json")
            getattr(measurement_service, method).assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_variable_read_measurement_warning_is_in_wire_result_and_output_schema(mode, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.models.variable import VariableReadScalarResult
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import variable_service

    expected = VariableReadScalarResult(
        variable_name="Engine_rpm",
        variable_type="Measurement",
        value=None,
        value_format="Converted",
        unit="rpm",
        timestamp_utc="2024-01-01T00:00:00Z",
        warnings=[
            {
                "code": "MEASUREMENT_NOT_RUNNING",
                "message": "Measurement is not running; the measurement signal value is unavailable.",
            }
        ],
    )
    monkeypatch.setattr(mcp, "output_schemas", True)
    monkeypatch.setattr(variable_service, "read_scalar_variable", AsyncMock(return_value=expected))

    async with Client(mcp, mode=mode) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == "controldesk_variable_read")
        response = await client.call_tool(
            "controldesk_variable_read",
            {"params": {"read_type": "scalar", "variable_name": "Engine_rpm"}},
        )

    assert response.is_error is False
    assert json.loads(response.content[0].text) == expected.model_dump(mode="json")
    assert "warnings" in json.dumps(tool.output_schema)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recorder_query_get_condition_is_read_only_and_returns_snapshot(mode, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    condition = SimpleNamespace(Enabled=True, Type=0, TimeLimit=6.6)
    start_condition = SimpleNamespace(Enabled=False, RecordingCycles=1, TriggerDelay=0.0, Trigger=None)
    recorder = SimpleNamespace(StopCondition=condition, StartCondition=start_condition)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    monkeypatch.setattr(mcp, "output_schemas", True)

    async with Client(mcp, mode=mode) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == "controldesk_recorder_query")
        response = await client.call_tool(
            "controldesk_recorder_query",
            {"params": {"action": "get_condition"}},
        )

    assert response.is_error is False
    assert json.loads(response.content[0].text) == {
        "enabled": True,
        "condition_type": "TimeLimit",
        "time_limit_seconds": 6.6,
        "start_condition": {
            "enabled": False,
            "trigger_rule_name": None,
            "trigger_delay_seconds": 0.0,
            "recording_cycles": 1,
        },
    }
    assert tool.annotations.read_only_hint is True
    assert len(tool.description) <= 900
    assert "get_condition" in json.dumps(tool.input_schema)
    assert "RecorderConditionSnapshot" in json.dumps(tool.output_schema)
    assert "StartConditionSnapshot" in json.dumps(tool.output_schema)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_time_limit_condition_reports_previous_settings_and_partial_writes(mode, monkeypatch):
    import json
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    class StopCondition:
        fail = False

        def __init__(self):
            object.__setattr__(self, "Enabled", False)
            object.__setattr__(self, "Type", 0)
            object.__setattr__(self, "TimeLimit", 3600.0)

        def __setattr__(self, name, value):
            if self.fail and name == "Enabled":
                raise RuntimeError(-2147352567, "Exception occurred.")
            object.__setattr__(self, name, value)

    condition = StopCondition()
    app = SimpleNamespace(
        MeasurementDataManagement=SimpleNamespace(MainRecorder=SimpleNamespace(StopCondition=condition))
    )
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    arguments = {"params": {"action": "condition_time_limit", "enabled": True, "time_limit_seconds": 6.6}}
    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        description = tools["controldesk_measurement_trigger_manage"].description
        assert "with_trigger=true" in description
        assert "enabled=false disables the current stop condition without changing its type" in description
        assert "RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN" in description

        success = await client.call_tool("controldesk_measurement_trigger_manage", arguments)
        disabled = await client.call_tool(
            "controldesk_measurement_trigger_manage",
            {"params": {"action": "condition_time_limit", "enabled": False, "time_limit_seconds": 9.9}},
        )
        disabled_state = (condition.Type, condition.TimeLimit, condition.Enabled)
        StopCondition.fail = True
        try:
            failure = await client.call_tool("controldesk_measurement_trigger_manage", arguments)
        finally:
            StopCondition.fail = False

    assert success.is_error is False
    result = json.loads(success.content[0].text)
    assert result["previous"] == {"enabled": False, "condition_type": "TimeLimit", "time_limit_seconds": 3600.0}
    assert {
        "condition_type": result["condition_type"],
        "enabled": result["enabled"],
        "time_limit_seconds": result["time_limit_seconds"],
    } == {
        "condition_type": "TimeLimit",
        "enabled": True,
        "time_limit_seconds": 6.6,
    }
    assert disabled.is_error is False
    disabled_result = json.loads(disabled.content[0].text)
    assert disabled_result["previous"] == {"enabled": True, "condition_type": "TimeLimit", "time_limit_seconds": 6.6}
    assert {
        "condition_type": disabled_result["condition_type"],
        "enabled": disabled_result["enabled"],
        "time_limit_seconds": disabled_result["time_limit_seconds"],
    } == {
        "condition_type": "TimeLimit",
        "enabled": False,
        "time_limit_seconds": 9.9,
    }
    assert disabled_state == (0, 9.9, False)
    assert failure.is_error
    payload = json.loads(failure.content[0].text)
    assert payload["error_code"] == "RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN"
    assert payload["retryable"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_lifecycle_descriptions_state_calibration_ownership(mode):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    start = tools["controldesk_measurement_start"].description
    stop = tools["controldesk_measurement_stop"].description
    assert "starts online calibration if it is not already running" in start
    assert "calibration_stop" in start
    assert "In one 2026-B" not in start
    assert "Online calibration stays started after measurement stops" in stop
    assert "calibration_stop" in stop


class _FakeDataLogger:
    def __init__(self, name: str, *, fail: str | None = None) -> None:
        self.Name = name
        self.GUID = f"guid-{name}"
        self.IsActive = False
        self.IsKnown = True
        self.calls: list[str] = []
        self._fail = fail

    def _call(self, method: str, active: bool | None) -> None:
        self.calls.append(method)
        if self._fail == method:
            raise RuntimeError(-2147352567, "Exception occurred.")
        if active is not None:
            self.IsActive = active

    def Activate(self) -> None:  # noqa: N802
        self._call("Activate", True)

    def Deactivate(self) -> None:  # noqa: N802
        self._call("Deactivate", False)

    def Start(self) -> None:  # noqa: N802
        self._call("Start", None)

    def Stop(self) -> None:  # noqa: N802
        self._call("Stop", None)

    def Remove(self) -> None:  # noqa: N802
        self._call("Remove", None)


class _FakeNamedCollection:
    def __init__(self, items: list) -> None:
        self.items = items

    @property
    def Count(self) -> int:  # noqa: N802
        return len(self.items)

    def Contains(self, name: str) -> bool:  # noqa: N802
        return any(item.Name == name for item in self.items)

    def Item(self, key):  # noqa: N802
        if isinstance(key, int):
            return self.items[key]
        return next(item for item in self.items if item.Name == key)

    def Add(self, name: str):  # noqa: N802
        item = _FakeDataLogger(name)
        self.items.append(item)
        return item


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_data_logger_manage_uses_documented_platform_collections(mode, monkeypatch):
    import json
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    logger = _FakeDataLogger("DL1")
    broken = _FakeDataLogger("Broken", fail="Start")
    platform = SimpleNamespace(Name="MABX3", DataLoggers=_FakeNamedCollection([logger, broken]))
    platforms = _FakeNamedCollection([platform])
    config = SimpleNamespace(DataLoggingPlatforms=platforms)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    tool = "controldesk_measurement_data_logger_manage"

    async def call(**params):
        return await client.call_tool(tool, {"params": params})

    async with Client(mcp, mode=mode) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        schema = json.dumps(tools[tool].input_schema)
        listed = await call(action="list")
        activated = await call(action="activate", platform_name="MABX3", logger_name="DL1")
        created = await call(action="create", platform_name="MABX3", logger_name="DL2")
        duplicate = await call(action="create", platform_name="MABX3", logger_name="DL1")
        missing_platform = await call(action="start", platform_name="VEOS", logger_name="DL1")
        missing_logger = await call(action="start", platform_name="MABX3", logger_name="Nope")
        failed = await call(action="start", platform_name="MABX3", logger_name="Broken")
        legacy_configure = await call(action="configure", platform_name="MABX3", logger_name="DL1")

    assert "output_file_path" not in schema and "file_format" not in schema
    assert "MicroAutoBox III" in tools[tool].description
    assert json.loads(listed.content[0].text)["loggers"][0] == {
        "platform_name": "MABX3",
        "logger_name": "DL1",
        "guid": "guid-DL1",
        "is_active": False,
        "is_known": True,
    }
    assert json.loads(activated.content[0].text)["is_active"] is True
    assert json.loads(created.content[0].text)["logger"]["logger_name"] == "DL2"
    assert logger.calls == ["Activate"]

    def error(result):
        assert result.is_error
        return json.loads(result.content[0].text)

    assert error(duplicate)["error_code"] == "DATA_LOGGER_ALREADY_EXISTS"
    assert error(missing_platform)["error_code"] == "DATA_LOGGER_PLATFORM_NOT_FOUND"
    assert error(missing_logger)["error_code"] == "DATA_LOGGER_NOT_FOUND"
    outcome = error(failed)
    assert outcome["error_code"] == "DATA_LOGGER_OPERATION_OUTCOME_UNKNOWN"
    assert outcome["retryable"] is False
    assert broken.calls == ["Start"]
    assert legacy_configure.is_error


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recorder_config_can_be_read_and_restored(mode, monkeypatch):
    import json
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    recorder = SimpleNamespace(
        BaseFileName="rec1.mf4",
        AutomaticNamingEnabled=True,
        AutomaticNamingStartIndex=4,
        AutomaticNamingMinimumDigits=3,
        AddToExperimentEnabled=True,
        OpenInMeasurementDataPoolEnabled=True,
        WriteToFileEnabled=True,
        AutomaticSignalConfigurationEnabled=True,
        Description="bench",
    )
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    original = dict(vars(recorder))

    async with Client(mcp, mode=mode) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        before = await client.call_tool("controldesk_recorder_query", {"params": {"action": "get_config"}})
        configured = await client.call_tool(
            "controldesk_recorder_main_manage",
            {"params": {"action": "configure", "base_filename": "probe.mf4"}},
        )
        previous = json.loads(configured.content[0].text)["previous"]
        restored = await client.call_tool(
            "controldesk_recorder_main_manage", {"params": {"action": "configure", **previous}}
        )

    query_schema = json.dumps(tools["controldesk_recorder_query"].input_schema)
    assert "get_config" in query_schema
    assert "'get_config'" in tools["controldesk_recorder_query"].description
    assert "'previous'" in tools["controldesk_recorder_main_manage"].description
    config = json.loads(before.content[0].text)
    assert config["base_filename"] == "rec1.mf4"
    assert config["automatic_naming_start_index"] == 4
    assert {key: config[key] for key in previous} == previous
    assert not configured.is_error and json.loads(configured.content[0].text)["base_filename"] == "probe.mf4"
    assert not restored.is_error
    assert vars(recorder) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recorder_start_refusal_is_a_definite_error(mode, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    excepinfo = (0, "ControlDesk", "rec1_003.mf4 already exists. Use the OverwriteExisting option.", None, 0, 0)
    recorder = SimpleNamespace(
        State=0, Start=Mock(side_effect=Exception(-2147352567, "Exception occurred.", excepinfo))
    )
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        response = await client.call_tool("controldesk_recorder_main_start", {"params": {"overwrite_existing": False}})

    assert "RECORDER_START_REFUSED" in tools["controldesk_recorder_main_start"].description
    assert response.is_error
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "RECORDER_START_REFUSED"
    assert payload["retryable"] is False
    assert payload["com_method"] == "Start"
    assert "already exists" in payload["message"]
    assert "still Idling" in payload["recovery_hint"]
    recorder.Start.assert_called_once_with(False, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_file_ingestion_tools_advertise_open_world(mode, monkeypatch):
    from controldesk_mcp.config.toolsets import parse_toolsets
    from controldesk_mcp.server.app import mcp

    file_ingestion_tools = {
        "controldesk_bus_monitor_load_data",
        "controldesk_bus_replay_manage",
        "controldesk_ecu_diagnostics_db_manage",
        "controldesk_ecu_diagnostics_setup",
        "controldesk_layout_io_manage",
        "controldesk_measurement_recording_manage",
        "controldesk_platform_manage",
        "controldesk_project_backup_manage",
        "controldesk_project_experiment_io_manage",
        "controldesk_recorder_config_manage",
    }
    monkeypatch.setattr(mcp, "toolsets", parse_toolsets("all"))
    monkeypatch.setattr(mcp, "read_only", False)
    async with Client(mcp, mode=mode) as client:
        annotations = {tool.name: tool.annotations for tool in (await client.list_tools()).tools}

    assert file_ingestion_tools <= annotations.keys()
    for name in file_ingestion_tools:
        assert annotations[name].open_world_hint is True, name
        assert annotations[name].read_only_hint is False, name
    assert annotations["controldesk_measurement_query"].open_world_hint is False

    monkeypatch.setattr(mcp, "read_only", True)
    async with Client(mcp, mode=mode) as client:
        assert file_ingestion_tools.isdisjoint(tool.name for tool in (await client.list_tools()).tools)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_bookmark_listing_explains_repeated_calls(mode, monkeypatch):
    from controldesk_mcp.config.toolsets import parse_toolsets
    from controldesk_mcp.server.app import mcp

    monkeypatch.setattr(mcp, "toolsets", parse_toolsets("all"))
    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    tool = tools["controldesk_measurement_recording_manage"]
    assert tool.annotations.idempotent_hint is False
    assert "each call adds another bookmark, even with the same title" in tool.description
    assert "check 'bookmark_list' instead of repeating" in tool.description
    assert "indexes shift after a removal" in tool.description


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_bus_logger_query_reports_write_settings(mode, monkeypatch):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    cfg = SimpleNamespace(
        LogFileFullPath="C:\\Logs\\CAN.asc",
        OverwriteMode=False,
        Duration=0.0,
        Continuous=False,
        EnableBusStatistics=True,
        TimeAxis=1,
    )
    logger = SimpleNamespace(Name="CAN Logger", State=0, Activated=True, Configuration=cfg)
    loggers = SimpleNamespace(Count=1, Item=lambda i: [logger][i])
    pba = SimpleNamespace(Loggers=loggers)
    accesses = SimpleNamespace(Item=lambda _i: pba)
    platform = SimpleNamespace(CANBusSystem=SimpleNamespace(PhysicalBusAccesses=accesses))
    system = SimpleNamespace(BusPlatforms=SimpleNamespace(Item=lambda _i: platform))
    app = SimpleNamespace(BusNavigator=SimpleNamespace(Systems=SimpleNamespace(Item=lambda _i: system)))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    base = {"system_index": 1, "bus_type": "CAN"}

    async with Client(mcp, mode=mode) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        state = await client.call_tool(
            "controldesk_bus_logger_query", {"params": {**base, "action": "get_state", "logger_name": "CAN Logger"}}
        )
        listed = await client.call_tool("controldesk_bus_logger_query", {"params": {**base, "action": "list"}})

    assert "overwrite_existing" in tools["controldesk_bus_logger_query"].description
    settings = json.loads(state.content[0].text)["settings"]
    assert settings["overwrite_existing"] is False
    assert settings["enable_bus_statistics"] is True
    assert settings["time_axis_mode"] == "Relative"
    assert settings["file_rolling_enabled"] is None
    assert any("FileRollingEnabled" in w for w in json.loads(state.content[0].text)["warnings"])
    page = json.loads(listed.content[0].text)
    assert page["loggers"][0]["settings"] == settings
    assert page["warnings"] == json.loads(state.content[0].text)["warnings"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_paginated_output_preserves_page_metadata(mode, monkeypatch):

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.models.measurement import MeasurementListSignalsResult
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import measurement_service

    monkeypatch.setattr(
        measurement_service,
        "list_signals",
        AsyncMock(return_value=MeasurementListSignalsResult(total_count=2, signals=[{"name": "a"}, {"name": "b"}])),
    )
    async with Client(mcp, mode=mode) as client:
        await client.list_tools()
        result = await client.call_tool(
            "controldesk_measurement_query",
            {"params": {"action": "list_signals", "limit": 1, "offset": 0}},
        )

    assert result.is_error is False
    page = json.loads(result.content[0].text)
    assert page["signals"] == [{"name": "a"}]
    assert page["total_count"] == 2
    assert page["has_more"] is True
    assert page["next_offset"] == 1
    assert json.loads(result.content[0].text) == page


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_raster_list_preserves_nonperiodic_intervals_and_pagination(mode, monkeypatch):
    import json
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.com_bridge.domains.measurement_com import list_rasters
    from controldesk_mcp.models.measurement import MeasurementRasterListResult
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import measurement_service

    rasters = [
        SimpleNamespace(Name="ID: 1041", SamplingPeriod=-1.0),
        SimpleNamespace(Name="10ms_copy", SamplingPeriod=0.01, OriginalRaster=SimpleNamespace(Name="10ms")),
    ]
    platform = SimpleNamespace(Name="Receiver Node", Rasters=SimpleNamespace(Count=2, Item=rasters.__getitem__))
    config = SimpleNamespace(Platforms=SimpleNamespace(Count=1, Item=lambda index: platform))
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config))
    monkeypatch.setattr(
        measurement_service,
        "list_rasters",
        AsyncMock(return_value=MeasurementRasterListResult(**list_rasters(app))),
    )

    async with Client(mcp, mode=mode) as client:
        first = await client.call_tool(
            "controldesk_measurement_raster_manage",
            {"params": {"action": "raster_list", "limit": 1}},
        )
        second = await client.call_tool(
            "controldesk_measurement_raster_manage",
            {"params": {"action": "raster_list", "limit": 1, "offset": 1}},
        )

    assert first.is_error is False
    assert second.is_error is False
    page = json.loads(first.content[0].text)
    assert page["rasters"] == [
        {
            "platform_name": "Receiver Node",
            "raster_name": "ID: 1041",
            "raster_interval_ms": None,
            "is_additional": False,
            "original_raster": None,
        }
    ]
    assert page["total_rasters"] == 2
    assert page["has_more"] is True
    assert page["next_offset"] == 1
    last_page = json.loads(second.content[0].text)
    assert last_page["rasters"] == [
        {
            "platform_name": "Receiver Node",
            "raster_name": "10ms_copy",
            "raster_interval_ms": 10.0,
            "is_additional": True,
            "original_raster": "10ms",
        }
    ]
    assert last_page["total_rasters"] == 2
    assert last_page["has_more"] is False
    assert last_page["next_offset"] is None
    assert json.loads(first.content[0].text) == page
    assert json.loads(second.content[0].text) == last_page


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_measurement_action_error_remains_a_tool_error_with_schema(mode):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        await client.list_tools()
        result = await client.call_tool(
            "controldesk_measurement_manage",
            {"params": {"action": "signal_add"}},
        )

    assert result.is_error is True
    assert "MISSING_PARAM" in result.content[0].text
    assert "connection_path" in result.content[0].text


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
    assert "raster_interval_ms" in text
    assert "Extra inputs" in text
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("tool", ["controldesk_measurement_start", "controldesk_measurement_stop"])
async def test_measurement_dry_run_previews_without_changing_state(mode, tool, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    mdm = MagicMock(IsMeasuring=False)
    mdm.MeasurementConfiguration = SimpleNamespace(Signals=SimpleNamespace(Count=1))
    platform = SimpleNamespace(Name="Platform", ConnectionState=0, MeasurementState=0)
    platforms = SimpleNamespace(Count=1, Item=lambda index: platform)
    app = SimpleNamespace(MeasurementDataManagement=mdm, ActiveExperiment=SimpleNamespace(Platforms=platforms))
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args, **kwargs):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    async with Client(mcp, mode=mode) as client:
        schema = next(t for t in (await client.list_tools()).tools if t.name == tool).input_schema
        response = await client.call_tool(tool, {"params": {"dry_run": True}})

    assert response.is_error is False
    payload = json.loads(response.content[0].text)
    assert payload["dry_run"] is True
    assert payload["would_execute"] is tool.endswith("start")
    assert payload["current_state"]["measuring"] is False
    mdm.Start.assert_not_called()
    mdm.Stop.assert_not_called()
    params_schema = schema["properties"]["params"]
    if "$ref" in params_schema:
        params_schema = schema["$defs"][params_schema["$ref"].rsplit("/", 1)[-1]]
    assert "dry_run" in params_schema["properties"]


_BUS_CLEAR_TOOLS = [
    ("controldesk_bus_logger_admin_manage", "Loggers", "logger_name"),
    ("controldesk_bus_monitor_manage", "Monitors", "monitor_name"),
    ("controldesk_bus_replay_admin_manage", "Replays", "replay_name"),
]


class _BusCollection:
    def __init__(self, names):
        from unittest.mock import Mock

        self.names = list(names)
        self.Clear = Mock()
        self.Remove = Mock()

    @property
    def Count(self):  # noqa: N802 - COM member name
        return len(self.names)

    def Item(self, index):  # noqa: N802 - COM member name
        from types import SimpleNamespace

        return SimpleNamespace(Name=self.names[index])


def _patch_bus_collection(monkeypatch, attribute, names):
    from types import SimpleNamespace

    from controldesk_mcp import com_bridge

    collection = _BusCollection(names)
    pba = SimpleNamespace(Name="PhysicalBusAccess-A", **{attribute: collection})
    access_targets = [pba]
    accesses = SimpleNamespace(Item=lambda _i: access_targets[0])
    platform = SimpleNamespace(CANBusSystem=SimpleNamespace(PhysicalBusAccesses=accesses))
    system = SimpleNamespace(BusPlatforms=SimpleNamespace(Item=lambda _i: platform))
    app = SimpleNamespace(
        BusNavigator=SimpleNamespace(Systems=SimpleNamespace(Item=lambda _i: system)),
        ActiveProject=SimpleNamespace(Name="PreviewFixture", DirectoryName=r"C:\PreviewFixture"),
        ActiveExperiment=SimpleNamespace(Name="Default"),
    )
    collection.preview_app = app
    collection.preview_target = pba
    collection.preview_access_targets = access_targets
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    return collection


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("tool", "attribute", "_name_field"), _BUS_CLEAR_TOOLS)
async def test_bus_clear_all_preview_token_guards_execution(mode, tool, attribute, _name_field, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    collection = _patch_bus_collection(monkeypatch, attribute, ["A", "B"])
    base = {"action": "clear_all", "system_index": 0, "bus_type": "CAN"}

    async with Client(mcp, mode=mode) as client:
        preview = await client.call_tool(tool, {"params": {**base, "dry_run": True}})
        token = json.loads(preview.content[0].text)["preview_token"]
        collection.names.append("C")
        stale = await client.call_tool(tool, {"params": {**base, "confirm": True, "preview_token": token}})
        collection.Clear.assert_not_called()
        fresh = json.loads((await client.call_tool(tool, {"params": {**base, "dry_run": True}})).content[0].text)[
            "preview_token"
        ]
        executed = await client.call_tool(tool, {"params": {**base, "confirm": True, "preview_token": fresh}})

    assert preview.is_error is False
    payload = json.loads(preview.content[0].text)
    assert payload["affected_items"] == ["A", "B"]
    assert payload["affected_count"] == 2
    assert payload["dry_run"] is True
    assert stale.is_error is True
    stale_payload = json.loads(stale.content[0].text)
    assert stale_payload["error_code"] == "PREVIEW_STALE"
    assert stale_payload["retryable"] is False
    assert executed.is_error is False
    collection.Clear.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("tool", "attribute", "_name_field"), _BUS_CLEAR_TOOLS)
@pytest.mark.parametrize("identity", ["project_context", "experiment_context", "bus_access"])
async def test_bus_preview_token_rejects_same_names_on_different_target(
    mode, tool, attribute, _name_field, identity, monkeypatch
):
    from types import SimpleNamespace

    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    collection = _patch_bus_collection(monkeypatch, attribute, ["A", "B"])
    base = {"action": "clear_all", "system_index": 0, "bus_type": "CAN"}

    async with Client(mcp, mode=mode) as client:
        preview = await client.call_tool(tool, {"params": {**base, "dry_run": True}})
        token = json.loads(preview.content[0].text)["preview_token"]
        if identity == "project_context":
            collection.preview_app.ActiveProject.DirectoryName = r"C:\DifferentProject"
        elif identity == "experiment_context":
            collection.preview_app.ActiveExperiment.Name = "DifferentExperiment"
        else:
            replacement = _BusCollection(["A", "B"])
            replacement_target = SimpleNamespace(Name="PhysicalBusAccess-B", **{attribute: replacement})
            collection.preview_access_targets[0] = replacement_target
        rejected = await client.call_tool(tool, {"params": {**base, "confirm": True, "preview_token": token}})

    assert rejected.is_error is True
    payload = json.loads(rejected.content[0].text)
    assert payload["error_code"] == "PREVIEW_STALE"
    assert payload["retryable"] is False
    collection.Clear.assert_not_called()
    if identity == "bus_access":
        replacement.Clear.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("tool", "attribute", "_name_field"), _BUS_CLEAR_TOOLS)
async def test_bus_preview_requires_stable_access_identity(mode, tool, attribute, _name_field, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    collection = _patch_bus_collection(monkeypatch, attribute, ["A", "B"])
    del collection.preview_target.Name
    base = {"action": "clear_all", "system_index": 0, "bus_type": "CAN", "dry_run": True}

    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(tool, {"params": base})

    assert response.is_error is True
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "BRIDGE_PRECONDITION"
    assert "does not expose a stable identity" in payload["message"]
    collection.Clear.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("tool", "attribute", "name_field"), _BUS_CLEAR_TOOLS)
@pytest.mark.parametrize("preview_args", [{"dry_run": True}, {"preview_token": "0123456789abcdef"}])
async def test_bus_preview_args_on_other_actions_change_nothing(
    mode, tool, attribute, name_field, preview_args, monkeypatch
):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    collection = _patch_bus_collection(monkeypatch, attribute, ["A"])
    params = {"action": "remove", "system_index": 0, "bus_type": "CAN", name_field: "A", **preview_args}

    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool(tool, {"params": params})

    assert response.is_error is True
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "Nothing was changed" in payload["message"]
    collection.Remove.assert_not_called()
    collection.Clear.assert_not_called()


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
async def test_misplaced_dry_run_cannot_execute_destructive_tool(mode, monkeypatch):
    from controldesk_mcp.models.application import AppQuitResult
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service = AsyncMock(return_value=AppQuitResult(timestamp_utc="2024-01-01T00:00:00Z"))
    preview_service = AsyncMock()
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    monkeypatch.setattr(application_service, "dry_run_quit_application", preview_service)
    server = MCPServer(name="application-outer-input-contract")
    server.tool(name="app_stop")(stop_controldesk)

    async with Client(server, mode=mode) as client:
        (tool,) = (await client.list_tools()).tools
        result = await client.call_tool("app_stop", {"params": {}, "dry_run": True})

    quit_service.assert_not_awaited()
    preview_service.assert_not_awaited()
    assert tool.input_schema["additionalProperties"] is False
    assert result.is_error is True
    assert "dry_run" in result.content[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_hardware_clear_actions_do_not_force_driver_reset_by_default(mode, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    management = MagicMock()
    app = SimpleNamespace(PlatformManagement=management)
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args, **kwargs):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    tool_name = "controldesk_platform_hardware_manage"
    async with Client(mcp, mode=mode) as client:
        schema = next(t for t in (await client.list_tools()).tools if t.name == tool_name).input_schema
        clear = await client.call_tool(tool_name, {"params": {"action": "clear_registered", "confirm": True}})
        refresh = await client.call_tool(tool_name, {"params": {"action": "refresh_interface_connections"}})

    assert clear.is_error is False
    assert refresh.is_error is False
    management.ClearSystem.assert_called_once_with(False)
    management.RefreshInterfaceConnections.assert_called_once_with(False)
    params_schema = schema["properties"]["params"]
    if "$ref" in params_schema:
        params_schema = schema["$defs"][params_schema["$ref"].rsplit("/", 1)[-1]]
    assert params_schema["properties"]["force_driver_reset"]["default"] is False


class _RegisteredPlatforms:
    def __init__(self, names):
        self.names = list(names)

    @property
    def Count(self):  # noqa: N802 - COM member name
        return len(self.names)

    def Item(self, index):  # noqa: N802 - COM member name
        from types import SimpleNamespace

        return SimpleNamespace(UniqueName=self.names[index])


def _patch_platform_management(monkeypatch, names):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from controldesk_mcp import com_bridge

    management = SimpleNamespace(
        RecentPlatformConfiguration=_RegisteredPlatforms(names),
        ClearSystem=Mock(),
        RefreshInterfaceConnections=Mock(),
        RefreshPlatformConfiguration=Mock(),
    )
    app = SimpleNamespace(PlatformManagement=management)
    monkeypatch.setattr(com_bridge, "get_connection", lambda: SimpleNamespace(get_app=lambda: app))

    async def dispatch_fake(fn, *args, **kwargs):
        return fn(*args)

    monkeypatch.setattr(com_bridge, "dispatch", dispatch_fake)
    return management


_CONFIRM_SCHEMA_TOOLS = [
    ("controldesk_bus_logger_admin_manage", "clear_all", "bus", "Loggers"),
    ("controldesk_bus_monitor_manage", "clear_all", "bus", "Monitors"),
    ("controldesk_bus_replay_admin_manage", "clear_all", "bus", "Replays"),
    ("controldesk_platform_hardware_manage", "clear_registered", "platform", ""),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(("tool", "action", "kind", "collection"), _CONFIRM_SCHEMA_TOOLS)
async def test_destructive_confirm_contract_in_schema_and_wire(mode, tool, action, kind, collection, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    if kind == "platform":
        management = _patch_platform_management(monkeypatch, ["SCALEXIO_1"])
        mutation = management.ClearSystem
        base = {"action": action}
    else:
        bus_collection = _patch_bus_collection(monkeypatch, collection, ["item-a"])
        mutation = bus_collection.Clear
        base = {"action": action, "system_index": 0, "bus_type": "CAN"}

    async with Client(mcp, mode=mode) as client:
        listed = next(item for item in (await client.list_tools()).tools if item.name == tool)
        params_ref = listed.input_schema["properties"]["params"]["$ref"]
        params_schema = listed.input_schema["$defs"][params_ref.rsplit("/", 1)[-1]]
        conditional = params_schema["allOf"][0]
        assert conditional["if"]["properties"]["action"]["const"] == action
        alternatives = conditional["then"]["anyOf"]
        assert alternatives == [
            {"properties": {"dry_run": {"const": True}}, "required": ["dry_run"]},
            {"properties": {"confirm": {"const": True}}, "required": ["confirm"]},
        ]

        missing = await client.call_tool(tool, {"params": base})
        false = await client.call_tool(tool, {"params": {**base, "confirm": False}})
        wrong_type = await client.call_tool(tool, {"params": {**base, "confirm": "true"}})
        mutation.assert_not_called()
        confirmed = await client.call_tool(tool, {"params": {**base, "confirm": True}})

    assert wrong_type.is_error is True
    assert mutation.call_count == 1
    if kind == "bus":
        assert json.loads(missing.content[0].text)["cleared"] is False
        assert json.loads(false.content[0].text)["cleared"] is False
    else:
        assert json.loads(missing.content[0].text)["error_code"] == "MISSING_PARAM"
        assert json.loads(false.content[0].text)["cleared"] is False
    assert confirmed.is_error is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("action", "other_action", "method"),
    [
        ("clear_registered", "refresh_interface_connections", "ClearSystem"),
        ("refresh_interface_connections", "clear_registered", "RefreshInterfaceConnections"),
    ],
)
async def test_hardware_preview_token_guards_execution(mode, action, other_action, method, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    management = _patch_platform_management(monkeypatch, ["SCALEXIO_1", "VEOS_1"])
    mutation = getattr(management, method)
    tool = "controldesk_platform_hardware_manage"

    async def token(for_action):
        response = await client.call_tool(tool, {"params": {"action": for_action, "dry_run": True}})
        return json.loads(response.content[0].text)

    async with Client(mcp, mode=mode) as client:
        preview = await token(action)
        management.RecentPlatformConfiguration.names.append("DS1202_1")
        stale = await client.call_tool(
            tool, {"params": {"action": action, "confirm": True, "preview_token": preview["preview_token"]}}
        )
        other = await token(other_action)
        crossed = await client.call_tool(
            tool, {"params": {"action": action, "confirm": True, "preview_token": other["preview_token"]}}
        )
        mutation.assert_not_called()
        fresh = await token(action)
        executed = await client.call_tool(
            tool, {"params": {"action": action, "confirm": True, "preview_token": fresh["preview_token"]}}
        )

    assert preview["affected_items"] == ["SCALEXIO_1", "VEOS_1"]
    assert preview["affected_count"] == 2
    assert preview["dry_run"] is True
    for rejected in (stale, crossed):
        assert rejected.is_error is True
        payload = json.loads(rejected.content[0].text)
        assert payload["error_code"] == "PREVIEW_STALE"
        assert payload["retryable"] is False
    assert executed.is_error is False
    mutation.assert_called_once_with(False)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    ("action", "method"),
    [("clear_registered", "ClearSystem"), ("refresh_interface_connections", "RefreshInterfaceConnections")],
)
async def test_hardware_preview_token_guards_force_driver_reset(mode, action, method, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    management = _patch_platform_management(monkeypatch, ["SCALEXIO_1"])
    mutation = getattr(management, method)
    tool = "controldesk_platform_hardware_manage"
    base = {"action": action}

    async with Client(mcp, mode=mode) as client:
        preview = await client.call_tool(tool, {"params": {**base, "dry_run": True, "force_driver_reset": False}})
        payload = json.loads(preview.content[0].text)
        assert "force_driver_reset=false" in payload["target"]
        assert "fail if other applications are connected" in payload["message"]
        rejected = await client.call_tool(
            tool,
            {
                "params": {
                    **base,
                    "confirm": True,
                    "force_driver_reset": True,
                    "preview_token": payload["preview_token"],
                }
            },
        )
        mutation.assert_not_called()
        forced_preview = await client.call_tool(tool, {"params": {**base, "dry_run": True, "force_driver_reset": True}})
        forced = json.loads(forced_preview.content[0].text)
        assert "force_driver_reset=true" in forced["target"]
        assert "force-reset the device driver" in forced["message"]
        executed = await client.call_tool(
            tool,
            {
                "params": {
                    **base,
                    "confirm": True,
                    "force_driver_reset": True,
                    "preview_token": forced["preview_token"],
                }
            },
        )

    assert rejected.is_error is True
    rejected_payload = json.loads(rejected.content[0].text)
    assert rejected_payload["error_code"] == "PREVIEW_STALE"
    assert rejected_payload["retryable"] is False
    assert executed.is_error is False
    mutation.assert_called_once_with(True)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_refresh_interface_connections_confirm(mode, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    management = _patch_platform_management(monkeypatch, ["SCALEXIO_1"])
    tool = "controldesk_platform_hardware_manage"
    base = {"action": "refresh_interface_connections"}

    async with Client(mcp, mode=mode) as client:
        aborted = json.loads((await client.call_tool(tool, {"params": {**base, "confirm": False}})).content[0].text)
        management.RefreshInterfaceConnections.assert_not_called()
        unconfirmed = json.loads((await client.call_tool(tool, {"params": base})).content[0].text)
        confirmed = json.loads((await client.call_tool(tool, {"params": {**base, "confirm": True}})).content[0].text)

    assert aborted["refreshed"] is False
    assert unconfirmed["refreshed"] is True
    assert "confirm=true" in unconfirmed["warning"]
    assert confirmed["refreshed"] is True
    assert confirmed.get("warning") is None
    assert management.RefreshInterfaceConnections.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("preview_args", [{"dry_run": True}, {"preview_token": "0123456789abcdef"}])
async def test_hardware_preview_args_on_other_actions_change_nothing(mode, preview_args, monkeypatch):
    import controldesk_mcp.server.registry  # noqa: F401
    from controldesk_mcp.server.app import mcp

    management = _patch_platform_management(monkeypatch, ["SCALEXIO_1"])
    params = {"action": "refresh_configuration", **preview_args}

    async with Client(mcp, mode=mode) as client:
        response = await client.call_tool("controldesk_platform_hardware_manage", {"params": params})

    assert response.is_error is True
    payload = json.loads(response.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "Nothing was changed" in payload["message"]
    management.RefreshPlatformConfiguration.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_verified_zero_based_indexes_reject_negative_values(mode, monkeypatch):
    from controldesk_mcp import com_bridge
    from controldesk_mcp.server.app import mcp

    names = {"system_index", "bus_platform_index", "physical_bus_access_index", "recording_index", "bookmark_index"}

    def fail_dispatch(*args, **kwargs):
        raise AssertionError("validation must reject the input before COM dispatch")

    monkeypatch.setattr(com_bridge, "dispatch", fail_dispatch)
    async with Client(mcp, mode=mode) as client:
        tools = (await client.list_tools()).tools
        rejected = await client.call_tool(
            "controldesk_bus_monitor_query", {"params": {"action": "list", "system_index": -1}}
        )
        registry = await client.call_tool(
            "controldesk_platform_hardware_manage", {"params": {"action": "get_registered_info", "index": -1}}
        )

    published = []
    for tool in tools:
        for definition in [tool.input_schema, *tool.input_schema.get("$defs", {}).values()]:
            for name, prop in definition.get("properties", {}).items():
                if name in names or (tool.name == "controldesk_platform_hardware_manage" and name == "index"):
                    variants = [prop, *prop.get("anyOf", [])]
                    published.append((tool.name, name, any(v.get("minimum") == 0 for v in variants)))
    assert len(published) >= 55
    assert [entry for entry in published if not entry[2]] == []
    assert rejected.is_error is True
    assert "system_index" in rejected.content[0].text
    assert registry.is_error is True
    assert "index" in registry.content[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_params_may_be_omitted_only_when_every_field_is_optional(mode):
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        tools = (await client.list_tools()).tools
        omitted = await client.call_tool("controldesk_app_get_logs", {})
        still_required = await client.call_tool("controldesk_variable_read", {})

    optional, required = [], []
    for tool in tools:
        params = tool.input_schema.get("properties", {}).get("params")
        if params is None:
            continue
        inner = tool.input_schema["$defs"][params["$ref"].rsplit("/", 1)[-1]]
        outer_required = "params" in tool.input_schema.get("required", [])
        (required if inner.get("required") else optional).append((tool.name, outer_required))
    assert len(optional) >= 17
    assert [name for name, outer_required in optional if outer_required] == []
    assert [name for name, outer_required in required if not outer_required] == []
    assert omitted.is_error is False
    assert still_required.is_error is True
    assert "params" in still_required.content[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_all_outer_tool_schemas_forbid_unknown_arguments(mode):
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        tools = (await client.list_tools()).tools
        valid = await client.call_tool("controldesk_app_get_logs", {})
        invalid = await client.call_tool("controldesk_app_get_logs", {"unexpected": True})

    assert tools
    assert all(tool.input_schema.get("additionalProperties") is False for tool in tools)
    assert not valid.is_error
    assert invalid.is_error
    assert "unexpected" in invalid.content[0].text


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
@pytest.mark.parametrize(
    ("arguments", "parameter"),
    [
        ({"params": {"dry_run": "false"}}, "params.dry_run"),
        ({"params": {"dry_run": 0}}, "params.dry_run"),
        ({"params": '{"dry_run": false}'}, "params"),
    ],
)
async def test_schema_invalid_types_are_not_coerced_into_mutations(mode, arguments, parameter, monkeypatch):

    from controldesk_mcp.models.application import AppQuitResult
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service = AsyncMock(return_value=AppQuitResult(timestamp_utc="2024-01-01T00:00:00Z"))
    preview_service = AsyncMock()
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    monkeypatch.setattr(application_service, "dry_run_quit_application", preview_service)
    server = MCPServer(name="application-strict-types")
    server.tool(name="app_stop")(stop_controldesk)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("app_stop", arguments)

    quit_service.assert_not_awaited()
    preview_service.assert_not_awaited()
    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert payload["retryable"] is False
    assert payload["detail"].startswith(f"{parameter}:")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_strict_validation_accepts_schema_valid_json_values(mode):
    from enum import Enum

    from pydantic import Field

    from controldesk_mcp.models.base import ToolInput

    class Color(str, Enum):
        RED = "red"

    class Item(ToolInput):
        name: str = Field(description="Item name, e.g. 'a'.")

    class Params(ToolInput):
        color: Color = Field(description="Color, e.g. 'red'.")
        ratio: float = Field(description="Ratio, e.g. 1.5.")
        label: str | None = Field(default=None, description="Optional label, e.g. 'x'.")
        items: list[Item] = Field(default_factory=list, description="Items, e.g. [{'name': 'a'}].")

    received = []
    server = MCPServer(name="strict-valid-values")

    def echo(params: Params) -> str:
        received.append(params)
        return "ok"

    server.tool(name="echo")(echo)
    async with Client(server, mode=mode) as client:
        result = await client.call_tool(
            "echo", {"params": {"color": "red", "ratio": 2, "label": None, "items": [{"name": "a"}]}}
        )

    assert result.is_error is False
    (params,) = received
    assert params.color is Color.RED
    assert params.ratio == 2.0
    assert params.items[0].name == "a"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("is_async", [False, True])
async def test_error_envelope_is_reported_as_machine_readable_tool_error(mode, is_async):

    from controldesk_mcp.models.errors import ErrorEnvelope

    server = MCPServer(name="domain-error-contract")

    def domain_failure() -> ErrorEnvelope:
        return ErrorEnvelope(
            error_code="DOMAIN_FAILURE",
            category="PRECONDITION",
            message="The required application state is unavailable.",
            retryable=False,
            recovery_hint="Connect to the target before retrying.",
        )

    async def async_domain_failure() -> ErrorEnvelope:
        return domain_failure()

    server.tool(name="domain_failure")(async_domain_failure if is_async else domain_failure)
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("domain_failure", {})

    assert result.is_error is True
    text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
    payload = json.loads(text)
    assert payload["error_code"] == "DOMAIN_FAILURE"
    assert payload["category"] == "PRECONDITION"
    assert payload["retryable"] is False
    assert payload["recovery_hint"] == "Connect to the target before retrying."


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_retryable_errors_from_state_changing_tools_report_unknown_outcome(mode):

    from controldesk_mcp.models.errors import ErrorEnvelope
    from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo

    def disconnected() -> ErrorEnvelope:
        return ErrorEnvelope(
            error_code="COM_DISCONNECTED",
            category="CONNECTION",
            message="ControlDesk disconnected.",
            retryable=True,
            recovery_hint="Call controldesk_app_start_or_attach.",
        )

    server = MCPServer(name="mutation-retry-contract")
    server.tool(name="mutate")(disconnected)
    server.tool(name="read", annotations=AnnotationInfo(read_only=True))(disconnected)
    server.tool(name="set", annotations=AnnotationInfo(idempotent=True))(disconnected)
    async with Client(server, mode=mode) as client:
        payloads = {
            name: json.loads((await client.call_tool(name, {})).content[0].text) for name in ("mutate", "read", "set")
        }

    mutate = payloads["mutate"]
    assert mutate["error_code"] == "COM_DISCONNECTED"
    assert mutate["retryable"] is False
    assert "inspect" in mutate["recovery_hint"].lower()
    assert mutate["recovery_hint"].endswith("Call controldesk_app_start_or_attach.")
    assert payloads["read"]["retryable"] is True
    assert payloads["set"]["retryable"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_domain_error_is_json_over_stdio(mode):
    import os
    import sys
    import tempfile

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = dict(os.environ)
    env.pop("CONTROLDESK_VERSION", None)
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "controldesk_mcp.main"],
        cwd=os.getcwd(),
        env=env,
    )
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr:
        async with stdio_client(server, errlog=stderr) as (read, write), ClientSession(read, write) as session:
            if mode == "legacy":
                await session.initialize()
            else:
                await session.discover()
            result = await session.call_tool("controldesk_layout_query", {"params": {"action": "get_info"}})

    assert result.is_error
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "MISSING_PARAM"
    assert payload["retryable"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unrelated_sdk_tool_errors_keep_their_original_behavior(mode):
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer(name="other-tool-error")

    @server.tool(name="custom_failure")
    async def custom_failure() -> str:
        raise ToolError("A deliberate SDK failure")

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("custom_failure", {})

    assert result.is_error
    assert result.content[0].text == "Error executing tool custom_failure: A deliberate SDK failure"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unexpected_failure_reports_non_retryable_unknown_outcome(mode):

    effects = []
    secret = "sensitive-exception-detail"
    server = MCPServer(name="unexpected-outcome-contract")

    @server.tool(name="mutate")
    async def mutate() -> str:
        effects.append("attempted")
        raise RuntimeError(secret)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("mutate", {})

    assert effects == ["attempted"]
    assert result.is_error
    assert secret not in result.content[0].text
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "TOOL_OUTCOME_UNKNOWN"
    assert payload["retryable"] is False
    assert "unknown" in payload["message"].lower()
    assert "state" in payload["recovery_hint"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_invalid_output_after_mutation_reports_unknown_outcome(mode):

    effects = []
    server = MCPServer(name="invalid-output-contract")

    @server.tool(name="mutate")
    async def mutate() -> int:
        effects.append("attempted")
        return "invalid output"  # type: ignore[return-value]

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("mutate", {})

    assert effects == ["attempted"]
    assert result.is_error
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "TOOL_OUTCOME_UNKNOWN"
    assert payload["retryable"] is False
    assert "invalid output" not in result.content[0].text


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


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_app_get_logs_pages_through_mcp(mode, monkeypatch, tmp_path):
    import os

    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import app_get_logs

    server = MCPServer(name="application-logs-contract")
    server.tool(name="controldesk_app_get_logs", annotations={"readOnlyHint": True})(app_get_logs)
    for index in range(3):
        path = tmp_path / f"ControlDesk.{index}.log"
        path.write_text("log", encoding="utf-8")
        os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))
    monkeypatch.setattr(application_service, "_discover_candidate_log_folders", lambda: [tmp_path])

    async with Client(server, mode=mode) as client:
        (tool,) = (await client.list_tools()).tools
        result = await client.call_tool("controldesk_app_get_logs", {"params": {"limit": 2, "offset": 2}})
        invalid = await client.call_tool("controldesk_app_get_logs", {"params": {"offset": -1}})

    assert "offset" in tool.input_schema["$defs"]["AppGetLogsInput"]["properties"]
    assert result.is_error is False
    page = json.loads(result.content[0].text)
    assert [entry["name"] for entry in page["files"]] == ["ControlDesk.0.log"]
    assert (page["offset"], page["total_available"], page["has_more"], page["next_offset"]) == (2, 3, False, None)
    assert invalid.is_error is True
