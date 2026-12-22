# dSPACE ControlDesk MCP Server

This MCP server automates dSPACE ControlDesk through its COM automation interface.
It lets MCP clients use ControlDesk for application lifecycle, projects and
experiments, platforms, measurement and calibration, variables, instruments,
layouts, recorder operations, and bus logging, monitoring, and replay.

ControlDesk MCP provides a controlled way for AI-assisted workflows to inspect
and operate an existing ControlDesk setup while preserving the normal
ControlDesk project and experiment workflow.

> **Early release:** This MCP server is an initial release. dSPACE plans to
> extend and improve the server — additional tools, improved AI guidance, and
> broader workflow coverage — in future releases.

## Prerequisites

- **Windows** with dSPACE ControlDesk installed and licensed.
  ControlDesk 2025-A or later is supported; ControlDesk 2026-A is recommended.
- **An MCP-compatible client application** that supports the Model Context
  Protocol (MCP) and can launch and communicate with MCP servers via the STDIO
  transport. Examples:
    - Visual Studio Code with the GitHub Copilot extension
    - Claude Desktop
    - Cursor or Claude Code
- **PowerShell** — available by default on Windows; required to run the server
  launcher script and development scripts.

Set `CONTROLDESK_VERSION` to a version such as `2026-A` when a specific
ControlDesk version is required. Leave it unset to use the newest detected
installation.

## Installation

### Released executable

1. Download `ControlDeskMCP.exe` and `ControlDeskMCP.exe.sha256` from the
   required GitHub release.
2. Verify the download:

    ```powershell
    (Get-FileHash .\ControlDeskMCP.exe -Algorithm SHA256).Hash
    ```

    Compare the result with `ControlDeskMCP.exe.sha256` from the same release.

3. Configure the MCP client to execute the downloaded `ControlDeskMCP.exe`.

The executable contains the Python runtime and all server dependencies (including
the MCP SDK). It does not require a separate Python, `uv`, or any additional
package installation.

### Source checkout

Use this workflow only when developing or running a local checkout. Install a
64-bit Python 3.11 or newer and `uv` from
<https://docs.astral.sh/uv/getting-started/installation/>.

> **Note:** The released executable already bundles the Python runtime and
> all dependencies, including the MCP Python SDK. A separate Python
> installation is only needed for development from source.

1. Clone the repository and open its root folder.
2. Create the project environment and install runtime dependencies:

    ```powershell
    uv sync
    ```

3. For local development, install the development dependencies as well:

    ```powershell
    uv sync --extra dev
    ```

`uv sync` is the developer workflow and resolves dependencies from
`pyproject.toml`. Run `uv lock` only when you intentionally want to create a
local lockfile for your environment.

## Using With an MCP Client

> **How the MCP server runs:** Despite the name "server", ControlDesk MCP runs
> as a **local subprocess** launched by the MCP client on the same Windows
> machine as ControlDesk. It communicates over **stdin/stdout** (STDIO
> transport) and is not accessible from outside the local machine. It is not a
> multi-user server and does not open any network port in the default
> configuration.

