---
description: Run the manual live ControlDesk MCP validation playbook (read-only by default; state changes only with per-step approval). Not part of CI.
agent: agent
---

# ControlDesk MCP live validation playbook

Validate the running ControlDesk MCP server against a live ControlDesk
instance. This playbook complements the offline test suite; it is never run in
CI and requires an installed, running ControlDesk.

- Target project/demo: ${input:target:BusNavigatorDemo, DiagDemo, VEOS, or current}
- ControlDesk version: ${input:version:2026-B}
- Highest tier authorized for this run: ${input:tier:T0, T1, or T2}
- Focus (optional): ${input:focus:all, or a domain such as variables, diagnostics, measurement}

## Ground rules

1. The machine may be shared. Treat every observed state as a snapshot, not a
   lock against other ControlDesk clients.
2. Never launch, quit, save, discard, close, or switch projects, and never
   change window visibility, unless that exact step is approved.
3. Tiers:
   - **T0 — read-only:** queries, lists, finds, reads, catalogue resources,
     and input validation errors.
   - **T1 — previews:** `dry_run=true` calls. They must not mutate; confirm
     with a follow-up read. For `variable_write`, omit target and value fields
     belonging to other actions: a source-level issue can otherwise make the
     preview describe a different target or value from the write. String
     writes also convert numeric values to strings. Inspect the returned
     target and value; the preview does not verify permissions or runtime
     safety.
   - **T2 — state change:** each step needs explicit user approval
     immediately before it runs, even if T2 was authorized for the run. State
     the exact call, expected effect, and restore step, and ask with the
     `ask_user` tool. Restore the observed original state afterwards and read
     it back.
4. Do not retry a call that returned a non-retryable or unknown-outcome error.
   Read back state and report instead.
5. Do not run tests above the authorized tier. Mark them **skipped (tier)**.
6. Treat `platform_hardware_manage` actions `clear_registered`,
   `refresh_interface_connections`, and `refresh_configuration` as T2.
   The first two can delete platforms and clear the device driver even when
   `force_driver_reset=false`. The published default is now `false`, which
   fails if other applications are connected; `true` forces a reset even
   then and needs explicit approval. Refreshing the
   platform configuration can connect or disconnect platforms. Only
   `clear_registered` and `refresh_interface_connections` with `dry_run=true`
   are T1 previews; `refresh_configuration` has no dry run. Obtain separate
   approval for the exact call and
   coordinate with other users before invoking it. See `PlatformManagement`
   in the ControlDesk Automation API reference.
7. Read-only tools also accept their fields without `params`; tools that
   change state do not, so always send `{"params": {...}}` to them.
   Tools whose fields are all optional accept `{}` without `params`. For
   mutating tools, `{}` runs the real action with published defaults,
   including `dry_run=false`. `controldesk_app_stop` then saves all projects
   and quits; `controldesk_app_start_or_attach` may launch ControlDesk and
   show its window (`attach_only=false`, `make_visible=true`); and
   `controldesk_recorder_main_start` starts recording and measurement (it
   refuses an existing output file unless `overwrite_existing=true`). Send `{}`
   only to read-only tools, and always pass `dry_run` and `attach_only`
   explicitly.
8. Before switching projects, check `project_manage` `get_info`. Then close
   the current project explicitly with `project_manage` `close` and an
   approved `save` value. `project_open` does not guard a modified current
   project. Activating an experiment can mark a project as modified
   (BusNavigatorDemo does; VEOS does not).

## Server configuration

Bus, calibration and diagnostics tools are listed only with their toolset.
Start the server under test with `CONTROLDESK_TOOLSETS=all` so every check
below can run. For a run authorized only for T0, also set
`CONTROLDESK_READ_ONLY=true`: the server then refuses every state-changing
tool (`READ_ONLY_MODE`) as a second safety net; T1 previews are refused too.
Checks that need a different configuration say so and use a fresh stdio
client.

## Preflight (T0)

1. Confirm which MCP server instance is under test and that it was reloaded
   after the latest code change: read `controldesk://server/info` and compare
   `server_version` with `ControlDeskMCP.exe --version` (or the checkout's
   `pyproject.toml`). Check that `toolsets` lists all four toolsets and that
   `read_only` matches the run's authorization. If needed, compare one
   recently changed tool description with the source.
