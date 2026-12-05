# Changelog

All notable changes to ControlDesk MCP Server are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `controldesk_toolset_enable` adds a toolset during a session. It is listed
  only for clients on protocol 2026-07-28 that subscribe to tool-list changes,
  because only they are known to re-read the tool list; other clients use
  `CONTROLDESK_TOOLSETS`.
- Read-only mode, `CONTROLDESK_READ_ONLY=true`: only tools annotated
  read-only are listed and run; any other call returns `READ_ONLY_MODE`.
- Toolsets by ControlDesk licence, chosen with `CONTROLDESK_TOOLSETS`:
  `core` (Main version), `ecu` (ECU Interface Module), `bus` (Bus Navigator),
  `diagnostics` (ECU Diagnostics Module), or `all`. Tools outside the enabled
  toolsets are not listed, and calling one returns `TOOLSET_DISABLED` with the
  setting to change. The catalogue resources list the same tools.
- `next_tool` in the error envelope: the tool the recovery hint suggests
  calling next, such as `controldesk_app_start_or_attach`.
- Unknown tool names get a "did you mean" suggestion when the name lacks the
  `controldesk_` prefix or is slightly misspelled. The requested name is not
  repeated in the error.
- Read-only tools accept flat arguments (`{"action": "get_state"}`) and
  `params` sent as a JSON string, as well as the published
  `{"params": {...}}`. Tools that change state still require the published
  shape; when arguments are not inside `params`, the error now says how to
  write them.
- Per-user settings file `%APPDATA%\ControlDeskMCP\.env`, read before a
  `.env` in the working directory. Before, only the working directory was
  searched, which depends on how each client starts the server.
- Governance and contribution guidance for external collaboration.
- `attach_only` mode for `controldesk_app_start_or_attach`.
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
- Output schemas for measurement tools, and audience and priority
  annotations on resources.

### Removed

- The unused COM guard (`guarded_dispatch`, `com_guard`) and circuit
  breaker, with the `CIRCUIT_OPEN` error and `CIRCUIT` category that only
  they could produce. No tool call went through them; the docs described
  them as active.
- `COM_RECONNECT_ATTEMPTS`, which changed nothing, and its entry in
  `controldesk://server/info`. An existing value is ignored. After
  ControlDesk closes, `controldesk_app_start_or_attach` connects again.
- The 14 `controldesk_<domain>_discover` catalogue tools. They repeated what
  `tools/list` already says and dated from lazy loading; three still said
  "Call this tool first". Use the tool list, the catalogue resources, or
  `controldesk_toolset_enable`.

### Changed

- `docs/customer-api/*.json` are generated in-process by
  `scripts/generate_customer_api_docs.py` (every toolset, with output
  schemas), without MCP Inspector or Windows, and CI fails when they differ
  from the code. They were regenerated: 79 tools, 27 prompts.
- A weekly CI job runs the offline tests against the newest `mcp` 2.x.
- Tool descriptions follow one template: a specific first sentence, the
  sibling tool to use instead, preconditions, actions with their required
  fields, and safety notes. Tools are named in full ("`controldesk_x` with
  action='y'"), never in call syntax; annotation text and test anecdotes are
  gone. `tests/unit/test_server/test_tool_contract.py` enforces this.
- Prompts are listed and rendered only for enabled toolsets, and
  `controldesk_toolset_enable` also announces prompt-list changes.
- `prompts/get` errors (unknown prompt, disabled toolset, invalid argument)
  are invalid-params errors that name the problem; before, clients on
  protocol 2026-07-28 saw "Internal server error".

- Only the `core` toolset is listed by default: 48 tools, about 120 KB of
  `tools/list` (about 30k tokens), down from 93 tools and 214 KB. Set
  `CONTROLDESK_TOOLSETS=all` for every remaining tool.
- Output schemas and `structuredContent` are off by default; set
  `MCP_OUTPUT_SCHEMAS=true` to turn them on. Tools still return the same JSON
  text. The default `tools/list` is now about 210 KB (about 54k tokens), down
  from 577 KB.
- Input and output schemas no longer carry the `title` keywords generated
  from field names; `tools/list` shrinks by another 53 KB.
- Output schemas list only success results. The error envelope, which is
  never returned as structured content, is no longer repeated in 80 output
  schemas; `tools/list` shrinks from about 577 KB to 383 KB. Structured
  content is unchanged.
- `retryable` is now true only when repeating the same call unchanged may
  succeed. `COM_DISCONNECTED`, `COM_SERVER_UNAVAILABLE`,
  `COM_SERVER_STOPPING` and `COM_UI_BLOCKING` are no longer retryable: they
  need a reconnect (`controldesk_app_start_or_attach`) or a closed dialog
  first.
- `SERVER_VERSION` overrides must be valid semantic versions; invalid values
  stop server startup.
- All tools are registered at startup, so the tool list no longer changes
  during a session.
- **Breaking:** `force_driver_reset` in `controldesk_platform_hardware_manage`
  now defaults to `false`. Pass `true` explicitly to force a driver reset.
- Tool arguments are validated in strict JSON mode against the published
  schema; wrongly typed values are rejected instead of coerced.
- Negative zero-based bus, recording, and registry indexes are rejected.
- Tool risk and retry hints are conservative. State-changing tools never
  report retryable errors, because a mutation may already have taken effect.

### Fixed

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
- Closing ControlDesk no longer leaves the server stuck. The connection used
  to stay `CONNECTED` with a dead COM object, so every call failed until the
  MCP server was restarted. A call that finds ControlDesk gone now marks the
  connection lost, and `controldesk_app_start_or_attach` checks the connection
  is alive and connects again.
- `MCP_TRANSPORT=streamable-http` now stops the server at startup with a
  clear "not supported yet" message (exit code 2). Before, the server started
  but rejected every HTTP request with 421.
- `COM_TIMEOUT_MS` now sets the default timeout for COM calls. It
  defaulted to 120000 ms but was never used; calls always waited 8000 ms. The
  default is now 8000 ms, so behaviour is unchanged unless you set it.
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
  an SDK text prefix.
- Unexpected tool failures now report a non-retryable
  `TOOL_OUTCOME_UNKNOWN` error instead of an unstructured SDK message.
- Layout failure and project-COM/STA diagnostic logs no longer include
  caller-supplied names, paths, or exception messages. Service logs and
  unexpected-error envelopes also omit caller values and non-COM exception
  text.
- Measurement state is read from the documented `IsMeasuring` property.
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

## [0.1.0] - 2026-07-27

### Added

- Initial ControlDesk MCP Server release.
- MCP tools for ControlDesk application, project, platform, measurement,
  calibration, variable, instrument, layout, recorder, and bus operations.
