"""MCP prompts for ControlDesk bus logging, monitoring, replay, and filtering workflows.

Prompts registered:
  configure_bus_logging  — create a logger, configure filters, start/stop logging
  run_bus_monitor        — create a monitor, start capturing, save data
  replay_bus_data        — create a replay session and play back recorded bus data
  manage_bus_filters     — create, configure, start, and stop message filters

Bus-domain tools used across these prompts:
    Logger:  controldesk_bus_logger_create, controldesk_bus_logger_configure,
                     controldesk_bus_logger_manage, controldesk_bus_logger_query
    Monitor: controldesk_bus_monitor_create, controldesk_bus_monitor_configure,
                     controldesk_bus_monitor_manage,
                     controldesk_bus_monitor_save
    Replay:  controldesk_bus_replay_create, controldesk_bus_replay_configure,
                     controldesk_bus_replay_manage

Layer: MCP Prompt adapter — pure Python; no COM or service calls.
"""

from __future__ import annotations

from controldesk_mcp.server.app import mcp

# ── Prompt — Configure Bus Logging ────────────────────────────────────────────


@mcp.prompt(
    name="configure_bus_logging",
    description=(
        "Step-by-step guide for setting up ControlDesk bus logging: "
        "create a logger, configure it, activate, start capturing, and stop. "
        "Accepts logger_name and database_path; database_path is the output log path, passed as log_file_full_path."
    ),
)
def configure_bus_logging(
    logger_name: str = "",
    database_path: str = "",
) -> list[dict]:
    """Generate a bus logging setup and capture workflow prompt."""
    name_arg = f", logger_name='{logger_name}'" if logger_name else ""
    file_arg = f", log_file_full_path='{database_path}'" if database_path else ""

    return [
        {
            "role": "user",
            "content": (
                f"Configure and run a ControlDesk bus logging session.\n\n"
                f"**Parameters:**\n"
                f"- Logger name: {logger_name or '(choose a name unique on the bus access)'}\n"
                f"- Log file: {database_path or '(choose an .asc or .blf path)'}\n\n"
                "Every bus tool identifies the physical bus access with bus_type and system_index "
                "(bus_platform_index and physical_bus_access_index default to the first).\n\n"
                f"**Steps — execute in order:**\n\n"
                f"1. Call `controldesk_bus_logger_query` with action='list' to check existing loggers.\n"
                f"2. Call `controldesk_bus_logger_create`{name_arg} to create a new logger.\n"
                f"3. Call `controldesk_bus_logger_configure`{name_arg}{file_arg} to set the log file and options.\n"
                f"4. Call `controldesk_bus_logger_manage` with action='start'{name_arg} to activate the logger and "
                f"   begin bus data capture.\n"
                f"5. When done, call `controldesk_bus_logger_manage` with action='stop'{name_arg}.\n"
                f"6. Call `controldesk_bus_logger_query` with action='get_state'{name_arg} to confirm the logger "
                f"   stopped.\n"
                f"7. Report: logger name, log file path, capture duration, and final state."
            ),
        }
    ]


# ── Prompt — Run Bus Monitor ──────────────────────────────────────────────────


@mcp.prompt(
    name="run_bus_monitor",
    description=(
        "Guided workflow for creating a ControlDesk bus monitor, starting live capture, "
        "and saving the captured data to a file. "
        "Accepts optional monitor name and output file path."
    ),
)
def run_bus_monitor(
    monitor_name: str = "",
    output_path: str = "",
) -> list[dict]:
    """Generate a bus monitor capture and save workflow prompt."""
    name_arg = f", monitor_name='{monitor_name}'" if monitor_name else ""
    path_arg = f", output_file_path='{output_path}'" if output_path else ""

    return [
        {
            "role": "user",
            "content": (
                f"Capture bus traffic using the ControlDesk Bus Monitor.\n\n"
                f"**Parameters:**\n"
                f"- Monitor name: {monitor_name or '(choose a name unique on the bus access)'}\n"
                f"- Output path: {output_path or '(choose a file path)'}\n\n"
                "Every bus tool identifies the physical bus access with bus_type and system_index "
                "(bus_platform_index and physical_bus_access_index default to the first).\n\n"
                f"**Steps — execute in order:**\n\n"
                f"1. Call `controldesk_bus_monitor_query` with action='list' to check existing monitors.\n"
                f"2. Call `controldesk_bus_monitor_create`{name_arg} to create a new monitor.\n"
                f"3. Call `controldesk_bus_monitor_configure`{name_arg} to set capture options.\n"
                f"4. Call `controldesk_bus_monitor_manage` with action='start'{name_arg} to begin capture.\n"
                f"5. When enough data has been captured, call `controldesk_bus_monitor_manage` with "
                f"   action='stop'{name_arg}.\n"
                f"6. Call `controldesk_bus_monitor_save`{name_arg}{path_arg} to write the captured data to a file.\n"
                f"7. Report: monitor name, output file path and the monitor's final state."
            ),
        }
    ]