1. In your MCP client, add a new **stdio** MCP server.
2. Configure the server to call the released executable. For a source checkout,
   use [ControlDeskMCP.cmd](ControlDeskMCP.cmd), which starts the server through
   `uv` from the repository directory.

    ```powershell
    C:\path\to\ControlDeskMCP\ControlDeskMCP.exe
    ```

    For example, configure the server in `.vscode/mcp.json` as follows:

    ```json
    {
        "servers": {
            "controlDesk": {
                "type": "stdio",
                "command": "C:/path/to/ControlDeskMCP/ControlDeskMCP.exe",
                "args": [],
                "cwd": "${workspaceFolder}"
            }
        }
    }
    ```

    To select a particular installed ControlDesk release, or to list the tools
    of a licensed module (see [Toolsets](#toolsets-and-context-size)), add
    environment values:

    ```json
    {
        "env": {
            "CONTROLDESK_VERSION": "2026-A",
            "CONTROLDESK_TOOLSETS": "core,bus"
        }
    }
    ```

3. Reload or reconnect MCP servers in the client.

The workspace configuration in [.vscode/mcp.json](.vscode/mcp.json) is useful
for source development. A released executable can be placed in a stable
directory and referenced by its absolute path.

Settings can also go in `%APPDATA%\ControlDeskMCP\.env`, which the server
finds whichever folder the client starts it in. A `.env` in that start folder
and the client's `env` block override it. See
[Settings files](docs/clients.md#settings-files) for every setting.

The server supports only the stdio transport. `MCP_TRANSPORT=streamable-http`
stops it at startup with a message, and an invalid setting stops it with one
line naming the setting and exit code 2.

## Typical ControlDesk Workflow

The appropriate sequence depends on the task, but a normal online workflow is:

1. `controldesk_app_start_or_attach`
2. `controldesk_project_open`, or `controldesk_project_list_recent` to find a
   project
3. `controldesk_platform_manage` and `controldesk_platform_connect`, when
   communication with an ECU or virtual platform is required
4. Use the required measurement, calibration, variable, recording, or bus tool
5. Stop active measurement, calibration, and recorder operations before calling
   `controldesk_platform_disconnect`
6. Call `controldesk_app_stop` only when ControlDesk should be closed

The server's instructions explain the tool-name suffixes to the model: tools
ending in `_query` or `_list` only read; `_manage`, `_io_manage` and
`_admin_manage` tools can change ControlDesk state, and `_start` and `_stop`
tools are not idempotent. MCP prompts such as
`start_automation_session` walk through common workflows in clients that show
prompts.

Every tool returns its result as JSON text. Domain failures set `isError` and
return a JSON error envelope with an error code, a `retryable` flag, a
recovery hint and, where one applies, `next_tool`: the tool to call next. See
[Error handling](docs/error-handling.md).

Tool arguments go inside a `params` object, as the published schema shows:
`{"params": {"action": "get_state"}}`. Read-only tools also accept the fields
without `params` and `params` sent as a JSON string; tools that change state
accept only the published shape. Unknown fields are rejected at either level.
Invalid arguments are rejected before the tool executes with a non-retryable
`INVALID_ARGUMENT` error that names the affected fields and says how to write
them. Rejected values and mapping keys are omitted; unknown parameter names
are reported. An unknown tool name returns a JSON-RPC `-32602` error that
suggests the registered name when the `controldesk_` prefix is missing or the
name is a slight misspelling of a read-only tool; a removed `*_discover` name
is reported as removed. The requested name is not repeated.
An unexpected execution failure returns non-retryable `TOOL_OUTCOME_UNKNOWN`:
inspect the relevant ControlDesk state before considering another call.
Layout failure diagnostics omit caller-supplied names and backend exception
messages or tracebacks because they can echo sensitive data. Error codes and
invocation trace identifiers remain available. Other diagnostic and
returned error messages may contain ControlDesk details and should be handled
accordingly.

The start/attach tool's `force_version_switch` can quit a different ControlDesk
instance only when this MCP server is connected to it. With no explicit version,
it first attaches to an already-running instance (configured version first,
otherwise the newest running version), and launches the configured or
auto-detected version only if none is running. An explicit version targets that
version and may launch it even if another version is already running. Use its
dry run and check unsaved work before switching; the preview cannot determine
every effect of launching another version. To prohibit launch or quit, set
`attach_only=True` and `force_version_switch=False`.
If the running COM object is unavailable, the tool returns
`COM_ACTIVE_OBJECT_UNAVAILABLE` in attach-only mode instead of launching. If
COM activation fails with `0x80080005`, the tool returns `COM_SERVER_EXEC_FAILED`
with guidance about ControlDesk startup and Windows sessions. After ControlDesk
has been closed, an attach-only call connects only to a running instance and
never launches one. After a server reload,
first run an attach-only dry run and confirm `current_state.attach_only` is
`true`; older server processes may ignore the new option.
Setting `make_visible=False` leaves the window's visibility unchanged. A
successful start/attach reports the window visibility and state observed after
the operation; either can be `null` with a warning if it cannot be read.
Unrecognized visibility values produce `WINDOW_VISIBILITY_UNKNOWN` rather than
being guessed.

`controldesk_measurement_recording_manage(action="list_recordings")` lists
measurements currently opened in the data pool; it is not an inventory of every
recording file.
`controldesk_recorder_signal_manage(action="list_signals")` reports the
connection path supplied by ControlDesk. If required signal metadata cannot be
read, the query returns an error instead of guessing its contents.
`controldesk_recorder_query(action="get_state")` reports files from the most
recent recording in `last_recorded_files`, not the configured output filename.
For a recorder waiting for its start trigger, `is_running` is false even though
the recorder has been started. Recorder dry runs check the full state; a start
preview does not verify measurement or recorder-configuration preconditions.
After a successful recorder start or stop, unreadable metadata is `null` with a
warning rather than an indication that the operation failed. A stop result
reports `last_recorded_files` separately; those files may predate the stop.
`output_files` is `null` when the files produced by that stop cannot be proven.

The measurement configuration's legacy `platforms_connected` field lists
measurement-platform names, not connection states. A measurement signal's
`is_connected` indicates whether an instrument on a layout uses it, not
whether its platform is online. For platform connectivity, use
`controldesk_platform_query` with `action="list"`, then with
`action="get_connection_state"` and the `platform_name`.

All tool inputs reject unknown fields instead of silently ignoring them, so a
misspelled option such as `dryrun` cannot fall back to a real mutation. Missing
required fields and invalid values produce MCP tool errors naming the affected
parameter. Existing defaults and accepted value conversions are unchanged;
this is not a global strict-type policy.

> **ControlDesk VEOS platform:** When a VEOS platform is configured in the
> experiment, `controldesk_platform_connect` starts the VEOS process via
> its command-line interface rather than COM. All subsequent measurement,
> calibration, and variable operations then proceed the same as with hardware
> platforms. Ensure the VEOS executable is correctly configured in the
> ControlDesk experiment before connecting.

## Available MCP Tool Domains

| Toolset | ControlDesk licence | Domains |
| --- | --- | --- |
| `core` | Main version | Application lifecycle and windows; projects and experiments; platforms and online connections; measurements, triggers and data loggers; variables and variable descriptions; instruments and layouts; Recorder Main; tool windows |
| `ecu` | ECU Interface Module | Online calibration, calibration pages, data sets, proposed calibration |
| `bus` | Bus Navigator | Bus logging, bus monitoring, bus replay, bus filters |
| `diagnostics` | ECU Diagnostics Module | ECU diagnostics |

The licence for each toolset is inferred from the ControlDesk product
documentation and has not yet been checked against a licensed installation.
The tools of the enabled toolsets are also listed by the MCP resources
`controldesk://server/tool-catalog` and `controldesk://server/tool-groups`.

## Toolsets and Context Size

Every listed tool costs model context on every turn, and a tool for a module
you have not licensed can only fail. The server therefore lists only the
toolsets named in `CONTROLDESK_TOOLSETS`:

- Default `core`: 48 tools, about 120 KB of `tools/list` (about 30k tokens).
- `all`: 80 tools, about 195 KB. `core` is always included.
- A call to a tool outside the enabled toolsets returns `TOOLSET_DISABLED`,
  naming the toolset, its licence and the setting to change.
- `CONTROLDESK_READ_ONLY=true` lists and runs only read-only tools (14 with
  `core`); any other call returns `READ_ONLY_MODE`. Unlike tool annotations,
  this is enforced by the server.
- `MCP_OUTPUT_SCHEMAS=true` publishes output schemas and returns
  `structuredContent`, for clients that consume structured results. It is off
  by default because it adds about 75 KB with `core` or 120 KB with `all` to
  `tools/list`.
- Prompts follow the toolsets: bus, calibration and diagnostics prompts are
  listed only when their toolset is enabled.

The tool list stays the same for the whole server process. The one exception
is opt-in: clients on MCP protocol 2026-07-28 that subscribe to tool-list
changes also get `controldesk_toolset_enable`, which adds a toolset during the
session. See [Toolsets](docs/clients.md#toolsets).

Legacy initialization, modern `server/discover`, and the
`controldesk://server/info` resource report the same server version, defaulting
to the package version; `SERVER_VERSION` overrides the advertised value and
must be a semantic version (an invalid override stops startup).

## Invocation Logs

Every MCP tool call emits a JSON Lines record to stderr, even when `LOG_LEVEL`
is above `INFO`. Stdout remains reserved for the MCP protocol. Each record
includes the tool name, server package version (tools are not independently
versioned), duration, outcome code, and trace/span IDs. Known domain failures
use their error code; invalid arguments, unknown tools, internal failures, and
cancellations have separate outcome codes. Cancellation does not establish
whether an already-running COM operation stopped.

The input reference is an HMAC-SHA256 of the canonical arguments with a random
process-local key. Equal inputs can be correlated within one server process,
but not across restarts. Invocation records do not contain raw arguments,
request metadata, exception details, or unknown tool names. If an input cannot
be serialized for hashing, `InputHash` is `null` and `InputHashStatus` is
`UNAVAILABLE`; the request is still handled. SDK tool-failure messages that
could expose inputs are replaced by the invocation record. Other diagnostic
logs have not been comprehensively audited for sensitive data.

Valid W3C `traceparent` and `tracestate` request metadata are continued and
the context follows work onto the COM thread. Invalid context starts a new
trace. Without an OpenTelemetry provider the server creates local, non-exported
span IDs for log correlation; it does not configure a trace exporter.

## Server Verification

The following commands run without a live ControlDesk installation:

```powershell
# Print the server version
ControlDeskMCP.cmd --version

# List tools available under the current settings
ControlDeskMCP.cmd --list-tools

# List all registered resources
ControlDeskMCP.cmd --list-resources

# List all registered prompts
ControlDeskMCP.cmd --list-prompts
```

## Development

Run the uv-based setup once after cloning:

```powershell
.\scripts\setup.ps1
```

Run the quality gate after changes:

```powershell
.\scripts\quality-gate.ps1
```

The quality gate runs ruff lint and format checks, the tool-decorator
validator, the layer check, and a check that `docs/customer-api` matches the
code, then every offline test under `tests/`. Windows CI runs the same checks.
The tests include MCP wire-protocol tests, the tool-description and prompt
contracts, and a `tools/list` size budget, and require at least 80% combined
line and branch coverage of `controldesk_mcp`. CI tests Python 3.11, 3.12, and
3.13 independently, and a weekly job runs the tests against the newest `mcp`
2.x. To run just the tests with the same coverage gate:

```powershell
uv run pytest tests -m "not integration" --cov=controldesk_mcp --cov-report=term-missing:skip-covered
```

Start the MCP Inspector to browse tool schemas and test calls. Node.js 18 or
newer must be available on `PATH`.

In VS Code, press **F5** and select **"Debug ControlDesk MCP Server"**. VS Code
waits for the debugger and starts the MCP Inspector with the server
pre-configured; click **Connect**, and the Inspector starts the server over
stdio under `debugpy`, which attaches to VS Code. `debugpy` comes with the
`dev` extra.

See [docs/mcp-inspector.md](docs/mcp-inspector.md) for full details.

Integration tests need a live ControlDesk installation and are skipped by the
normal quality gate. Run them explicitly when needed:

```powershell
uv run pytest -m integration
```

## Troubleshooting

- **`uv` is not recognized:** install `uv` and open a new terminal so it is on `PATH`.
- **Python version or bitness error:** use 64-bit Python 3.11 or newer.
- **ControlDesk is not found:** verify the installation and license; optionally
  set `CONTROLDESK_VERSION` to the installed release, for example `2026-A`.
- **COM call is blocked or rejected:** close modal dialogs in ControlDesk and retry.
- **A tool call times out or ControlDesk exits:** call `controldesk_app_get_logs` for
  candidate ControlDesk log files, then reattach with `controldesk_app_start_or_attach`.
  The server notices that ControlDesk is gone and connects again; it does not
  need a restart. Long operations have their own timeouts
  (`COM_STATE_CHANGE_TIMEOUT_MS`, `COM_LAUNCH_TIMEOUT_MS`); other calls use
  `COM_TIMEOUT_MS` (8000 ms by default).
- **A tool returns `TOOLSET_DISABLED`:** add the toolset the error names to
  `CONTROLDESK_TOOLSETS` (for example `core,bus`) and restart the server.
- **A tool returns `READ_ONLY_MODE`:** `CONTROLDESK_READ_ONLY` is `true`;
  remove it to allow changes.
- **Variable lookup is ambiguous:** allow resolver fallback to complete, review the
  top candidates returned by `resolution_details`, and retry with the selected
  candidate path.
- **Grouped instrument phrases resolve poorly:** list the variables with `controldesk_variable_list` (`action="list_all"`),
  verify the active variable description, and retry with the same phrase.
- **Verify the server without an AI client:** run `ControlDeskMCP.exe --list-tools`
  from a terminal to confirm the server starts and lists the tools of the
  enabled toolsets, independently of any MCP client.
- **Test the COM API independently:** open PowerShell and check that ControlDesk
  COM automation is reachable before using the MCP server:

    ```powershell
    $app = New-Object -ComObject ControlDeskNG.Application
    $app.GetType().FullName
    ```

    If this fails, the COM server is not registered or ControlDesk is not installed
    correctly. Fix the ControlDesk installation before troubleshooting the MCP server.

- **MCP client cannot launch the server or sees no tools:** verify the absolute
  path to `ControlDeskMCP.exe` in the client configuration is correct and the file
  exists. In VS Code, confirm that Copilot is signed in and that `mcp.json` is
  valid. Some clients require explicit permission to launch subprocess executables.

## Further Documentation

- [Documentation index](docs/README.md)
- [MCP Inspector guide](docs/mcp-inspector.md)
- [Client configuration and examples](docs/clients.md)
- [Server architecture](docs/architecture.md)
- [Error handling](docs/error-handling.md)
- [Release verification and artifact policy](docs/release.md)
- [Variable resolution behavior and operator guide](docs/variable-resolution.md)
- [Security policy](SECURITY.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Changelog](CHANGELOG.md)

## Support

For technical questions and issues related to the dSPACE MCP Servers and related GitHub repositories, please open a GitHub issue.

As a valued dSPACE customer, you are always welcome to contact dSPACE Support
directly via [http://www.dspace.com/go/supportrequest](http://www.dspace.com/go/supportrequest).

## License

Copyright 2026 dSPACE GmbH

Licensed under the [Apache License, Version 2.0](LICENSE.txt). You may not use
this software except in compliance with the License. A copy of the License is
included in this repository as `LICENSE.txt`.

Unless required by applicable law or agreed to in writing, software distributed
under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR
CONDITIONS OF ANY KIND. See the License for the specific language governing
permissions and limitations under the License.