2. Call `controldesk_app_start_or_attach` with `attach_only=true`,
   `make_visible=false`, and the selected `controldesk_version`. Expect
   `action=attached` and `is_new_instance=false`. If ControlDesk is not
   running, stop; do not launch it.
3. Record a baseline snapshot:
   - `controldesk_project_manage` `get_info` (active project, unsaved state)
   - `controldesk_platform_query` `list`, then `get_connection_state` per platform
   - `controldesk_measurement_query` `get_state`
   - `controldesk_calibration_query` `get_state`
   - `controldesk_recorder_query` `get_state`

## Common checks (all targets)

| ID | Tier | Call | Expected |
|---|---|---|---|
| C-1 | T0 | `tools/list`, `prompts/list` and `controldesk://server/tool-catalog` | With `all`: 80 tools and 27 prompts (`controldesk_toolset_enable` only for subscribed 2026-07-28 clients); the catalogue lists the same tools. No `*_discover` tools |
| C-2 | T0 | `controldesk_layout_list`, `controldesk_instrument_list` (`limit=20`) | Paginated results; no COM object placeholders |
| C-3 | T0 | `controldesk_app_get_logs` (`limit=5`), then again with `offset` set to the returned `next_offset` | Bounded pages with `total_available`, `has_more`, and `next_offset`; no file repeats across the two pages |
| C-4 | T0 | `controldesk_app_get_logs` with an unknown field in `params`; `controldesk_measurement_query` `get_state` with an invalid `limit` | `INVALID_ARGUMENT`, `retryable=false`, and the affected field; rejected values and mapping keys are omitted |
| C-5 | T1 | `controldesk_app_stop` with `dry_run=true` | Preview reports the unsaved state; ControlDesk keeps running |
| C-6 | T1 | `controldesk_calibration_stop` / `controldesk_calibration_start` with `dry_run=true` | `would_execute` matches the baseline; the follow-up query is unchanged |
| C-7 | T0 | Using a fresh stdio client, attach with `attach_only=true` / `make_visible=false` and call `controldesk_measurement_query` `get_state`, sending a valid synthetic W3C `traceparent` in each request's `_meta` | Both calls succeed; each emits one JSON stderr invocation record with the supplied trace ID, a distinct local span ID, the supplied parent span ID, duration, input hash, and `OK`; no raw inputs appear in those records and stdout remains valid MCP |
| C-8 | T0 | Using a fresh stdio client, compare server identity with `controldesk://server/info`, then call an unknown tool, then `measurement_query` (no prefix) | Versions match; both yield JSON-RPC `-32602` without echoing the requested name; the second suggests `controldesk_measurement_query` |
| C-9 | T0 | Using a fresh stdio client, attach only and call `controldesk_layout_query` `get_info` with a synthetic nonexistent layout name and W3C trace metadata | Non-retryable `BRIDGE_LAYOUT_NOT_FOUND`; the layout diagnostic and invocation record share trace/span IDs, and stderr does not contain the synthetic name. Capture the full result and logs before closing the session; do not retry an error result |
| C-10 | T0 | Using a fresh stdio client, attach only and call `controldesk_layout_query` `get_info` without a name | `isError=true`; the text is directly parseable JSON with `error_code=MISSING_PARAM` and `retryable=false`; one correlated invocation record reports `MISSING_PARAM` |
| C-11 | T0 | `controldesk_app_stop` with the string `params.dry_run="true"` (never `"false"`: a regression would coerce it and quit ControlDesk), and `controldesk_variable_list` with the string `params.limit="5"` | Non-retryable `INVALID_ARGUMENT` naming the field; no preview or service result, and the rejected value is not echoed. Record whether the client itself sends stringified objects |
| C-12 | T0 | `controldesk_tool_window_list` and `controldesk_calibration_query` with arguments `{}`, then `controldesk_tool_window_list` with `{"params": {}}` (read-only tools only; see ground rule 7) | Both forms succeed with equivalent results |
| C-13 | T0 | `controldesk_bus_logger_query` `list` (CAN) with `system_index=-1`, then with `bus_platform_index=-1` | Non-retryable `INVALID_ARGUMENT` naming the field (`greater than or equal to 0`); no COM call |
| C-14 | T0 | `controldesk_measurement_manage` `signal_add` with `offset`/`limit` but without `connection_path` | `offset`/`limit` are accepted and ignored; the result is `MISSING_PARAM` for `connection_path`, without mutation |
| C-15 | T0 | `controldesk_measurement_query` with flat `{"action": "get_state"}`, then with `params` as the JSON string `"{\"action\": \"get_state\"}"`; then `controldesk_measurement_stop` with flat `{"dry_run": true}` | Both queries succeed like the published form. The stop call is rejected with `INVALID_ARGUMENT` whose hint shows the `params` object; measurement state unchanged |
| C-16 | T0 | Fresh stdio client with default settings (no `CONTROLDESK_TOOLSETS`): `tools/list`, then `controldesk_bus_logger_query` `list` | 48 tools; the call returns `TOOLSET_DISABLED` naming `bus`, Bus Navigator and `CONTROLDESK_TOOLSETS`; no COM call |
| C-17 | T0 | Fresh stdio client with `CONTROLDESK_READ_ONLY=true`: `tools/list`, then `controldesk_measurement_start` with `{"params": {"dry_run": true}}` | Only read-only tools listed (14 with `core`); the call returns `READ_ONLY_MODE`; measurement state unchanged |
| C-18 | T0 | Start the server from a terminal with `CONTROLDESK_TOOLSETS=foo`, then with `MCP_TRANSPORT=streamable-http` | Each exits with code 2 and one line on stderr naming the setting; no traceback |
| C-19 | T0 | `controldesk_measurement_raster_manage` `raster_list` with `limit=20`, then its returned `next_offset` | Rasters from every measurement platform, correct total and distinct bounded pages; positive sampling periods converted from seconds to milliseconds, `raster_interval_ms=null` for event/merged rasters without a fixed positive period, and `is_additional`/`original_raster` naming the copied raster for additional rasters only. Do not interpret null as a requested sampling interval or create a replacement raster implicitly |
| C-20 | T0 | `controldesk_recorder_query` `get_condition` | Stop-condition settings plus `start_condition` with `enabled`, `trigger_rule_name`, `trigger_delay_seconds` and `recording_cycles`; recorder state unchanged. Keep this snapshot as the baseline before any condition change |
| C-21 | T2 | With measurement stopped: `raster_add` copying an existing platform raster to a new name → `raster_list` → `raster_remove` of the copy → `raster_list` | The copy inherits the base interval and lists `is_additional=true` with `original_raster` naming the base; after removal the raster list matches the baseline |
| C-22 | T2 | `raster_remove` on a built-in platform raster | Non-retryable `MEASUREMENT_RASTER_NOT_REMOVABLE`; raster list unchanged |

