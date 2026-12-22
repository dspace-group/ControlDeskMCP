# Changelog

All notable changes to ControlDesk MCP Server are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `clear_all` in `controldesk_bus_logger_admin_manage`,
  `controldesk_bus_monitor_manage` and `controldesk_bus_replay_admin_manage`
  accepts `dry_run=true`: it lists the items that would be removed and returns
  a `preview_token`, without changing anything. Passing that token with
  `confirm=true` makes the call fail with `PREVIEW_STALE` (not retryable,
  nothing changed) if the target or items changed since the preview. The token is
  optional; calls without it behave as before. `dry_run` or `preview_token`
  on any other action is rejected with `INVALID_ARGUMENT`. A preview requires
  the resolved physical bus access to expose `UniqueName` or `Name`; otherwise
  it returns `BRIDGE_PRECONDITION` without issuing a token.
- `clear_registered` and `refresh_interface_connections` in
  `controldesk_platform_hardware_manage` accept `dry_run=true`: it lists the
  registered platforms that would be deleted and returns a `preview_token`
  bound to the target and `force_driver_reset` setting, without changing
  anything. A stale token, or one from the other action or reset setting,
  fails with `PREVIEW_STALE`. `refresh_interface_connections`
  also accepts `confirm`: `false` aborts without changes, and an omitted
  `confirm` still runs but returns a `warning`; a future major version will
  require `confirm=true`.
- The published input schemas for bus `clear_all` and hardware
  `clear_registered` now require either `dry_run=true` or `confirm=true`.
  Confirmation fields reject non-boolean values instead of coercing them.
  `refresh_interface_connections` remains compatible with omitted
  confirmation and is not included in this schema requirement.
- **Recorder error-catalogue pilot (resource-reference selected):** added
  per-action error declarations for the six recorder tools and a read-only
  resource exposing the 171-code catalogue. The resource-reference approach
  was selected after measurement; inline exceeded both existing context budgets.
  Because some hosts, such as native Copilot, hide tool `_meta`, each recorder
  tool description now names its
  `controldesk://server/error-catalogue/{tool_name}` resource. That resource
  lists every declared code per action, with category, retryability, and
  source (`action` or the shared group); action-specific codes come first.

### Fixed

- A COM call's timeout now counts only its own execution, not the time it
  waits behind other calls, so a call that ran briefly after waiting is no
  longer reported as an unknown-outcome `COM_TIMEOUT`.
- A call that cannot start within its timeout is cancelled and returns the
  new `COM_BUSY` code (category `TIMEOUT`). Nothing was executed, so it is
  retryable for read-only and idempotent tools; state-changing tools report
  it as non-retryable like other retryable codes.
- After a `COM_TIMEOUT`, new calls no longer queue silently behind the
  timed-out call: they return `COM_BUSY` at once, naming the blocking
  operation, until it finishes. The `controldesk://server/connection-status`
  resource gains a `com_thread` field showing the call in progress.
- A COM call that never returns, for example behind a ControlDesk dialog, no
  longer keeps the server process from exiting: shutdown waits at most 5 s to
  close the connection, and the COM thread no longer blocks process exit.
- When no version is explicitly requested, start/attach now prefers an already
  running ControlDesk instance and launches the configured or auto-detected
  version only when none is running. HRESULT `0x80080005` now returns
  `COM_SERVER_EXEC_FAILED` with guidance for startup and Windows-session issues.
- When `attach_only=true` finds no running ControlDesk, the recovery hint now
  explains that ControlDesk can be launched with `attach_only=false` after the
  user approves, instead of only suggesting another attach-only retry.

## [1.0.0] - 2026-12-10

### Upgrade notes

What changes for you when you update from 0.1.0:

- **Breaking:** `force_driver_reset` in
  `controldesk_platform_hardware_manage` now defaults to `false`. Pass `true`
  explicitly to force a driver reset.
