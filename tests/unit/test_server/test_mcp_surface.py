"""MCP surface snapshot test — asserts the exact registered tools, resources, and prompts.

This test catches undocumented inventory drift: any tool, resource, or prompt that is
added or removed will cause it to fail, enforcing that docs and CI stay in sync.

Run without a live ControlDesk installation; no COM connection is made.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest
from mcp import Client, ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo

# ── Expected inventory (generated from the live server; update intentionally) ──

EXPECTED_TOOLS: frozenset[str] = frozenset(
    {
        "controldesk_app_discover",
        "controldesk_app_get_logs",
        "controldesk_app_start_or_attach",
        "controldesk_app_stop",
        "controldesk_app_window_manage",
        "controldesk_bus_filter_configure",
        "controldesk_bus_filter_create",
        "controldesk_bus_filter_manage",
        "controldesk_bus_logger_admin_manage",
        "controldesk_bus_logger_configure",
        "controldesk_bus_logger_create",
        "controldesk_bus_logger_manage",
        "controldesk_bus_logger_query",
        "controldesk_bus_logging_discover",
        "controldesk_bus_monitor_configure",
        "controldesk_bus_monitor_create",
        "controldesk_bus_monitor_discover",
        "controldesk_bus_monitor_load_data",
        "controldesk_bus_monitor_manage",
        "controldesk_bus_monitor_query",
        "controldesk_bus_monitor_save",
        "controldesk_bus_replay_admin_manage",
        "controldesk_bus_replay_configure",
        "controldesk_bus_replay_create",
        "controldesk_bus_replay_discover",
        "controldesk_bus_replay_manage",
        "controldesk_bus_replay_query",
        "controldesk_calibration_discover",
        "controldesk_calibration_manage",
        "controldesk_calibration_page_manage",
        "controldesk_calibration_query",
        "controldesk_calibration_start",
        "controldesk_calibration_stop",
        "controldesk_ecu_diagnostics_db_manage",
        "controldesk_ecu_diagnostics_discover",
        "controldesk_ecu_diagnostics_link_manage",
        "controldesk_ecu_diagnostics_link_setup",
        "controldesk_ecu_diagnostics_setup",
        "controldesk_ecu_diagnostics_vehicle_manage",
        "controldesk_instrument_discover",
        "controldesk_instrument_list",
        "controldesk_instrument_manage",
        "controldesk_instrument_query",
        "controldesk_instrument_signal_manage",
        "controldesk_layout_discover",
        "controldesk_layout_io_manage",
        "controldesk_layout_list",
        "controldesk_layout_manage",
        "controldesk_layout_query",
        "controldesk_measurement_data_logger_manage",
        "controldesk_measurement_discover",
        "controldesk_measurement_manage",
        "controldesk_measurement_query",
        "controldesk_measurement_raster_manage",
        "controldesk_measurement_recording_manage",
        "controldesk_measurement_start",
        "controldesk_measurement_stop",
        "controldesk_measurement_trigger_manage",
        "controldesk_platform_admin_manage",
        "controldesk_platform_connect",
        "controldesk_platform_disconnect",
        "controldesk_platform_discover",
        "controldesk_platform_hardware_manage",
        "controldesk_platform_manage",
        "controldesk_platform_query",
        "controldesk_project_backup_manage",
        "controldesk_project_discover",
        "controldesk_project_experiment_io_manage",
        "controldesk_project_experiment_manage",
        "controldesk_project_list_recent",
        "controldesk_project_manage",
        "controldesk_project_open",
        "controldesk_project_root_manage",
        "controldesk_proposed_calibration_manage",
        "controldesk_recorder_config_manage",
        "controldesk_recorder_discover",
        "controldesk_recorder_main_manage",
        "controldesk_recorder_main_start",
        "controldesk_recorder_main_stop",
        "controldesk_recorder_query",
        "controldesk_recorder_signal_manage",
        "controldesk_tool_window_discover",
        "controldesk_tool_window_list",
        "controldesk_tool_window_manage",
        "controldesk_tool_window_query",
        "controldesk_tool_window_show",
        "controldesk_variable_data_set_manage",
        "controldesk_variable_description_manage",
        "controldesk_variable_discover",
        "controldesk_variable_find",
        "controldesk_variable_list",
        "controldesk_variable_read",
        "controldesk_variable_write",
    }
)

EXPECTED_RESOURCE_URIS: frozenset[str] = frozenset(
    {
        "controldesk://server/connection-status",
        "controldesk://server/domains",
        "controldesk://server/info",
        "controldesk://server/tool-catalog",
        "controldesk://server/tool-groups",
    }
)

EXPECTED_RESOURCE_TEMPLATES: frozenset[str] = frozenset(
    {
        "controldesk://tools/{domain}",
        "controldesk://tools/{domain}/{group}",
    }
)

EXPECTED_PROMPTS: frozenset[str] = frozenset(
    {
        "add_measurement_bookmark",
        "configure_bus_logging",
        "configure_measurement_triggers",
        "diagnose_connection",
        "discover_variables",
        "ecu_diagnostics_link_configuration",
        "ecu_diagnostics_setup_workflow",
        "export_experiment",
        "manage_application_window",
        "manage_bus_filters",
        "manage_calibration_data_sets",
        "manage_data_loggers",
        "manage_experiments",
        "manage_instrument_workflow",
        "manage_layout_workflow",
        "manage_project_roots",
        "manage_project_workflow",
        "manage_tool_windows",
        "manage_variable_descriptions",
        "proposed_calibration_flow",
        "read_write_variables",
        "replay_bus_data",
        "run_bus_monitor",
        "run_calibration_workflow",
        "run_measurement_workflow",
        "run_recorder_main_workflow",
        "start_automation_session",
    }
)


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def registered_mcp():
    """Import and return the fully populated MCPServer instance.

    Importing the registry triggers all @mcp.tool, @mcp.resource, and
    @mcp.prompt decorators without starting the server or opening a COM
    connection.
    """
    import controldesk_mcp.server.registry  # noqa: F401 — side-effect import
    from controldesk_mcp.server.app import mcp

    return mcp


@pytest.fixture(scope="module")
def startup_tool_names() -> set[str]:
    result = subprocess.run(
        [sys.executable, "-m", "controldesk_mcp.main", "--list-tools"],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    lines = result.stdout.splitlines()
    assert lines and re.fullmatch(r"Tools \(\d+\):", lines[0])
    return {line.strip() for line in lines[1:]}


# ── Tool surface ──────────────────────────────────────────────────────────────


class TestToolSurface:
    @pytest.mark.asyncio
    async def test_state_queries_available_before_and_after_discovery(self) -> None:
        params = StdioServerParameters(command=sys.executable, args=["-m", "controldesk_mcp.main"])
        query_names = {"controldesk_measurement_query", "controldesk_recorder_query"}
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            initial = await session.list_tools()
            assert query_names <= {tool.name for tool in initial.tools}
            for name in ("controldesk_measurement_discover", "controldesk_recorder_discover"):
                result = await session.call_tool(name, {})
                assert not result.is_error
            after = await session.list_tools()
            names = [tool.name for tool in after.tools]
            assert all(names.count(name) == 1 for name in query_names)

    @pytest.mark.asyncio
    async def test_project_tools_available_before_and_after_discovery(self) -> None:
        params = StdioServerParameters(command=sys.executable, args=["-m", "controldesk_mcp.main"])
        project_names = {"controldesk_project_root_manage", "controldesk_project_experiment_manage"}
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            initial = await session.list_tools()
            assert project_names <= {tool.name for tool in initial.tools}
            result = await session.call_tool("controldesk_project_discover", {})
            assert not result.is_error
            after = await session.list_tools()
            names = [tool.name for tool in after.tools]
            assert all(names.count(name) == 1 for name in project_names)

    def test_all_declared_tool_names_follow_the_canonical_grammar(self, registered_mcp) -> None:
        tool_names = {tool.name for tool in registered_mcp._tool_manager.list_tools()}

        assert len(tool_names) == 94  # 93 listed with every toolset, plus controldesk_toolset_enable
        assert all(re.fullmatch(r"controldesk_[a-z][a-z0-9_]*_[a-z][a-z0-9_]*", name) for name in tool_names)

    def test_idempotent_tool_has_explicit_output_schema(self, registered_mcp) -> None:
        assert any(
            tool.annotations and tool.annotations.idempotent_hint and tool.output_schema is not None
            for tool in registered_mcp._tool_manager.list_tools()
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_every_published_input_property_is_described(self, registered_mcp, mode: str) -> None:
        async with Client(registered_mcp, mode=mode) as client:
            tools = (await client.list_tools()).tools

        undocumented = [
            f"{tool.name}:{owner}.{name}"
            for tool in tools
            for owner, schema in [("<arguments>", tool.input_schema), *tool.input_schema.get("$defs", {}).items()]
            for name, prop in schema.get("properties", {}).items()
            if not prop.get("description")
        ]
        assert undocumented == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_discover_catalogues_match_published_schemas(self, registered_mcp, mode: str) -> None:
        def resolve(schema: dict, node: dict) -> dict:
            if "$ref" in node:
                return resolve(schema, schema["$defs"][node["$ref"].split("/")[-1]])
            for key in ("anyOf", "allOf"):
                for option in node.get(key, []):
                    resolved = resolve(schema, option)
                    if resolved.get("type") != "null":
                        return resolved
            return node

        problems: list[str] = []
        async with Client(registered_mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            for name in sorted(n for n in tools if n.endswith("_discover")):
                result = await client.call_tool(name, {})
                catalogue = json.loads(result.content[0].text)
                if catalogue.get("status") != "ok":
                    problems.append(f"{name}: status={catalogue.get('status')!r}")
                for entry in catalogue["tools"]:
                    schema = tools[entry["tool_name"]].input_schema
                    params = resolve(schema, schema["properties"]["params"])
                    fields = params.get("properties", {})
                    action = resolve(schema, fields["action"]) if "action" in fields else {}
                    unknown_actions = set(entry["actions"]) - set(action.get("enum", []))
                    if unknown_actions:
                        problems.append(f"{name}: {entry['tool_name']} lists {sorted(unknown_actions)}")
                    required = [p for ps in entry["required_params_per_action"].values() for p in ps]
                    required += entry.get("required_params", [])
                    unknown_params = set(required) - set(fields)
                    if unknown_params:
                        problems.append(f"{name}: {entry['tool_name']} requires {sorted(unknown_params)}")
        assert problems == []

    def test_consolidated_calibration_behavior_lists_accepted_values(self) -> None:
        from controldesk_mcp.com_bridge.domains.platform_com import _ONLINE_CALIBRATION_BEHAVIOR
        from controldesk_mcp.models.platform import PlatformConfigureInput, PlatformManageInput

        for model in (PlatformConfigureInput, PlatformManageInput):
            description = model.model_fields["calibration_behavior"].description
            assert all(f"'{value}'" in description for value in _ONLINE_CALIBRATION_BEHAVIOR)
            assert "UploadWP_DownloadRP" not in description

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_mutating_tools_use_conservative_risk_hints(self, registered_mcp, mode: str) -> None:
        additive_tools = {
            "controldesk_bus_filter_create",
            "controldesk_bus_logger_create",
            "controldesk_bus_monitor_create",
            "controldesk_bus_replay_create",
        }
        async with Client(registered_mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        mutating_tools = {
            name: tool for name, tool in tools.items() if tool.annotations and not tool.annotations.read_only_hint
        }

        assert additive_tools <= mutating_tools.keys()
        assert all(not tool.annotations.idempotent_hint for tool in mutating_tools.values())
        assert all(
            tool.annotations.destructive_hint for name, tool in mutating_tools.items() if name not in additive_tools
        )
        assert all(not mutating_tools[name].annotations.destructive_hint for name in additive_tools)

    def test_annotation_defaults_are_pessimistic_for_mutating_tools(self) -> None:
        mutating = AnnotationInfo(read_only=False)
        read_only = AnnotationInfo(read_only=True)

        assert mutating["readOnlyHint"] is False
        assert mutating["destructiveHint"] is True
        assert mutating["idempotentHint"] is False
        assert read_only["readOnlyHint"] is True
        assert read_only["destructiveHint"] is False
        assert read_only["idempotentHint"] is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_reviewed_risky_tools_publish_conservative_hints(self, registered_mcp, mode) -> None:
        destructive_tools = {
            "controldesk_bus_replay_manage",
            "controldesk_calibration_manage",
            "controldesk_calibration_stop",
            "controldesk_ecu_diagnostics_link_manage",
            "controldesk_ecu_diagnostics_link_setup",
            "controldesk_ecu_diagnostics_setup",
            "controldesk_ecu_diagnostics_vehicle_manage",
            "controldesk_measurement_stop",
            "controldesk_platform_disconnect",
            "controldesk_platform_manage",
            "controldesk_recorder_config_manage",
            "controldesk_recorder_main_manage",
            "controldesk_recorder_main_stop",
            "controldesk_recorder_signal_manage",
            "controldesk_variable_data_set_manage",
        }
        retry_queries = {
            "controldesk_calibration_stop": "calibration_query",
            "controldesk_measurement_stop": "measurement_query",
            "controldesk_platform_disconnect": "platform_query",
            "controldesk_recorder_main_stop": "recorder_query",
        }

        async with Client(registered_mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}

        missing_destructive_hints = {
            name
            for name in destructive_tools
            if not tools[name].annotations or not tools[name].annotations.destructive_hint
        }
        assert not missing_destructive_hints
        for name, query in retry_queries.items():
            assert tools[name].annotations.idempotent_hint is False
            assert query in tools[name].description
            assert "retr" in tools[name].description.lower()
        for name in ("controldesk_recorder_config_manage", "controldesk_variable_data_set_manage"):
            assert tools[name].annotations.idempotent_hint is False

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_workflow_descriptions_reference_available_tools_and_actions(self, registered_mcp, mode) -> None:
        action_references = {
            "controldesk_platform_connect": ("platform_query", "get_connection_state"),
            "controldesk_platform_disconnect": ("platform_query", "get_connection_state"),
            "controldesk_bus_logger_configure": ("bus_logger_manage", "start"),
            "controldesk_bus_logger_manage": ("bus_logger_query", "get_state"),
            "controldesk_bus_monitor_configure": ("bus_monitor_manage", "start"),
            "controldesk_bus_monitor_manage": ("bus_monitor_query", "get_state"),
            "controldesk_bus_replay_configure": ("bus_replay_manage", "start"),
            "controldesk_bus_replay_manage": ("bus_replay_query", "get_state"),
            "controldesk_calibration_start": ("calibration_query", "get_state"),
            "controldesk_calibration_stop": ("calibration_query", "get_state"),
            "controldesk_measurement_start": ("measurement_query", "get_state"),
            "controldesk_measurement_stop": ("measurement_query", "get_state"),
            "controldesk_recorder_main_start": ("recorder_query", "get_state"),
            "controldesk_recorder_main_stop": ("recorder_query", "get_state"),
            "controldesk_tool_window_show": ("app_window_manage", "set_visible"),
        }
        direct_references = {
            "controldesk_bus_logger_manage": ("bus_logger_query", "bus_logger_admin_manage"),
            "controldesk_bus_monitor_manage": ("bus_monitor_query",),
            "controldesk_bus_replay_manage": ("bus_replay_query", "bus_replay_admin_manage"),
            "controldesk_calibration_manage": ("calibration_query",),
            "controldesk_instrument_manage": ("instrument_signal_manage",),
            "controldesk_layout_manage": ("layout_io_manage",),
            "controldesk_measurement_manage": ("measurement_query",),
            "controldesk_platform_manage": ("platform_query",),
            "controldesk_recorder_main_manage": ("recorder_query", "recorder_signal_manage", "recorder_config_manage"),
            "controldesk_tool_window_manage": ("tool_window_query",),
        }

        async with Client(registered_mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}

        for source, (target, action) in action_references.items():
            assert f"{target}(action='{action}')" in tools[source].description
            schema = tools[f"controldesk_{target}"].input_schema
            params_ref = schema["properties"]["params"]["$ref"].rsplit("/", 1)[-1]
            action_ref = schema["$defs"][params_ref]["properties"]["action"]["$ref"].rsplit("/", 1)[-1]
            assert action in schema["$defs"][action_ref]["enum"]

        for source, targets in direct_references.items():
            for target in targets:
                assert target in tools[source].description
                assert f"controldesk_{target}" in tools

        for name in (
            "controldesk_measurement_raster_manage",
            "controldesk_measurement_recording_manage",
            "controldesk_measurement_data_logger_manage",
        ):
            assert "available directly" in tools[name].description

    def test_exact_tool_count(self, startup_tool_names: set[str]) -> None:
        tools = startup_tool_names
        assert len(tools) == len(EXPECTED_TOOLS), (
            f"Tool count mismatch: got {len(tools)}, expected {len(EXPECTED_TOOLS)}.\n"
            f"  Added:   {sorted(tools - EXPECTED_TOOLS)}\n"
            f"  Removed: {sorted(EXPECTED_TOOLS - tools)}"
        )

    def test_exact_tool_names(self, startup_tool_names: set[str]) -> None:
        tools = startup_tool_names
        added = tools - EXPECTED_TOOLS
        removed = EXPECTED_TOOLS - tools
        assert not added and not removed, (
            f"Tool inventory drift detected.\n"
            f"  Added (not in snapshot):   {sorted(added)}\n"
            f"  Removed (missing from MCP): {sorted(removed)}"
        )


# ── Resource surface ──────────────────────────────────────────────────────────


class TestResourceSurface:
    def test_exact_static_resource_uris(self, registered_mcp) -> None:
        uris = {str(r.uri) for r in registered_mcp._resource_manager.list_resources()}
        added = uris - EXPECTED_RESOURCE_URIS
        removed = EXPECTED_RESOURCE_URIS - uris
        assert not added and not removed, (
            f"Static resource drift detected.\n  Added:   {sorted(added)}\n  Removed: {sorted(removed)}"
        )

    def test_exact_resource_templates(self, registered_mcp) -> None:
        templates = {t.uri_template for t in registered_mcp._resource_manager.list_templates()}
        added = templates - EXPECTED_RESOURCE_TEMPLATES
        removed = EXPECTED_RESOURCE_TEMPLATES - templates
        assert not added and not removed, (
            f"Resource template drift detected.\n  Added:   {sorted(added)}\n  Removed: {sorted(removed)}"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
    async def test_every_resource_publishes_audience_and_priority(self, registered_mcp, mode: str) -> None:
        async with Client(registered_mcp, mode=mode) as client:
            resources = (await client.list_resources()).resources
            templates = (await client.list_resource_templates()).resource_templates

        published = {str(r.uri): r.annotations for r in resources}
        published.update({t.uri_template: t.annotations for t in templates})
        assert set(published) == EXPECTED_RESOURCE_URIS | EXPECTED_RESOURCE_TEMPLATES
        missing = [
            uri
            for uri, annotations in published.items()
            if annotations is None or not annotations.audience or annotations.priority is None
        ]
        assert missing == []
        assert published["controldesk://server/connection-status"].priority > (
            published["controldesk://server/info"].priority
        )


# ── Prompt surface ────────────────────────────────────────────────────────────


class TestPromptSurface:
    def test_exact_prompt_count(self, registered_mcp) -> None:
        prompts = {p.name for p in registered_mcp._prompt_manager.list_prompts()}
        assert len(prompts) == len(EXPECTED_PROMPTS), (
            f"Prompt count mismatch: got {len(prompts)}, expected {len(EXPECTED_PROMPTS)}.\n"
            f"  Added:   {sorted(prompts - EXPECTED_PROMPTS)}\n"
            f"  Removed: {sorted(EXPECTED_PROMPTS - prompts)}"
        )

    def test_exact_prompt_names(self, registered_mcp) -> None:
        prompts = {p.name for p in registered_mcp._prompt_manager.list_prompts()}
        added = prompts - EXPECTED_PROMPTS
        removed = EXPECTED_PROMPTS - prompts
        assert not added and not removed, (
            f"Prompt inventory drift detected.\n"
            f"  Added (not in snapshot):     {sorted(added)}\n"
            f"  Removed (missing from MCP): {sorted(removed)}"
        )