## BusNavigatorDemo

| ID | Tier | Call | Expected |
|---|---|---|---|
| B-1 | T0 | `bus_logger_query` / `bus_monitor_query` / `bus_replay_query` `list` (CAN) | Existing CAN Logger, CAN Monitor, and CAN Replay entries |
| B-2 | T1 | `bus_logger_create` / `bus_monitor_create` / `bus_replay_create` with `dry_run=true` and a new name | `would_execute=true`; follow-up list shows no new item |
| B-3 | T1 | Same with an existing name | `would_execute=false` |
| B-3a | T0 | Bus `list` queries with no project open, with a project but no active experiment, and with a nonexistent `system_index` | `BRIDGE_NO_PROJECT`, `BRIDGE_NO_EXPERIMENT`, and `BRIDGE_SYSTEM_NOT_FOUND` respectively, all non-retryable; `recorder_query` likewise reports `BRIDGE_NO_PROJECT` / `BRIDGE_NO_EXPERIMENT`. `bus_filter_manage` `list` returns `total_count` |
| B-4 | T2 | `measurement_start`, then `measurement_stop` | Per-platform states reported, or `null` with warnings; a platform that is not running produces a warning |
| B-5 | T2 | `calibration_start`, then `calibration_stop` | Global and per-platform states return to the baseline |

## DiagDemo

