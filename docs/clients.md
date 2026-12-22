# ControlDesk MCP Server — Client Setup Guide (End-to-End)

This guide walks through every step needed to connect the ControlDesk MCP server
to different MCP clients after it has been installed. If the server is not yet
installed, first follow the installation steps in [README.md](../README.md).

---

## Table of Contents

1. [How MCP Clients Connect to the Server](#how-mcp-clients-connect-to-the-server)
2. [Prerequisites](#prerequisites)
3. [Client A — VS Code + GitHub Copilot](#client-a--vs-code--github-copilot)
4. [Client B — Claude Desktop](#client-b--claude-desktop)
5. [Client C — Cursor](#client-c--cursor)
6. [Client D — MCP Inspector (Developer Tool)](#client-d--mcp-inspector-developer-tool)
7. [HTTP Transport (Not Supported Yet)](#http-transport-not-supported-yet)
8. [Verify the Connection (all clients)](#verify-the-connection-all-clients)
9. [First Tools to Try](#first-tools-to-try)
10. [Troubleshooting](#troubleshooting)
11. [Cleanup & Uninstall](#cleanup--uninstall)

---

## How MCP Clients Connect to the Server

The ControlDesk MCP server uses the **stdio** transport: the client starts the
server as a child process and talks to it over stdin/stdout.

```mermaid
flowchart LR
    C1[VS Code\nGitHub Copilot] -->|stdin / stdout| S1[controldesk-mcp\nchild process]
    C2[Claude Desktop] -->|stdin / stdout| S2[controldesk-mcp\nchild process]
    C3[Cursor] -->|stdin / stdout| S3[controldesk-mcp\nchild process]
```

> **Windows only:** The server's COM bridge requires Windows + dSPACE ControlDesk.
> All clients and the server must run on the same Windows machine as ControlDesk.

HTTP is not supported yet; see
[HTTP Transport (Not Supported Yet)](#http-transport-not-supported-yet).

## Client and protocol compatibility coverage

| Client or mode | Documented transport | Automated coverage |
| --- | --- | --- |
| VS Code + GitHub Copilot | stdio | Configuration is documented; no live-client integration test |
| Claude Desktop | stdio | Configuration is documented; no live-client integration test |
| Cursor | stdio | Configuration is documented; no live-client integration test |
| MCP Inspector | stdio | Documented for manual testing; not part of the automated suite |
| MCP SDK legacy mode | stdio | Wire tests cover the stable tool list and validation errors |
| MCP 2026-07-28 mode | stdio | Wire tests cover the stable tool list and validation errors |
| Streamable HTTP | not supported | Refused at startup with a message; unit-tested |

Client compatibility describes the documented configuration and protocol
contracts, not certification against every client release. The tool list is
fixed at startup by the enabled toolsets and remains stable, so clients do not
need to process runtime tool-list changes. The one exception is opt-in: see
[Enabling a toolset during a session](#enabling-a-toolset-during-a-session).

## Toolsets

The server lists only the tools for the ControlDesk parts you have licensed.
Each listed tool costs model context on every turn, and a tool for a module
you have not licensed can only fail. Set `CONTROLDESK_TOOLSETS` to a
comma-separated list:

| Toolset | ControlDesk licence | Tools | Listed by default |
| --- | --- | --- | --- |
| `core` | Main version | application, project and experiment, platform, variables, measurement, recorder, layouts, instruments, tool windows | yes (always) |
| `ecu` | ECU Interface Module | calibration, calibration pages, data sets | no |
| `bus` | Bus Navigator | bus logging, bus monitor, bus replay | no |
| `diagnostics` | ECU Diagnostics Module | ECU diagnostics | no |

`all` enables every toolset. `core` is always included. For example,
`"CONTROLDESK_TOOLSETS": "core,bus"` in the client's `env` block. An unknown
name stops the server at startup with the list of valid names.

A tool outside the enabled toolsets is not listed. If a model calls it anyway,
the call fails with `TOOLSET_DISABLED` and a hint that names the toolset and
the setting. With only `core`, `tools/list` is about 120 KB (48 tools); with
`all`, about 195 KB (80 tools).

Prompts follow the same toolsets: the bus, calibration and diagnostics
workflow prompts are listed only when their toolset is enabled, and
requesting one otherwise fails with a message naming the toolset.

The licence for each toolset is inferred from the ControlDesk product
documentation and has not yet been checked against a licensed installation.

### Enabling a toolset during a session

A client on MCP protocol 2026-07-28 that subscribes to tool-list changes
(`subscriptions/listen` with `toolsListChanged`) also gets
`controldesk_toolset_enable`. The model can call it with
`{"params": {"toolsets": ["bus"]}}` when the user needs a licensed module; the
server then lists that toolset's tools and prompts and notifies the client,
which re-reads the tool and prompt lists. A `TOOLSET_DISABLED` error names this tool in `next_tool` for
such clients. The change lasts until the server stops.

Clients on earlier protocol versions, which includes current releases of
VS Code, Claude Desktop and Cursor, never say whether they re-read the tool
list, so the tool is not listed for them and a call to it fails with
`TOOLSET_ENABLE_UNAVAILABLE`. Use `CONTROLDESK_TOOLSETS` instead.

## Read-only mode

Set `CONTROLDESK_READ_ONLY=true` to let the model look but not change
anything. The server then lists and runs only tools annotated read-only
(queries, lists, reads); every tool that can change ControlDesk state is left
out, and a call to one fails with `READ_ONLY_MODE`. With only `core`, the
read-only tool list is about 24 KB (14 tools).

Unlike the risk annotations, which a client may or may not act on, read-only
mode is enforced by the server.

Every tool returns its result as JSON text. Output schemas and
`structuredContent` are off by default, because a model reads the text and the
schemas add about 75 KB with `core` or 120 KB with `all` to the tool list. Set
`MCP_OUTPUT_SCHEMAS=true` for a client that consumes structured results: tools
then publish output schemas for
their success results and return `structuredContent` as `{"result": ...}`.
Tool errors always use `isError` with the error envelope as JSON text.

Risk annotations are hints to clients, not access controls; for an enforced
limit, use [read-only mode](#read-only-mode). Some clients may
ask for confirmation before state-changing operations. A non-idempotent hint
means repeated calls are not guaranteed safe; query the relevant state before
retrying a stop or disconnect.

### Safety and result compatibility

- ControlDesk's UI applies pending proposed-calibration values when stopping
  proposed calibration. Treat the COM `stop` action as potentially applying
  them: it is **not rollback**. `cancel` discards pending changes but does not
  undo values already applied. Apply and cancel do not themselves stop proposed
  calibration. `changes_applied: null` means the result cannot establish what
  Stop applied; check actual values before further action.
- Measurement and online-calibration stop reject already-stopped or unknown
  global states. An unconfirmed mutation is non-retryable; inspect the
  relevant measurement, calibration, platform and recorder states first.
  Measurement start reports individually observed measuring platforms, or
  `null` if those states could not be verified.
- Platform connect/disconnect report explicit no-ops for already-matching
  states. Disconnect is refused while the platform's calibration or
  measurement is active or unknown. Do not retry automatically: the same
  name may resolve to a different platform if the active experiment changes.
  After an unconfirmed result, verify the target and its connection state
  before issuing another call.
- Variable writes require verified writability; initialization-only writes
  also require a confirmed stopped real-time application. They are refused
  when the named platform has sub-platforms because the owning application
  cannot yet be established safely. Missing safety metadata is `null`, not
  `false`. Offline parameter access may affect mirrored host memory only;
  `written=true` does not independently confirm target delivery.

These are state snapshots rather than locks. Another ControlDesk client may
change the target between checks. Some lifecycle paths were checked live on
2026-B; other guard failures and configurations remain unverified.

### Narrowing the tool list further

The server lists the tools of the enabled [toolsets](#toolsets): 48 with
`core`, 80 with `all`. Large tool lists use client context and can reduce
tool-selection accuracy, so enable only the toolsets you have licensed and
need; the client's tool picker can narrow the list further.

- Names follow `controldesk_<domain>_<operation>`. For example, every
  measurement tool starts with `controldesk_measurement_`.
- The `controldesk://server/domains`, `controldesk://tools/{domain}`, and
  `controldesk://server/tool-groups` resources list domains and groups.
- Keep `controldesk_app_*` and `controldesk_project_*` enabled for most
  workflows, because other domains require an attached application and an
  open project.

Disabling a tool in the client's picker does not change what the server
permits: the server refuses only tools outside the enabled toolsets
(`TOOLSET_DISABLED`) and, in read-only mode, tools that change state
(`READ_ONLY_MODE`).

### Calling tools without arguments

Tools with an input model take their fields in a `params` object. If every
field in that model is optional, `params` may be omitted, so `{}` and
`{"params": {}}` are equivalent. Omitted fields use their published defaults,
including `dry_run=false`; send `{"params": {"dry_run": true}}` to preview
where supported.

Read-only tools also accept their fields without `params`
(`{"action": "get_state"}`) and `params` sent as a JSON string, because some
models write calls that way. Tools that change state accept only the
published `{"params": {...}}` shape, so a malformed call can never stop a
measurement or write a value; the error shows how to write the arguments.

---

## Prerequisites

Before configuring any client, confirm:

```powershell
# 1. Server launcher is available from the repo root
.\ControlDeskMCP.cmd --help

# 2. dSPACE ControlDesk is installed (check registry key exists)
Get-ItemProperty "HKLM:\SOFTWARE\dSPACE\ControlDesk" -ErrorAction SilentlyContinue

# 3. Released executable starts and reports its version
C:\path\to\ControlDeskMCP\ControlDeskMCP.exe --version
```

The released-server path is normally:
`C:\path\to\ControlDeskMCP\ControlDeskMCP.exe`. For a source checkout, use
`C:\path\to\ControlDeskMCP\ControlDeskMCP.cmd` and ensure Python 3.11+ and
`uv` are installed.

---

## Client A — VS Code + GitHub Copilot

### What you need

- VS Code ≥ 1.90
- GitHub Copilot extension installed and signed in
- The full path to `ControlDeskMCP.exe`, or to `ControlDeskMCP.cmd` in a
  repository checkout

### Step 1 — Create or open a workspace

Open VS Code in any folder. This can be an empty folder — the ControlDesk server
does not require a specific codebase to be present.

```powershell
# Example: open an empty workspace
mkdir C:\work\my-controldesk-project
code C:\work\my-controldesk-project
```

### Step 2 — Create `.vscode/mcp.json`

Inside the workspace folder, create `.vscode/mcp.json`:

```json
{
    "servers": {
        "controlDesk": {
            "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.exe",
            "args": [],
            "type": "stdio",
            "env": {
                "LOG_LEVEL": "INFO"
            }
        }
    }
}
```

> If you run from a repository checkout, use the launcher script path:
>
> ```json
> "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.cmd"
> ```

### Step 3 — Set ControlDesk version (optional but recommended)

Add `CONTROLDESK_VERSION` to `env` to avoid auto-detection on every start:

```json
{
    "servers": {
        "controlDesk": {
            "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.exe",
            "args": [],
            "type": "stdio",
            "env": {
                "LOG_LEVEL": "INFO",
                "CONTROLDESK_VERSION": "2026-A",
                "CONTROLDESK_TOOLSETS": "core"
            }
        }
    }
}
```

Replace `2026-A` with your installed version (format `YYYY-L`), and list
the [toolsets](#toolsets) you have licensed, for example `core,bus`.

To restrict this MCP server to an already running ControlDesk process, also
set `CONTROLDESK_PROCESS_ID` in its `env` block to the decimal PID shown in
Windows Task Manager. Start that ControlDesk instance first; the server pins
the process when it starts and verifies that the version's registered COM
object belongs to it. If another same-version instance is registered, the
server refuses to attach rather than selecting it. This mode never launches,
switches, or quits ControlDesk. `make_visible=false` leaves the window alone.
If the pinned process exits, update the PID and restart the MCP server before
attaching to a replacement. See `controldesk://server/connection-status` for
the configured pin and last-known bridge connection state.

### Step 4 — Start the server

**Option A (automatic):** Open the GitHub Copilot chat panel (`Ctrl+Alt+I`). VS Code
starts the MCP server automatically when a tool-enabled chat session begins.

**Option B (manual):**

1. Open the Command Palette: `Ctrl+Shift+P`
2. Type **MCP: List Servers** → press Enter
3. Find **ControlDesk MCP** → click **Start**

### Step 5 — Confirm the server is running

1. Open the Output panel: `View → Output` (or `Ctrl+Shift+U`)
2. Select **MCP (ControlDesk MCP)** from the dropdown
3. Look for `STA thread started; COM connection deferred until first tool call`.
   The server connects to ControlDesk only when the first tool needs it.

### Step 6 — Use tools in GitHub Copilot Chat

1. Open GitHub Copilot Chat: `Ctrl+Alt+I`
2. Switch to **Agent mode** (the dropdown next to the chat input)
3. Ensure the ControlDesk MCP server is enabled (tool icon in the chat toolbar)
4. Type a prompt:

```
Connect to ControlDesk and list the available platforms.
```

Copilot will call `controldesk_app_start_or_attach`, then `controldesk_platform_query` with `action='list'`.

### Restarting after a server code update

```
Ctrl+Shift+P → MCP: Restart Server → ControlDesk MCP
```

---

## Client B — Claude Desktop

### What you need

- Claude Desktop app installed (https://claude.ai/download)
- `controldesk-mcp` installed and accessible on the machine

### Step 1 — Locate the configuration file

Claude Desktop reads its MCP server configuration from:

```
%APPDATA%\Claude\claude_desktop_config.json
```

Open it in any text editor. If it does not exist, create it.

```powershell
# Open in Notepad
notepad "$env:APPDATA\Claude\claude_desktop_config.json"
```

### Step 2 — Add the server entry

```json
{
    "mcpServers": {
        "controldesk": {
            "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.exe",
            "args": [],
            "env": {
                "LOG_LEVEL": "INFO",
                "CONTROLDESK_VERSION": "2026-A"
            }
        }
    }
}
```

If you have other MCP servers already configured, add the `"controldesk"` block
inside the existing `"mcpServers"` object without replacing the others.

> **Repository checkout:** use the launcher script instead:
>
> ```json
> "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.cmd"
> ```

### Step 3 — Restart Claude Desktop

Claude Desktop reads the config only on startup. Close and reopen the application.

### Step 4 — Confirm the server appears

In the Claude Desktop app:

1. Start a new conversation
2. Click the **Tools** icon (hammer icon) in the chat input area
3. The **controldesk** server and its tools should appear in the list

### Step 5 — Test with a prompt

```
Read the `controldesk://server/info` resource to check the server status.
```

Claude will read the `controldesk://server/info` resource and display the result.

---

## Client C — Cursor

### What you need

- Cursor editor installed (https://www.cursor.com)
- `controldesk-mcp` installed and accessible

### Step 1 — Choose global or project-level config

Cursor supports two config locations:

| Scope                       | File                                         | When to Use                                |
| --------------------------- | -------------------------------------------- | ------------------------------------------ |
| **Global** (all projects)   | `%USERPROFILE%\.cursor\mcp.json`             | Server available in every Cursor workspace |
| **Project** (one workspace) | `.cursor\mcp.json` inside the project folder | Per-project override                       |

### Step 2 — Edit the config file

```powershell
# Global config
notepad "$env:USERPROFILE\.cursor\mcp.json"

# Project-level config (create .cursor\ folder first if needed)
mkdir .cursor -ErrorAction SilentlyContinue
notepad ".cursor\mcp.json"
```

Add the following content:

```json
{
    "mcpServers": {
        "controldesk": {
            "command": "C:\\path\\to\\ControlDeskMCP\\ControlDeskMCP.exe",
            "args": [],
            "env": {
                "LOG_LEVEL": "INFO",
                "CONTROLDESK_VERSION": "2026-A"
            }
        }
    }
}
```

### Step 3 — Reload Cursor

Open the Command Palette (`Ctrl+Shift+P`) and run:

```
Developer: Reload Window
```

### Step 4 — Confirm the server is active

1. Open Cursor Settings (`Ctrl+,`)
2. Navigate to **Features → MCP** (or search for "MCP")
3. The `controldesk` server should show a green status indicator

### Step 5 — Use tools in Cursor chat

Open the Cursor AI chat panel (`Ctrl+L`) and type:

```
@controldesk Connect to ControlDesk and show the current project.
```

Cursor will invoke the relevant MCP tools automatically.

---

## Client D — MCP Inspector (Developer Tool)

The MCP Inspector is a browser-based UI for **manually testing** MCP tools without
an LLM. It is the primary development and debugging tool for this server.

### What you need

- Node.js ≥ 18 installed (`node --version`)
- `npx` available (bundled with Node.js)

### Option 1 — Launch from the installed entry point (no codebase needed)

```powershell
# Inspector spawns the server as a child process via stdio
npx @modelcontextprotocol/inspector "C:\path\to\ControlDeskMCP\ControlDeskMCP.exe"

# With the repository launcher script:
npx @modelcontextprotocol/inspector "C:\path\to\ControlDeskMCP\ControlDeskMCP.cmd"

# With environment variables (every toolset):
npx @modelcontextprotocol/inspector `
    -e LOG_LEVEL=DEBUG `
    -e CONTROLDESK_VERSION=2026-A `
    -e CONTROLDESK_TOOLSETS=all `
    "C:\path\to\ControlDeskMCP\ControlDeskMCP.exe"
```

### Option 2 — Launch from the source repo (development)

```powershell
# From the repo root — uses the workspace source tree directly
./scripts/inspect.ps1
```

### Step-by-step walkthrough

1. Run the npx command above — a URL appears:
    ```
    Open Inspector: http://localhost:6274 (with auth token)
    ```
2. Open the URL, including its auth token, printed by the Inspector (typically
   `http://localhost:6274`).
3. The Inspector connects automatically (the server is already running as a child process).
4. Navigate the tabs:

| Tab           | What it shows                                                   |
| ------------- | --------------------------------------------------------------- |
| **Tools**     | The tools of the enabled toolsets, with their schemas           |
| **Resources** | All `@mcp.resource` endpoints (server info, tool catalog, etc.) |
| **Prompts**   | The workflow prompts of the enabled toolsets                    |

5. To test a tool:
    - Click a tool name (e.g., `controldesk_project_list_recent`)
    - Fill in parameters (if any)
    - Click **Run Tool**
    - The response appears in the right panel

6. Press `Ctrl+C` in the terminal to stop both the Inspector and the server.

> **Note:** The Inspector spawns the server fresh each time. You cannot attach the
> Inspector to a server that is already running in another process.

---

## HTTP Transport (Not Supported Yet)

The server does not support the Streamable HTTP transport yet. If
`MCP_TRANSPORT` is set to `streamable-http`, the server prints this message to
stderr and exits with code 2:

```
controldesk-mcp: MCP_TRANSPORT=streamable-http is not supported yet. Remove MCP_TRANSPORT (or set it to 'stdio') and let your MCP client start the server over stdio. See docs/clients.md.
```

Remove `MCP_TRANSPORT` from your client configuration, or set it to `stdio`,
and configure the client as in Clients A–D. HTTP support needs authentication
(OAuth 2.1) and per-request authorization first; it will be documented here
when it is ready.

---

## Verify the Connection (all clients)

After configuring any client, read the `controldesk://server/info` resource to
confirm the server is reachable and responding. This resource never makes a COM
call — it is safe to read even before ControlDesk is launched.

### What to call

| Resource or tool      | Input                               | Expected output                                                |
| --------------------- | ----------------------------------- | -------------------------------------------------------------- |
| `controldesk://server/info` | _(none)_                     | Server version, enabled toolsets, read-only mode, output schemas, target ControlDesk version and COM timeouts |
| `controldesk_app_start_or_attach` | `{"params": {"attach_only": true}}` | Attaches to a running instance without launching; returns `COM_ACTIVE_OBJECT_UNAVAILABLE` if none is running |
| `controldesk_platform_query`   | `{"params": {"action": "list"}}`    | JSON list of configured platforms                              |

### In VS Code Copilot Chat

```
Read the `controldesk://server/info` resource from the ControlDesk MCP server.
```

### In Claude Desktop

```
Read `controldesk://server/info` and show me the result.
```

### In MCP Inspector

- Resources tab → `controldesk://server/info` → Read Resource → check response

---

## First Tools to Try

Once connected, follow this sequence for a typical ControlDesk automation session:

```mermaid
sequenceDiagram
    participant You
    participant Client as MCP Client (Copilot / Claude / Cursor)
    participant Server as ControlDesk MCP Server
    participant CD as dSPACE ControlDesk

    You->>Client: "Connect to ControlDesk 2026-A"
    Client->>Server: controldesk_app_start_or_attach {"params": {"controldesk_version": "2026-A"}}
    Server->>CD: COM: Dispatch("ControlDeskNG.Application.2026-A")
    CD-->>Server: application handle
    Server-->>Client: {"status": "ok", "action": "attached"}

    You->>Client: "Show available platforms"
    Client->>Server: controldesk_platform_query {"params": {"action": "list"}}
    Server->>CD: COM: Platforms collection
    CD-->>Server: platform list
    Server-->>Client: [{"name": "...", "state": "..."}]

    You->>Client: "Open the last used project"
    Client->>Server: controldesk_project_list_recent {}
    Server->>CD: COM: RecentProjects
    CD-->>Server: recent project list
    Server-->>Client: [{"path": "C:\\...", "name": "..."}]
```

**Suggested first prompts by client:**

```
# Getting started
Connect to ControlDesk and show me the available platforms.

# Project management
List my recent ControlDesk projects and open the most recent one.

# Measurement
Start a measurement on raster 'MainRaster' and record signals for 10 seconds.

# Variables
Read the current value of variable '/Model/Signal/VehicleSpeed'.

# Calibration
List the calibration objects available on the main platform.
```

---

## Troubleshooting

### Server does not appear in the client's tool list

1. Check the config file path and JSON syntax — even a trailing comma breaks JSON.
2. Restart the client after editing the config.
3. Verify that the command starts and lists tools, using the same path as the
   client configuration:

    ```powershell
    & "C:\path\to\ControlDeskMCP\ControlDeskMCP.exe" --list-tools
    ```

4. With only the default `core` toolset, bus, calibration and diagnostics
   tools are not listed; see [Toolsets](#toolsets).

### `controldesk_app_start_or_attach` returns an error about ControlDesk not found

- With no explicit version, start/attach prefers a running instance (configured
  version first, otherwise the newest running version); it launches the
  configured or auto-detected version only when none is running. Pass
  `attach_only=true` to prohibit launch.
- Confirm ControlDesk is installed: check `Start Menu` or the registry key
  `HKLM:\SOFTWARE\dSPACE\ControlDesk`.
- If COM activation returns `COM_SERVER_EXEC_FAILED` (`0x80080005`), ControlDesk
  may still be starting or may run under a different Windows session or
  privilege level. Wait and retry with `attach_only=true`; otherwise confirm
  ControlDesk and the MCP server run in compatible sessions.
- Increase the launch timeout:

    ```json
    "env": { "COM_LAUNCH_TIMEOUT_MS": "60000" }
    ```

### Tools time out or return `COM_TIMEOUT` or `COM_BUSY`

- `COM_TIMEOUT`: the operation started and may still be running or may
  already have changed state. Wait for ControlDesk to respond and check the
  relevant state before retrying.
- `COM_BUSY`: the call never started, because an earlier call still occupied
  the COM thread. After a `COM_TIMEOUT`, the timed-out call keeps the COM
  thread busy, and new calls return `COM_BUSY` at once until it finishes.
  Read `controldesk://server/connection-status`: `com_thread` shows the
  blocking operation and how long it has run. Look for a ControlDesk dialog,
  then retry once `com_thread.busy` is false. Read-only tools report it as
  retryable; state-changing tools do not, because an earlier step of the same
  tool may have run. The timeout counts only a call's own execution, not the
  time it waits behind other calls.
- For later platform connect/disconnect and measurement/calibration start/stop
  calls, `COM_STATE_CHANGE_TIMEOUT_MS` defaults to 60000 ms and accepts
  5000–120000 ms. To change it, reload the MCP server:
    ```json
    "env": { "COM_STATE_CHANGE_TIMEOUT_MS": "90000" }
    ```
- Most other COM calls use `COM_TIMEOUT_MS`, which defaults to 8000 ms and
  accepts 500–120000 ms. Launch, state-change and hardware registration have
  their own timeouts.

### VS Code shows the server as "stopped" immediately

Check the VS Code Output panel (`View → Output → MCP (ControlDesk MCP)`) for the
Python traceback. Common causes:

- `ModuleNotFoundError: No module named 'controldesk_mcp'` or
  `ImportError: No module named 'win32com'` — the source launcher was selected
  without its local environment. Use `ControlDeskMCP.exe` for a release install,
  or run `uv sync` in the repository before using `ControlDeskMCP.cmd`.

### Claude Desktop: tools visible but calls fail silently

Enable debug logging in the config:

```json
"env": { "LOG_LEVEL": "DEBUG" }
```

Then check logs at: `%APPDATA%\Claude\logs\`

### Cursor: MCP server shows red status

- Reload the window: `Ctrl+Shift+P → Developer: Reload Window`
- Check Cursor's MCP settings page for error details.

### The server stops at startup with a one-line message

- `MCP_TRANSPORT=streamable-http is not supported yet`: remove `MCP_TRANSPORT`
  or set it to `stdio`; see [HTTP Transport](#http-transport-not-supported-yet).
- `invalid setting NAME: ...`: correct or remove that setting in the client's
  `env` block or in a `.env` file. The server exits with code 2.

---

## Config File Reference

| Client           | Config File Location                          | Format                  |
| ---------------- | --------------------------------------------- | ----------------------- |
| VS Code          | `.vscode\mcp.json` (per workspace)            | `{"servers": {...}}`    |
| Claude Desktop   | `%APPDATA%\Claude\claude_desktop_config.json` | `{"mcpServers": {...}}` |
| Cursor (global)  | `%USERPROFILE%\.cursor\mcp.json`              | `{"mcpServers": {...}}` |
| Cursor (project) | `.cursor\mcp.json` (in project root)          | `{"mcpServers": {...}}` |

## Environment Variables Reference

Set these in the `env` block of any client config:

| Variable                 | Default         | Description                                 |
| ------------------------ | --------------- | ------------------------------------------- |
| `CONTROLDESK_VERSION`    | _(auto-detect)_ | ControlDesk version, e.g. `2026-A`          |
| `CONTROLDESK_PROCESS_ID` | _(unset)_ | Pin one running Windows PID, attach-only; requires `CONTROLDESK_VERSION` |
| `LOG_LEVEL`              | `INFO`          | `DEBUG` / `INFO` / `WARNING` / `ERROR`      |
| `COM_TIMEOUT_MS`         | `8000`          | Default timeout for a single COM call (500–120000) |
| `COM_LAUNCH_TIMEOUT_MS`  | `30000`         | Milliseconds to wait for ControlDesk window (5000–120000) |
| `COM_STATE_CHANGE_TIMEOUT_MS` | `60000`    | Platform, measurement, and calibration start/stop timeout (5000–120000) |
| `COM_HARDWARE_TIMEOUT_MS` | `30000`        | Hardware registration timeout (5000–120000) |
| `MCP_TRANSPORT`          | `stdio`         | Only `stdio`; `streamable-http` is refused  |
| `SERVER_VERSION`         | package version | Advertised server version; must be a semantic version |
| `MCP_OUTPUT_SCHEMAS`     | `false`         | Publish output schemas and `structuredContent` |
| `CONTROLDESK_TOOLSETS`   | `core`          | Toolsets to list: `core`, `ecu`, `bus`, `diagnostics`, or `all`; see [Toolsets](#toolsets) |
| `CONTROLDESK_READ_ONLY`  | `false`         | List and run only read-only tools; see [Read-only mode](#read-only-mode) |

### Settings files

You can also put these variables in a `.env` file instead of every client's
`env` block. The server reads, in this order, with later sources winning:

1. `%APPDATA%\ControlDeskMCP\.env` — your per-user settings. Use this one:
   it is found whichever folder the client starts the server in.
2. `.env` in the folder the client starts the server in (often the workspace
   or the client's install folder).
3. Environment variables, including the client's `env` block.

```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\ControlDeskMCP" | Out-Null
Set-Content "$env:APPDATA\ControlDeskMCP\.env" "CONTROLDESK_VERSION=2026-A"
```

---

## Cleanup & Uninstall

### Remove the server

To remove a released ControlDesk MCP server, delete `ControlDeskMCP.exe` and
`ControlDeskMCP.exe.sha256`, then remove the corresponding MCP client entry.

```powershell
Remove-Item C:\path\to\ControlDeskMCP\ControlDeskMCP.exe
Remove-Item C:\path\to\ControlDeskMCP\ControlDeskMCP.exe.sha256
```

For a source checkout, remove its local environment:

```powershell
# Remove the local uv-managed environment
Remove-Item -Recurse -Force .venv

# Verify the environment is gone
Test-Path .venv
# Should return: $false
```

### Remove client configurations

If you want to clean up without uninstalling the server, edit each client
configuration and remove only the ControlDesk MCP server entry (named
`controldesk`). Keep the file and any other MCP server entries.

```powershell
# Edit the relevant configuration file and remove only its "controldesk" entry:
# VS Code:       .vscode\mcp.json
# Claude Desktop: $env:APPDATA\Claude\claude_desktop_config.json
# Cursor global:  $env:USERPROFILE\.cursor\mcp.json
# Cursor project: .cursor\mcp.json
```

### Verify complete removal

```powershell
# Check the uv-managed environment is gone
Test-Path .venv
# Should return: $false
```
