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
> all dependencies, including the MCP SDK (FastMCP). A separate Python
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

    To select a particular installed ControlDesk release, add an environment value:

    ```json
    {
        "env": {
            "CONTROLDESK_VERSION": "2026-A"
        }
    }
    ```

3. Reload or reconnect MCP servers in the client.

The workspace configuration in [.vscode/mcp.json](.vscode/mcp.json) is useful
for source development. A released executable can be placed in a stable
directory and referenced by its absolute path.

## Typical ControlDesk Workflow

The appropriate sequence depends on the task, but a normal online workflow is:

1. `controldesk_app_start_or_attach(...)`
2. `controldesk_project_open(...)` or `controldesk_project_discover(...)`
3. `controldesk_platform_manage(...)` and `controldesk_platform_connect(...)`, when communication with
   an ECU or virtual platform is required
4. Use the required measurement, calibration, variable, recording, or bus tool
5. Stop active measurement, calibration, and recorder operations before calling
   `controldesk_platform_disconnect(...)`
6. Call `controldesk_app_stop(...)` only when ControlDesk should be closed

Use the relevant `*_discover()` tool when a domain offers additional on-demand
operations. Tool calls return structured results; domain failures set `isError`
and return a JSON error envelope containing an error code, retryability
indicator, and recovery hint.
Unknown tool names and malformed tool-call requests instead return a JSON-RPC
`-32602` error; refresh the tool list and correct the request before retrying.
Tool arguments must match the published schema: place tool-specific fields
inside `params`, and do not send unknown fields at either level. Invalid
arguments are rejected before the tool executes with a non-retryable
`INVALID_ARGUMENT` error that identifies the affected fields. Rejected values
and mapping keys are omitted; unknown parameter names are reported.
An unexpected execution failure returns non-retryable `TOOL_OUTCOME_UNKNOWN`:
inspect the relevant ControlDesk state before considering another call.
Layout failure diagnostics omit caller-supplied names and backend exception
messages or tracebacks because they can echo sensitive data. This temporarily
deviates from the logging guideline's exception-detail requirement; error codes
and invocation trace identifiers remain available. Other diagnostic and
returned error messages may contain ControlDesk details and should be handled
accordingly.

The start/attach tool's `force_version_switch` can quit a different ControlDesk
instance only when this MCP server is connected to it. When disconnected, the
tool may attempt to launch another version without explicitly quitting an
already-running instance. Use its dry run and check unsaved work before
switching; the preview cannot determine every effect of launching another version.
To attach without launching or quitting ControlDesk, specify the intended
`controldesk_version` and set `attach_only=True` and `force_version_switch=False`.
If the running COM object is unavailable, the tool returns
`COM_ACTIVE_OBJECT_UNAVAILABLE` instead of launching. Reconnecting an
attach-only connection also cannot launch an instance. After a server reload,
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
`controldesk_platform_discover()` followed by
`controldesk_platform_query(action="get_connection_state", platform_name=...)`.

All tool inputs reject unknown fields instead of silently ignoring them, so a
misspelled option such as `dryrun` cannot fall back to a real mutation. Missing
required fields and invalid values produce MCP tool errors naming the affected
parameter. Existing defaults and accepted value conversions are unchanged;
this is not a global strict-type policy.

> **ControlDesk VEOS platform:** When a VEOS platform is configured in the
> experiment, `controldesk_platform_connect(...)` starts the VEOS process via
> its command-line interface rather than COM. All subsequent measurement,
> calibration, and variable operations then proceed the same as with hardware
> platforms. Ensure the VEOS executable is correctly configured in the
> ControlDesk experiment before connecting.

## Available MCP Tool Domains

- Application lifecycle and ControlDesk windows
- Projects and experiments
- Platforms and online connections
- Measurements, triggers, and data loggers
- Online calibration and calibration data sets
- Variables and variable descriptions
- Instruments and layouts
- Recorder Main
- Bus logging, bus monitoring, and bus replay

The complete, current catalog is available through the MCP resources
`controldesk://server/tool-catalog` and `controldesk://server/tool-groups`.

## Tool Discovery

All 93 tools are registered at startup and remain available for the full server
process lifetime. The sorted tool list is stable; it does not rely on
`tools/list_changed` or discovery-triggered registration. The `*_discover` tools
and domain catalog resources remain optional guides and do not activate tools.
The project tools include mutating actions, which require appropriate
authorization. Legacy initialization, modern `server/discover`, and the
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

# List all registered tools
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

The quality gate and Windows CI run every offline test under `tests/`,
including MCP wire-protocol tests, and require at least 80% combined line and
branch coverage of `controldesk_mcp`. CI tests Python 3.11, 3.12, and 3.13
independently. To run just the tests with the same coverage gate:

```powershell
uv run pytest tests -m "not integration" --cov=controldesk_mcp --cov-report=term-missing:skip-covered
```

Start the MCP Inspector to browse tool schemas and test calls. Node.js 18 or
newer must be available on `PATH`.

In VS Code, press **F5** and select **"Debug ControlDesk MCP Server"**. This
starts the MCP Inspector automatically, launches the server under the debugger,
and pre-configures the Inspector with the server URL — just click **Connect**.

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
- **A tool call times out or ControlDesk exits:** call `controldesk_app_get_logs(...)` for
  candidate ControlDesk log files, then restart and reattach with `controldesk_app_start_or_attach(...)`.
- **Variable lookup is ambiguous:** allow resolver fallback to complete, review the
  top candidates returned by `resolution_details`, and retry with the selected
  candidate path.
- **Grouped instrument phrases resolve poorly:** run variable discovery/list-all,
  verify the active variable description, and retry with the same phrase.
- **Verify the server without an AI client:** run `ControlDeskMCP.exe --list-tools`
  from a terminal to confirm the server starts and registers tools independently of
  any MCP client.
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