| ID | Tier | Call | Expected |
|---|---|---|---|
| D-1 | T0 | `ecu_diagnostics_vehicle_manage` `list_vehicles` | `VI_DemoCar` selected |
| D-2 | T0 | `ecu_diagnostics_link_manage` `list_links` | `LL_DemoECU` selected |
| D-2a | T0 | `controldesk_ecu_diagnostics_link_query` on `ECUDiagnostics` / `LL_DemoECU` | Configured protocol `ISO_14229_UDS` (`2`) and physical connection type `CAN` (`1`) on the standard DiagDemo baseline; selection and platform connectivity unchanged. This is not a runtime connectivity check. |
| D-3 | T0 | `ecu_diagnostics_db_manage` `list_files` | Recorded source paths as strings, not COM objects |
| D-4 | T0 | `ecu_diagnostics_link_manage` `configure_link` and `ecu_diagnostics_link_setup` `configure_logical_link` with `physical_connection=LIN` | Non-retryable `BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION`; no mutation |
| D-5 | T2 | `platform_disconnect` ECUDiagnostics → `configure_link` with the existing UDS/CAN values → `platform_connect` | Success; selection and protocol values are unchanged on read-back |
| D-5a | T2 | Disconnected ECUDiagnostics: `configure_link` `LL_DemoECU` to UDS/`Ethernet` → `link_query` → `configure_link` back to UDS/`CAN` → `link_query` → `platform_connect` | Read-back shows physical connection `Ethernet` (`4`), then `CAN` (`1`); selection unchanged and the runtime baseline restored after reconnect. The project stays modified; do not save. This does not test Ethernet communication |
| D-6 | T2 | `instrument_signal_manage` `connect` of a Display instrument to a read-only diagnostic variable | `instrument_query` `get_info` returns the exact path |

## VEOS demo

| ID | Tier | Call | Expected |
|---|---|---|---|
| V-1 | T0 | `variable_find` `U_Poti` | Ambiguous; candidates include writable `Platform()://Tunable Parameters/U_Poti` |
| V-2 | T0 | `variable_find` by full path | `found=true`; type names rather than numeric enums; empty descriptions rather than `"None"` |
| V-3 | T0 | `variable_list` `list_all` with `limit=30` | At most 30 entries with `by_type` grouping; response size is bounded |
| V-4 | T0 | `variable_read` scalar and an `array_element` of a table | Values returned; if calibration is offline, report that values may come from mirrored memory |
| V-4a | T0 | `variable_list` `list_array_elements` on `Platform()://Tunable Parameters/LUT2D_1_i_x_table` | Elements returned with `total_count`; no validation error |
| V-4b | T0 | `variable_read` `curve` / `map` on a ValueBlock table | `VARIABLE_TYPE_MISMATCH` naming the matching action; no opaque `BRIDGE_UNKNOWN` |
| V-4c | T0 | `variable_read` a measurement variable while the platform is not measuring | `DEVICE_NOT_ONLINE` with a recovery hint |
| V-5 | T1 | `variable_write` `scalar` with `dry_run=true`; also `curve` / `map` previews on the ValueBlock table and a `scalar` preview of a read-only or missing variable | Scalar: diff returned and follow-up read is unchanged. Curve/map on the ValueBlock: `VARIABLE_TYPE_MISMATCH`, the same as the write. Read-only or missing: `VARIABLE_NOT_WRITABLE` / `VARIABLE_NOT_FOUND`, never a read error such as `DEVICE_NOT_ONLINE` |
| V-6 | T0 | `variable_write` to a read-only or missing variable | `VARIABLE_NOT_WRITABLE` / `VARIABLE_NOT_FOUND`; no write |
| V-7 | T2 | Write `U_Poti` to a new value, read it back, then restore the original value | `written=true`; read-back matches; original value restored |
| V-7a | T2 | Write `LUT2D_1_i_x_table[0]` as an `array_element`, read it back, then restore it | `written=true`; read-back matches; original value restored |
| V-8 | T2 | `measurement_start`, then `measurement_stop` | Completes within the state-change timeout (VEOS can take about 20 s). On 2026-B, start also starts online calibration, and calibration stays started after stop; record the state and stop calibration (T2) if it was stopped at baseline |
| V-8a | T0 | While measuring, repeat V-4c | Measurement value returned |
| V-9 | T2 | While online calibration is started: `calibration_start`, then the V-7 write/read/restore cycle | `already_started=true`; target-memory write read back and restored |
| V-10 | T2 | On a temporary active layout with a Time Plotter, connect one signal without `axis_index`, then a second signal with `axis_index=0`; query connections, try an out-of-range index, disconnect both, remove the instrument, and close the layout with `save_before_close=false` | Omitted index adds an axis; index 0 uses that axis; invalid index returns `BRIDGE_BAD_INPUT` without changing connections; query current axis indexes before each targeted disconnect because empty axes may be removed and remaining axes renumbered; verify instrument/layout are absent and nothing was saved |