- **Breaking:** `controldesk_measurement_raster_manage` action `raster_add`
  now copies an existing raster: pass `platform_name`, `raster_name` (the
  raster to copy) and `new_raster_name`. `raster_interval_ms` is no longer
  accepted, because ControlDesk cannot create a raster from an interval.
- **Only the `core` toolset is listed by default** (48 tools). Bus,
  calibration and ECU diagnostics tools need `CONTROLDESK_TOOLSETS`, for
  example `core,bus` or `all`; a call to a hidden tool returns
  `TOOLSET_DISABLED` naming the setting.
- **Streamable HTTP is not supported.** Configure your client to start the
  server over stdio; `MCP_TRANSPORT=streamable-http` stops the server with a
  message.
- **The `controldesk_<domain>_discover` tools and lazy loading are gone.**
  Every listed tool is available from the start; `TOOL_TTL_ENABLED`,
  `TOOL_TTL_SECONDS` and `COM_RECONNECT_ATTEMPTS` are ignored.
- **Tool arguments are validated strictly.** Strings are no longer converted
  to numbers or booleans, and tools that change state accept their fields only
  inside `params`.
- **`retryable` is stricter.** A lost connection or an open dialog is no
  longer retryable; follow `recovery_hint` and `next_tool` instead.
- **`controldesk_recorder_main_start` no longer overwrites by default.** Pass
  `overwrite_existing=true` to replace an existing measurement file.
- **`controldesk_measurement_data_logger_manage` was rewritten.** Every action
  except `list` needs `platform_name` and `logger_name`; the `configure`
  action and the file settings are gone.
- **Breaking:** the unused `CIRCUIT_OPEN` error code and `CIRCUIT` category were
  removed with the unused circuit breaker.
- The unused `MCP_DEBUG` setting is ignored. Use `LOG_LEVEL=DEBUG` for
  detailed logs.
- Settings can live in `%APPDATA%\ControlDeskMCP\.env`.

### Added

- `controldesk_ecu_diagnostics_link_query` reads a named Diagnostic2 link's
  configured protocol and physical connection type without selecting or
  updating the link. It returns raw ControlDesk codes for unrecognized values.
  The ECU diagnostics setup prompt uses it to verify `configure_link`.

- Read-only `controldesk_recorder_query` action `get_condition` returns the main
  recorder stop condition and, under `start_condition`, its enabled state,
  trigger rule name, trigger delay and recording cycles.
- Measurement signal reads return a `MEASUREMENT_NOT_RUNNING` warning when the
  value is empty and global measurement is stopped.
- Toolsets by ControlDesk licence, chosen with `CONTROLDESK_TOOLSETS`:
  `core` (Main version), `ecu` (ECU Interface Module), `bus` (Bus Navigator),
  `diagnostics` (ECU Diagnostics Module), or `all`. Tools outside the enabled
  toolsets are not listed, and calling one returns `TOOLSET_DISABLED` with the
  setting to change. The catalogue resources list the same tools, and prompts
  follow the same toolsets.
- Read-only mode, `CONTROLDESK_READ_ONLY=true`: only tools annotated
  read-only are listed and run; any other call returns `READ_ONLY_MODE`.
- `controldesk_toolset_enable` adds a toolset during a session. It is listed
  only for clients on protocol 2026-07-28 that subscribe to tool-list changes,
  because only they are known to re-read the tool list; other clients use
  `CONTROLDESK_TOOLSETS`. It also announces prompt-list changes.
- Output schemas and `structuredContent` for every tool, opt-in with
  `MCP_OUTPUT_SCHEMAS=true`. Output schemas describe success results only.
- `controldesk://server/info` reports the enabled `toolsets` (including any
  enabled during the session), `read_only` and `output_schemas`.
- `next_tool` in the error envelope: the tool the recovery hint suggests
  calling next, such as `controldesk_app_start_or_attach`.