# ── Prompt — Replay Bus Data ──────────────────────────────────────────────────


@mcp.prompt(
    name="replay_bus_data",
    description=(
        "Guided workflow for replaying previously recorded bus data in ControlDesk: "
        "create a replay session, configure the source file, and play back. "
        "Accepts optional replay name and source file path."
    ),
)
def replay_bus_data(
    replay_name: str = "",
    source_path: str = "",
) -> list[dict]:
    """Generate a bus replay workflow prompt."""
    name_arg = f", replay_name='{replay_name}'" if replay_name else ""
    path_arg = f", log_file_full_path='{source_path}'" if source_path else ""

    return [
        {
            "role": "user",
            "content": (
                f"Replay recorded bus data in ControlDesk.\n\n"
                f"**Parameters:**\n"
                f"- Replay name: {replay_name or '(choose a name unique on the bus access)'}\n"
                f"- Source file: {source_path or '(not specified — must configure)'}\n\n"
                "Every bus tool identifies the physical bus access with bus_type and system_index "
                "(bus_platform_index and physical_bus_access_index default to the first).\n\n"
                f"**Steps — execute in order:**\n\n"
                f"1. Call `controldesk_bus_replay_query` with action='list' to check existing replay sessions.\n"
                f"2. Call `controldesk_bus_replay_create`{name_arg} to create a new replay.\n"
                f"3. Call `controldesk_bus_replay_configure`{name_arg}{path_arg} to set the source file and "
                f"   replay mode.\n"
                f"4. Call `controldesk_bus_replay_manage` with action='start'{name_arg} to activate the replay and "
                f"   begin playback; it transmits frames onto the bus.\n"
                f"5. When playback is complete, call `controldesk_bus_replay_manage` with action='stop'{name_arg}.\n"
                f"6. Call `controldesk_bus_replay_query` with action='get_state'{name_arg} to confirm it stopped.\n"
                f"7. Report: replay name, source file, playback duration, and final state."
            ),
        }
    ]


# ── Prompt — Manage Bus Filters ───────────────────────────────────────────────


@mcp.prompt(
    name="manage_bus_filters",
    description=(
        "Guided workflow for creating and managing ControlDesk bus message filters: "
        "create a filter, configure which frames to include/exclude, start filtering, "
        "and clean up. "
        "Filters are used in combination with bus loggers to selectively capture frames."
    ),
)
def manage_bus_filters(
    filter_name: str = "",
) -> list[dict]:
    """Generate a bus filter management workflow prompt."""
    name_arg = f", filter_name='{filter_name}'" if filter_name else ""

    return [
        {
            "role": "user",
            "content": (
                f"Create and manage a ControlDesk bus message filter.\n\n"
                f"**Parameters:**\n"
                f"- Filter name: {filter_name or '(choose a name unique on the bus access)'}\n\n"
                "Every bus tool identifies the physical bus access with bus_type and system_index "
                "(bus_platform_index and physical_bus_access_index default to the first).\n\n"
                f"**Steps — execute in order:**\n\n"
                f"1. Call `controldesk_bus_filter_manage` with action='list' to see existing filters.\n"
                f"2. Call `controldesk_bus_filter_create`{name_arg} to create a new filter.\n"
                f"3. Call `controldesk_bus_filter_configure`{name_arg} to set the direction (pass or block) and "
                f"   the message IDs or ID ranges.\n"
                f"4. Call `controldesk_bus_filter_manage` with action='start'{name_arg} to activate the filter.\n"
                f"5. When filtering is complete, call `controldesk_bus_filter_manage` with action='stop'{name_arg}.\n"
                f"6. When no longer needed, call `controldesk_bus_filter_manage` with action='remove'{name_arg}.\n"
                f"7. Report: filter name, direction and configured message IDs."
            ),
        }
    ]