The VEOS demo model has no Curve or Map variables; its tables are ValueBlocks
in `Tunable Parameters`. Use another model for positive curve/map reads.

## Multi-application SDF (when available)

| ID | Tier | Call | Expected |
|---|---|---|---|
| M-1 | T0 | `variable_find` of a sub-platform variable by full path | `found=true` |
| M-2 | T0 | `variable_find` of a unique name present in two applications | `BRIDGE_VARIABLE_AMBIGUOUS` |
| M-3 | T0 | `variable_list` `list_all` | Variables from all application sub-platforms |
| M-4 | T2 | Initialization-only write on the parent platform | `VARIABLE_APPLICATION_STATE_UNKNOWN`; no setter call |

## Windows-only verification

These steps confirm changes that were verified only offline.
Run them once per supported ControlDesk version.

| ID | Tier | Change | Steps | Expected |
|---|---|---|---|---|
| W-1 | T0 | `COM_TIMEOUT_MS` sets the default call timeout | Fresh stdio client with `COM_TIMEOUT_MS=500`: read `controldesk://server/info`, then `controldesk_variable_list` `list_all` on a large variable description | `com_timeout_ms` is 500; a call longer than 0.5 s returns non-retryable `COM_TIMEOUT`. Until the timed-out call ends, the next call returns `COM_BUSY` at once and `controldesk://server/connection-status` shows `com_thread.abandoned: true`; once it ends, `com_thread.busy` is false and calls work again. Restart that server afterwards |
| W-2 | T2 | Reconnect after ControlDesk closes | Attach with `attach_only=true`; ask the user to close ControlDesk; call `controldesk_measurement_query` `get_state`; ask the user to start ControlDesk again; call `controldesk_app_start_or_attach` with `attach_only=true`; repeat the query | The first query returns `COM_DISCONNECTED` or `COM_SERVER_UNAVAILABLE` with `retryable=false` and `next_tool=controldesk_app_start_or_attach`; the attach succeeds without restarting the MCP server; the second query succeeds |
| W-3 | T0 | Attach-only mode never launches ControlDesk | While attached: `controldesk_app_start_or_attach` with `attach_only=true` and the connected version, then with another installed version; while ControlDesk is closed (during W-2), `attach_only=true` | Same version: `attached`, no launch. Other version: `APP_ATTACH_ONLY_VERSION_CONFLICT`. Closed: `COM_ACTIVE_OBJECT_UNAVAILABLE`, nothing launched |
| W-4 | T0 | One version for `--version`, the exe resource and the tag | Build the exe (`uv sync --extra packaging`, then `uv run pyinstaller packaging/ControlDeskMCP.spec --distpath dist-exe`, as the release workflow does); run `ControlDeskMCP.exe --version`; open **Properties → Details** | `controldesk-mcp <version>` matching `pyproject.toml`; file and product version equal it; company dSPACE GmbH |
| W-5 | T0 | Debugging over stdio | In VS Code, F5 "Debug ControlDesk MCP Server", click **Connect** in the Inspector, set a breakpoint in a tool and call it | The server starts over stdio under debugpy; the breakpoint is hit |
| W-6 | T0 | Per-user `.env` in `%APPDATA%\ControlDeskMCP` | Put `CONTROLDESK_TOOLSETS=core,bus` in `%APPDATA%\ControlDeskMCP\.env`; start the server from another folder; then add a `.env` with `CONTROLDESK_TOOLSETS=core` in the start folder | First start lists the bus tools (67 tools); the start-folder `.env` wins (48 tools). Remove both files afterwards |
| W-7 | T0 | `debug.ps1` over stdio | `./scripts/debug.ps1` | Starts over stdio with `LOG_LEVEL=DEBUG` and waits for input; no `-Transport` parameter |

## Report

Return a table with ID, tier, result (**pass**, **fail**, **skipped (tier)**,
**skipped (unavailable)**, or **blocked**), and evidence (key response fields).
Then compare the final state with the baseline and list any unrestored
differences and errors with their `error_code` and `retryable` values.

## Maintaining this playbook

- Add a row when a fix is verified live or a live-only defect is found. Record
  expected behavior, not session-specific values.
- Update or remove rows when tool names, actions, or contracts change. Every
  referenced tool and action must exist in the current tool list.
- Keep state-changing steps in T2 and give each one an explicit restore step.