- Unknown tool names get a "did you mean" suggestion when the name lacks the
  `controldesk_` prefix or is slightly misspelled. A misspelling is only
  matched against read-only tools, and a removed `*_discover` name gets a
  message saying so instead of a near match such as `*_disconnect`. The
  requested name is not repeated in the error.
- Read-only tools accept flat arguments (`{"action": "get_state"}`) and
  `params` sent as a JSON string, as well as the published
  `{"params": {...}}`. Tools that change state still require the published
  shape; when arguments are not inside `params`, the error now says how to
  write them.
- Per-user settings file `%APPDATA%\ControlDeskMCP\.env`, read before a
  `.env` in the working directory. Before, only the working directory was
  searched, which depends on how each client starts the server.
- The server instructions explain the tool-name suffixes (`_query` and
  `_list` only read; `_manage`, `_io_manage` and `_admin_manage` can change
  state; `_start` and `_stop` are not idempotent).
- Security policy, code of conduct, code owners, and issue and pull-request
  templates.
- `attach_only` mode for `controldesk_app_start_or_attach`.
- Optional `CONTROLDESK_PROCESS_ID` pins an already running ControlDesk
  instance, verifies the registered COM object's process, and prevents MCP
  launch, switch, and quit on that server. Existing configurations are unchanged.
- `dry_run` previews for measurement start and stop and for online
  calibration stop.
- Offset pagination for `controldesk_app_get_logs` and for diagnostic
  vehicle, logical-link, and ODX file lists.
- Invocation records with an input hash, outcome, duration, and W3C trace
  context, plus an `mcp.server.operation.duration` metric that is a no-op
  unless the host installs an OpenTelemetry SDK meter provider. This adds a
  direct `opentelemetry-api` dependency.
- Replay of recorded tool calls that executes only read-only or `dry_run`
  calls.
- `params` may be omitted when every field of a tool's input model is
  optional.
- `COM_STATE_CHANGE_TIMEOUT_MS` for platform connect/disconnect and
  measurement and calibration start/stop.
- Audience and priority annotations on resources.
- `controldesk://project/active-root` reads the current project root from
  the attached ControlDesk instance, including in read-only mode.
- `controldesk_recorder_query` with action='get_config' reads the main
  recorder settings that `configure` writes, including the next
  automatic-naming index. `configure` now returns the replaced settings as
  `previous` so they can be restored, reads them before writing anything, and
  reports a failed write as non-retryable `RECORDER_CONFIGURE_OUTCOME_UNKNOWN`.
- `controldesk_bus_logger_query` `get_state` and `list` report each logger's
  write settings (`overwrite_existing`, `max_duration_seconds`,
  `continuous_ring_mode`, `enable_bus_statistics`, `time_axis_mode`,
  `file_rolling_enabled`). A setting the logger does not expose is `null`
  with a warning.

### Changed

- **Breaking:** only the `core` toolset is listed by default: 48 tools,
  about 120 KB of `tools/list` (about 30k tokens). Set
  `CONTROLDESK_TOOLSETS=all` for all 80 tools (about 195 KB).
- **Breaking:** all tools are registered at startup; lazy loading and
  tool eviction are removed, so the tool list no longer changes during a
  session (except through `controldesk_toolset_enable`). `TOOL_TTL_ENABLED`
  and `TOOL_TTL_SECONDS` are removed and ignored if set.
- **Breaking:** tool arguments are validated in strict JSON mode against the
  published schema; wrongly typed values are rejected instead of coerced.
  Unknown fields are rejected at both levels.
- **Breaking:** `retryable` is true only when repeating the same call
  unchanged may succeed. `COM_DISCONNECTED`, `COM_SERVER_UNAVAILABLE`,
  `COM_SERVER_STOPPING` and `COM_UI_BLOCKING` are no longer retryable: they
  need a reconnect (`controldesk_app_start_or_attach`) or a closed dialog
  first. State-changing tools never report retryable errors, because a
  mutation may already have taken effect.
- **Breaking:** `force_driver_reset` in `controldesk_platform_hardware_manage`
  now defaults to `false`. Pass `true` explicitly to force a driver reset.
- **Breaking:** `overwrite_existing` in `controldesk_recorder_main_start` now
  defaults to `false`, so ControlDesk refuses to replace an existing
  measurement file. The description no longer claims that `false` appends;
  ControlDesk never appends to an existing file.
- **Breaking:** `controldesk_measurement_data_logger_manage` now uses the
  documented `MeasurementConfiguration.DataLoggingPlatforms` API. `create`,
  `activate`, `deactivate`, `start`, `stop` and `remove` require
  `platform_name` and `logger_name`. The `configure` action and the
  `output_file_path`, `file_format` and `overwrite_existing` fields were
  removed because on-platform data loggers have no such settings. Action
  results report `action`, `is_active` and `warnings` instead of
  `started`/`stopped`/`removed`, and `list`/`create` return the platform,
  GUID and state of each logger. A failure
  after a mutation is sent returns non-retryable
  `DATA_LOGGER_OPERATION_OUTCOME_UNKNOWN`. The `manage_data_loggers` prompt
  takes `platform_name` instead of `output_file`.
- `controldesk_recorder_main_stop` returns `output_files` only when the
  recorder was `Running` before the stop, so files from an earlier cycle are
  no longer attributed to this stop. It and the recorder `get_state` query
  also report `elapsed_time_s` from `MainRecorder.ElapsedTime`.
- `controldesk_measurement_start` and `controldesk_measurement_stop`
  descriptions state the documented calibration behavior: starting measurement
  starts online calibration if needed, and stopping measurement leaves it
  running, so callers must use `controldesk_calibration_stop`.
- Tool descriptions follow one template: a specific first sentence, the
  sibling tool to use instead, preconditions, actions with their required
  fields, and safety notes. Tools are named in full ("`controldesk_x` with
  action='y'"), never in call syntax; annotation text and test anecdotes are
  gone. `tests/unit/test_server/test_tool_contract.py` enforces this.
- Input and output schemas no longer carry the `title` keywords generated
  from field names, and output schemas no longer repeat the error envelope,
  which is never returned as structured content.
- `prompts/get` errors (unknown prompt, disabled toolset, invalid argument)
  are invalid-params errors that name the problem; before, clients on
  protocol 2026-07-28 saw "Internal server error".
- `SERVER_VERSION` overrides must be valid semantic versions; invalid values
  stop server startup.
- Negative zero-based bus, recording, and registry indexes are rejected.
- Tool risk annotations are conservative.
- `docs/customer-api/*.json` are generated in-process by
  `scripts/generate_customer_api_docs.py` (every toolset, with output
  schemas), without MCP Inspector or Windows, and CI fails when they differ
  from the code.
- A weekly CI job runs the offline tests against the newest `mcp` 2.x.
- The documentation describes the current code: the README, client guide,
  architecture, error-handling and Inspector guides were corrected, and
  `tests/unit/test_docs_error_codes.py` checks the error-code tables.

### Deprecated

- `controldesk_ecu_diagnostics_link_setup` still accepts its existing actions
  but runs only one setup step per call. For new integrations, use
  `controldesk_ecu_diagnostics_vehicle_manage` for `list_vehicles` and
  `select_vehicle`. Use `controldesk_ecu_diagnostics_link_manage` with
  `list_links`, `select_link`, or `configure_link` instead of
  `list_logical_links`, `select_logical_link`, or `configure_logical_link`,
  respectively; `list_interfaces` and `select_interface` keep their names.
  Use the `ecu_diagnostics_setup_workflow` prompt for the full sequence.
  Successful results now also carry a `deprecation` object with the stable
  code `TOOL_DEPRECATED` and the `replacement_tool` and `replacement_action`
  for the called action. The other result fields are unchanged.

### Removed

- **Breaking:** the Streamable HTTP transport and `scripts/serve-http.ps1`.
  HTTP had no authentication, and on this release line it rejected every
  request with 421. `MCP_TRANSPORT=streamable-http` now stops the server at
  startup with a clear "not supported yet" message (exit code 2).
- **Breaking:** the 14 `controldesk_<domain>_discover` catalogue tools. They
  repeated what `tools/list` already says and dated from lazy loading; three
  still said "Call this tool first". Use the tool list, the catalogue
  resources, or `controldesk_toolset_enable`.
- **Breaking:** the unused COM guard (`guarded_dispatch`, `com_guard`) and
  circuit breaker, with the `CIRCUIT_OPEN` error and `CIRCUIT` category that
  only they could produce. No tool call went through them; the docs described
  them as active.
- **Breaking:** `COM_RECONNECT_ATTEMPTS`, which changed nothing, and its entry
  in `controldesk://server/info`. An existing value is ignored. After
  ControlDesk closes, `controldesk_app_start_or_attach` connects again.
- `MCP_DEBUG`, which nothing read. Use `LOG_LEVEL=DEBUG` for detailed
  logs; an existing `MCP_DEBUG` value is ignored.

### Fixed

- `controldesk_variable_data_set_manage` with `activate_working_page` or
  `activate_reference_page` now returns `BRIDGE_NO_DATA_SETS` (precondition)
  when the active variable descriptions have no such data set, such as VEOS
  SDF descriptions. Before, it failed with `BRIDGE_UNKNOWN`.
- `controldesk_project_list_recent` now returns subsequent pages across
  project roots. `count` is the page size, `total_count` is the full count,
  and `next_offset` is null when `has_more` is false.
- Tools that read caller-selected files, including starting a configured bus
  replay, now advertise `openWorldHint: true`. Tool behavior is unchanged.
- The `controldesk_measurement_recording_manage` description now says that
  every `bookmark_add` adds another bookmark, even with the same title, and
  that bookmark indexes shift after a removal. Behavior is unchanged.
- `controldesk_app_start_or_attach` results now include `controldesk_release`,
  the connected release in the `2026-B` form that the `controldesk_version`
  input and error messages use. The existing `controldesk_version` result
  field still holds the build number ControlDesk reports, such as `26.2`.
- When arguments are sent outside the `params` object, the `INVALID_ARGUMENT`
  recovery hint now shows an example with the called tool's own first action,
  or `{"params": {...}}` for tools without an `action`, instead of always
  `action: "get_state"`.
- Closing ControlDesk no longer leaves the server stuck. The connection used
  to stay `CONNECTED` with a dead COM object, so every call failed until the
  MCP server was restarted. A call that finds ControlDesk gone now marks the
  connection lost, and `controldesk_app_start_or_attach` checks the connection
  is alive and connects again.
- `COM_TIMEOUT_MS` now sets the default timeout for COM calls. It
  defaulted to 120000 ms but was never used; calls always waited 8000 ms. The
  default is now 8000 ms, so behaviour is unchanged unless you set it.
- `--version` prints the package version. Before, it preferred installed
  package metadata, which can be stale in a checkout and is missing from the
  executable. `ControlDeskMCP.exe` now carries a Windows file version, and
  the release workflow fails if either differs from the release tag.
- An invalid setting, such as an unknown toolset or a non-numeric timeout,
  stops the server with one line per setting naming the variable and the
  problem, and exit code 2. Before, it printed a Python traceback.
- Prompts named tool parameters and actions that do not exist, so the
  model's calls failed validation: `name=` and `file_path=` in the bus,
  tool window and data logger prompts, `project_path` for
  `controldesk_project_open`, recorder pause and resume, and calibration page
  copies while calibration runs. Every prompt is now rendered in tests and
  its tool calls checked against the tool schemas.
- Error messages and recovery hints name tools by their full registered name
  (`controldesk_platform_query` instead of `platform_query(...)`), and the
  "not connected" error points to `controldesk_app_start_or_attach` instead
  of `connect()`, which is not a tool.
- `controldesk_recorder_main_start` now reports a definite, non-retryable
  `RECORDER_START_REFUSED` when ControlDesk rejects the start and the recorder
  is still Idling (for example, an existing output file with
  `overwrite_existing=False`). Previously this returned
  `RECORDER_OPERATION_OUTCOME_UNKNOWN`, which is still used when the state
  after the failure cannot be confirmed.
- `controldesk_app_start_or_attach` with `attach_only=True` and no
  `controldesk_version` now attaches to the running ControlDesk instance. The
  configured `CONTROLDESK_VERSION` is preferred when it is running; otherwise
  the newest running version is used and a warning names the skipped
  configured version. When the requested version is not running, the error's
  recovery hint lists the running versions, and the dry-run preview reports
  `running_versions` and whether the attach would succeed.
- MCP initialization and modern discovery now advertise the configured server
  version consistently with the server-info resource.
- Unknown tool names now return a JSON-RPC invalid-parameters error instead of
  an execution error.
- Unknown outer tool arguments are rejected before execution and disallowed in
  the published input schemas, preventing misplaced preview flags from being
  silently ignored.
- Invalid tool arguments now return a machine-readable `INVALID_ARGUMENT`
  envelope without including rejected values.
- Domain failures now return directly parseable JSON error envelopes without
  an SDK text prefix, with `isError` set.
- Unexpected tool failures now report a non-retryable
  `TOOL_OUTCOME_UNKNOWN` error instead of an unstructured SDK message.
- Layout failure and project-COM/STA diagnostic logs no longer include
  caller-supplied names, paths, or exception messages. Service logs and
  unexpected-error envelopes also omit caller values and non-COM exception
  text.
- Measurement state is read from the documented `IsMeasuring` property.
- Measurement raster listing traverses each measurement platform's raster
  collection and converts sampling periods from seconds to milliseconds.
  Rasters without a fixed positive sampling period report a null interval;
  enumeration failures retain their COM member and HRESULT diagnostics.
- Measurement raster `raster_add` and `raster_remove` used a raster
  collection that ControlDesk does not have, so they always failed. `raster_add`
  now creates an additional raster from an existing platform raster, and
  `raster_remove` removes only such additional rasters; platform rasters
  return `MEASUREMENT_RASTER_NOT_REMOVABLE`. `raster_list` entries now include
  `is_additional` and `original_raster`. A COM failure during the add keeps its
  interface, method and HRESULT; if reading the new raster back fails, the
  result is the non-retryable `MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN`.
- The time-limit stop condition writes the documented numeric
  `StopConditionType`, sets the limit before enabling it, and returns the
  previous settings. A partial write returns the non-retryable
  `RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN`. Tool and prompt guidance now
  state that conditions apply only when the recorder starts with
  `with_trigger=true`.
- Platform, measurement, online and proposed calibration, recorder, and bus
  logger, monitor, and replay lifecycle actions check the current state
  first. They report explicit no-ops and return non-retryable errors when the
  outcome is unknown.
- Variable writes check writability on the COM thread. Array listing is
  corrected, and mismatched curve or map access is rejected. `variable_write`
  previews apply the same name resolution, writability, and type checks as
  the write, and report the fields each action writes.
- Bus and recorder tools report `BRIDGE_NO_PROJECT`, `BRIDGE_NO_EXPERIMENT`,
  and `BRIDGE_SYSTEM_NOT_FOUND` in that order of precedence. Bus filter
  `list` returns `total_count`.
- Project, bus monitor, layout, instrument, recorder, and diagnostics calls
  are aligned with the documented ControlDesk COM contracts.
- `scripts/debug.ps1` no longer offers an HTTP mode that could not start.

## [0.1.0] - 2026-07-30

### Added

- Initial ControlDesk MCP Server release.
- MCP tools for ControlDesk application, project, platform, measurement,
  calibration, variable, instrument, layout, recorder, and bus operations.
