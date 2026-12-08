# MCP Inspector — Developer Guide

The [MCP Inspector](https://github.com/modelcontextprotocol/inspector) is an
interactive browser-based developer tool for exploring, testing, and debugging
MCP servers **without** needing a full LLM host (Claude, VS Code Copilot, etc.).

This guide explains how to use it with the ControlDesk MCP server.

---

## What It Is

MCP Inspector is an external `npx` package maintained by the MCP project.
It is **not** part of this repository — it lives on npm as
`@modelcontextprotocol/inspector`. The integration here is a single launcher
script (`scripts/inspect.ps1`) that wires the Inspector to our server.

```
External tool:  npx @modelcontextprotocol/inspector
Our launcher :  scripts/inspect.ps1
```

---

## Architecture

```mermaid
graph LR
    Dev["👨‍💻 Developer\n(browser)"]
    Inspector["MCP Inspector\nnpx @modelcontextprotocol/inspector\n:6274 + auth token"]
    Server["ControlDesk MCP Server\npython -m controldesk_mcp\n(stdio)"]
    CD["dSPACE ControlDesk\n(COM — Windows only)"]

    Dev -- "HTTP :6274 + auth token" --> Inspector
    Inspector -- "stdio (JSON-RPC)" --> Server
    Server -- "COM / win32com" --> CD
```

The Inspector spawns the MCP server as a **child process** via stdio transport.
The browser UI proxies all MCP messages through the Inspector process.

> **Note:** COM calls to ControlDesk only work on Windows with ControlDesk
> installed. The Inspector itself and most of its tabs (Tools list, schema
> inspection, etc.) work without a live ControlDesk — only tool _execution_
> requires the COM connection.

---

## Quick Start

### Prerequisites

| Requirement                        | Version       | Check              |
| ---------------------------------- | ------------- | ------------------ |
| Node.js (for `npx`)                | ≥ 18          | `node --version`   |
| Python                             | ≥ 3.11        | `python --version` |
| ControlDesk _(for tool execution)_ | any supported | —                  |

### Launch

```powershell
# From repo root
./scripts/inspect.ps1
```

The script will:

1. Verify `npx` is on PATH (fails with a helpful message if not).
2. Run `uv sync --extra dev` to ensure Python deps are up-to-date without
   removing the development tools.
3. Start `npx -y @modelcontextprotocol/inspector uv run python -m controldesk_mcp`.
4. Open the URL, including its auth token, printed by the Inspector (typically
   **http://localhost:6274**).

Press **Ctrl+C** to stop both the Inspector and the server.

---

## Inspector Tabs

```mermaid
graph TD
    UI["MCP Inspector UI\nhttp://localhost:6274 + auth token"]

    UI --> Conn["🔌 Server Connection Pane\nTransport · command · env vars"]
    UI --> Tools["🔧 Tools Tab\nList · schemas · test calls · results"]
    UI --> Resources["📄 Resources Tab\n5 resources + 2 URI templates"]
    UI --> Prompts["💬 Prompts Tab\n27 workflow prompts (18 core)"]
    UI --> Notif["🔔 Notifications Pane\nProtocol messages · list changes"]
```

---

### Tools Tab

The tools of the enabled toolsets appear here: 48 with the default `core`,
79 with `CONTROLDESK_TOOLSETS=all` (see [Toolsets](clients.md#toolsets)). In
read-only mode only read-only tools are listed. Tools are registered via
`controldesk_mcp/server/registry.py`.

For each tool you can:

- Read the **description** and **input schema** (Pydantic model → JSON Schema).
- Fill in arguments and **execute** the tool live.
- Inspect the raw **JSON response** and any error envelope.

---

### Resources Tab

Resources are **read-only data** the Inspector and LLMs can fetch by URI.
Only the active project root resource requires an attached ControlDesk instance.

Registered via `controldesk_mcp/resources/server_resources.py` and `controldesk_mcp/resources/domain_resources.py`.

| URI                                      | Name               | Description                                              |
| ---------------------------------------- | ------------------ | -------------------------------------------------------- |
| `controldesk://server/info`              | ServerInfo         | Server version, enabled toolsets, read-only mode, output schemas, COM timeouts |
| `controldesk://server/tool-catalog`      | ToolCatalog        | Listed tools, sorted, with descriptions                  |
| `controldesk://server/tool-groups`       | ToolGroupHierarchy | Domain → group → tool names for the listed tools         |
| `controldesk://server/connection-status` | ConnectionStatus   | In-memory COM bridge state — no COM call made            |
| `controldesk://project/active-root`     | ActiveProjectRoot   | Actual active root path (or `null` when no root is active) |
| `controldesk://server/domains`           | DomainList         | Tool domains + URI template hint                         |
| `controldesk://tools/{domain}`           | DomainToolCatalog  | **URI template** — tool list for one domain              |
| `controldesk://tools/{domain}/{group}`   | GroupToolCatalog   | **URI template** — tool list for one domain group        |

The catalogues list only the tools the server lists in this configuration
(enabled toolsets, read-only mode).

> **URI Template:** The Inspector shows `controldesk://tools/{domain}` and
> `controldesk://tools/{domain}/{group}` under "Resource Templates".
> Fill in a domain name (e.g., `measurement`) to get a filtered tool catalog.
> Valid domain values: `application`, `bus_logging`, `bus_monitor`, `bus_replay`,
> `calibration`, `ecu_diagnostics`, `instrument`, `layout`, `measurement`,
> `platform`, `project`, `recorder`, `tool_window`, `variable`.

**How to use in the Inspector:**

1. Open the **Resources** tab in the browser UI.
2. Click any resource URI to fetch it.
3. For `controldesk://tools/{domain}`, expand "Resource Templates", enter a domain name, and click Fetch.
4. `connection-status` reflects the bridge state live — re-fetch after calling `controldesk_app_start_or_attach`.
5. Use `controldesk://project/active-root` to read the current root without switching it.
   If the read fails, the resource contains an error envelope rather than a root path.
   The result is a snapshot, not a guarantee that later calls act on the same root.

**Adding a new resource:**

- **Server-level**: add to `controldesk_mcp/resources/server_resources.py`.
- **Domain tool catalog**: add the prefix to `_DOMAIN_PREFIXES` in `controldesk_mcp/resources/domain_resources.py`.
- **New resource type**: create `controldesk_mcp/resources/<name>_resources.py` and import in `registry.py`.
- Always add unit tests in `tests/unit/test_resources/test_<name>_resources.py`.

---

### Prompts Tab

Prompts are **parameterized message templates** that guide the LLM through
a specific ControlDesk workflow. The Inspector lets you fill in prompt arguments
and preview the generated messages before sending them to an LLM.

Prompts are organised one file per domain under `controldesk_mcp/prompts/`.
Like tools, they follow the toolsets: a prompt for the `bus`, `ecu` or
`diagnostics` toolset is listed only when that toolset is enabled. The
generated [prompts_list.json](customer-api/prompts_list.json) has every prompt
with its arguments and description.

| Toolset       | Prompts |
| ------------- | ------- |
| `core`        | `start_automation_session`, `diagnose_connection`, `manage_project_workflow`, `manage_project_roots`, `manage_experiments`, `export_experiment`, `manage_application_window`, `manage_tool_windows`, `run_measurement_workflow`, `add_measurement_bookmark`, `configure_measurement_triggers`, `manage_data_loggers`, `run_recorder_main_workflow`, `discover_variables`, `read_write_variables`, `manage_variable_descriptions`, `manage_layout_workflow`, `manage_instrument_workflow` |
| `ecu`         | `run_calibration_workflow`, `proposed_calibration_flow`, `manage_calibration_data_sets` |
| `bus`         | `configure_bus_logging`, `run_bus_monitor`, `replay_bus_data`, `manage_bus_filters` |
| `diagnostics` | `ecu_diagnostics_setup_workflow`, `ecu_diagnostics_link_configuration` |

Prompt arguments arrive as strings. A typed argument (for example
`sample_time_ms` or `fullscreen`) must be a valid value such as `10` or
`true`; anything else returns a `-32602` error that names the argument.

**How to use in the Inspector:**

1. Open the **Prompts** tab in the browser UI.
2. Select a prompt and fill in the optional parameter fields.
3. Click **Get Prompt** to preview the generated message(s).
4. Copy the text to use in your LLM session, or use the Inspector's built-in message runner.

**Cross-tab usage — prompts reference resources:**

The `diagnose_connection` prompt tells the LLM to read
`controldesk://server/connection-status`. In the Inspector you can switch to
the Resources tab to verify that resource value independently.

**Adding a new prompt:**

1. Add a `@mcp.prompt(name=..., ...)` function to `controldesk_mcp/prompts/<domain>_prompts.py` (create if new domain).
2. Import the module in `controldesk_mcp/server/registry.py` under `# ── Prompts`.
3. If it walks through tools of a non-core toolset, add it to `PROMPT_TOOLSETS` in `controldesk_mcp/config/toolsets.py`.
4. Add unit tests in `tests/unit/test_prompts/test_<domain>_prompts.py`. `test_prompt_contract.py` renders every prompt and checks its tool calls against the tool schemas.
5. Regenerate the customer API docs (`python scripts/generate_customer_api_docs.py`) and update the table above.

Keep long workflow bodies in the versioned
[prompt templates directory](../controldesk_mcp/prompts/templates/v1).
The prompt function supplies the template values and retains its MCP argument
definitions. Include any new template version in the executable build.

---

### Notifications Pane

Shows protocol notifications such as tool- and prompt-list changes. The
server writes its logs to stderr, not as MCP log notifications; the
Inspector shows stderr output in its UI or in the terminal that started it,
and every tool call adds one JSON invocation record there.

---

## Development Workflow

```mermaid
sequenceDiagram
    participant Dev as Developer
    participant Insp as Inspector UI
    participant Srv as MCP Server
    participant CD as ControlDesk

    Dev->>Insp: Open printed URL (typically localhost:6274 + auth token)
    Insp->>Srv: MCP initialize handshake
    Srv-->>Insp: capabilities (tools list)
    Insp-->>Dev: Show tools/resources/prompts

    loop Iterative testing
        Dev->>Insp: Select tool, fill args, click Run
        Insp->>Srv: tools/call JSON-RPC
        Srv->>CD: COM call (if connected)
        CD-->>Srv: result
        Srv-->>Insp: JSON response
        Insp-->>Dev: Display result / error
    end
```

**Recommended steps:**

1. **Start with the Tools tab** — verify all expected tools are listed with
   correct descriptions and schemas.
2. **Check capability negotiation** — the Server Connection pane shows what
   the server advertised.
3. **Test without ControlDesk first** — the resources (`controldesk://server/info`,
   `connection-status`, the catalogues) always work; tools that need
   ControlDesk return a structured error (`COM_DISCONNECTED`) when it is not
   connected, and invalid arguments return `INVALID_ARGUMENT` before any COM call.
4. **Watch stderr** when debugging — COM errors, structured logs and the
   invocation record of every tool call are written there.
5. **After changing a tool** — restart the Inspector (`Ctrl+C`, re-run the
   script) and reconnect; no hot-reload.

---

## Troubleshooting

| Symptom                                 | Likely Cause                                                    | Fix                                                             |
| --------------------------------------- | --------------------------------------------------------------- | --------------------------------------------------------------- |
| `npx not found`                         | Node.js not installed                                           | Install from https://nodejs.org                                 |
| Browser shows blank page                | Inspector still starting                                        | Wait 3–5 s and refresh                                          |
| Tool returns `COM_DISCONNECTED`         | ControlDesk not running or not connected                        | Start ControlDesk, call `controldesk_app_start_or_attach` first |
| Tool returns `TOOLSET_DISABLED`         | Its toolset is not enabled                                      | Start the Inspector with `-e CONTROLDESK_TOOLSETS=all`          |
| Tool not visible in Inspector           | Its toolset is not enabled, read-only mode, or the module is not imported in `registry.py` | Set `CONTROLDESK_TOOLSETS` / `CONTROLDESK_READ_ONLY`, or add the import; restart Inspector |
| Schema shows `{}` for a tool            | Pydantic model missing or wrong type                            | Check `controldesk_mcp/models/<domain>.py`                      |
| **Resources tab is empty**              | Resource modules not imported in `registry.py`                  | Ensure `import controldesk_mcp.resources.<module>` is present   |
| **Prompts tab is empty**                | Prompt modules not imported in `registry.py`                    | Ensure `import controldesk_mcp.prompts.<module>` is present     |
| `connection-status` shows `DISCONNECTED` | `controldesk_app_start_or_attach` not called yet (the server connects lazily) | Call the tool in the Tools tab first                  |

---

## VS Code Integration

The Inspector task in [`.vscode/tasks.json`](../.vscode/tasks.json) is the
`preLaunchTask` for the F5 debug configuration in
[`.vscode/launch.json`](../.vscode/launch.json).

### Available Tasks

| Task                                  | Shortcut | What It Does                                               |
| ------------------------------------- | -------- | ---------------------------------------------------------- |
| **Debug ControlDesk MCP Server**      | **F5**   | Runs the Inspector pre-launch task; the debugger attaches to the server |

### Start Inspector from VS Code

```
F5   →   "Debug ControlDesk MCP Server"
```

F5 makes VS Code listen for a debugger connection on `127.0.0.1:5678` and
runs the `preLaunchTask`:

1. Starts `npx @modelcontextprotocol/inspector --config .vscode/mcp-inspector.json` in a dedicated terminal
2. Open the Inspector browser tab → the **ControlDesk MCP (debug)** server is pre-configured → click **Connect**
3. Inspector starts the server over stdio as `python -m debugpy --connect 127.0.0.1:5678 -m controldesk_mcp.main`; the server attaches to VS Code
4. Breakpoints in tool and service code are hit

The server uses the same stdio transport as real clients. `debugpy` comes with
the `dev` extra (`uv sync --extra dev`). Start F5 before clicking **Connect**:
if VS Code is not listening, the server cannot attach and exits.

```mermaid
sequenceDiagram
    participant Dev as Developer (F5)
    participant VS as VS Code (debugpy, listening)
    participant NPX as MCP Inspector (npx)
    participant Srv as MCP Server (stdio)

    Dev->>VS: F5 — "Debug ControlDesk MCP Server"
    VS->>NPX: preLaunchTask: npx @modelcontextprotocol/inspector --config mcp-inspector.json
    Dev->>NPX: Open Inspector browser → click Connect
    NPX->>Srv: spawn python -m debugpy --connect 127.0.0.1:5678 -m controldesk_mcp.main
    Srv-->>VS: debugger attaches
    NPX-->>Srv: initialize (stdin/stdout)
    Srv-->>NPX: MCP handshake complete
```

---

## Restarting the VS Code MCP Server

> **This section applies to the server VS Code owns** (configured in `.vscode/mcp.json`),
> not the Inspector process. The Inspector always spawns its own server — you cannot
> attach the Inspector to the VS Code server.

When you change tool code, add a new tool, or update `registry.py`, you must restart
the VS Code MCP server to pick up the changes. Three methods are available — none
requires a full window reload.

### Method 1 — Command Palette (recommended)

```
Ctrl+Shift+P  →  type "MCP"  →  select "MCP: List Servers"
               →  pick "controlDesk"
               →  choose "Restart"
```

Or run the server picker directly:

```
Ctrl+Shift+P  →  type "MCP: Restart Server"
```

The underlying VS Code command ID is `workbench.mcp.restartServer` with the server ID as argument.
The `workbench.mcp.serverOptions` command also opens a quickpick showing Start / Stop / Restart actions.

### Method 2 — mcp.json Code Lenses

1. Open [.vscode/mcp.json](../.vscode/mcp.json) in the editor.
2. VS Code injects inline **Start** / **Stop** / **Restart** action links above each server entry.
3. Click **Restart** for "controlDesk".

### Method 3 — Extensions View

1. Open the Extensions view (`Ctrl+Shift+X`).
2. Scroll to the **MCP SERVERS — INSTALLED** section.
3. Right-click **controlDesk** → **Restart**.

### When to Restart

| Change                                              | Restart Needed?                   |
| --------------------------------------------------- | --------------------------------- |
| Added or renamed a `@mcp.tool`                      | ✅ Yes                            |
| Changed tool description or schema (Pydantic model) | ✅ Yes                            |
| Changed service/COM logic only (same schema)        | ✅ Yes — VS Code owns the process |
| Changed unit tests only                             | ❌ No                             |
| Changed a prompt or resource                        | ✅ Yes                            |

> **Do not use `workbench.action.reloadWindow`** — it reloads the entire VS Code window
> (all extensions, editors, terminals) which is disruptive. Use one of the three
> targeted methods above.

---

## Related Documentation

| File                                                                                                | Purpose                                                                 |
| --------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| [docs/architecture.md](architecture.md)                                                             | Five-layer server architecture, transport protocol, COM bridge          |
| [.github/copilot-instructions.md](../.github/copilot-instructions.md)                               | Working rules for AI coding agents                                      |
| [.vscode/launch.json](../.vscode/launch.json)                                                       | VS Code debug configuration — "Debug ControlDesk MCP Server"            |
| [.vscode/tasks.json](../.vscode/tasks.json)                                                         | VS Code task definitions (Inspector pre-launch task)                    |
| [.vscode/mcp-inspector.json](../.vscode/mcp-inspector.json)                                         | Inspector server config — starts the server over stdio under debugpy    |
| [controldesk_mcp/resources/server_resources.py](../controldesk_mcp/resources/server_resources.py)   | Server-level resources                                                  |
| [controldesk_mcp/resources/domain_resources.py](../controldesk_mcp/resources/domain_resources.py)   | Domain tool catalog + URI template resource                             |
| [controldesk_mcp/prompts/session_prompts.py](../controldesk_mcp/prompts/session_prompts.py)         | Session setup & diagnosis prompts                                       |
| [controldesk_mcp/prompts/measurement_prompts.py](../controldesk_mcp/prompts/measurement_prompts.py) | Measurement workflow prompts                                            |
| [controldesk_mcp/prompts/variable_prompts.py](../controldesk_mcp/prompts/variable_prompts.py)       | Variable read/write prompts                                             |
| [controldesk_mcp/prompts/calibration_prompts.py](../controldesk_mcp/prompts/calibration_prompts.py) | Calibration workflow prompts                                            |
| [controldesk_mcp/prompts/bus_prompts.py](../controldesk_mcp/prompts/bus_prompts.py)                 | Bus logging, monitor, and replay prompts                                |
| [controldesk_mcp/prompts/project_prompts.py](../controldesk_mcp/prompts/project_prompts.py)         | Project and experiment workflow prompts                                 |
| [controldesk_mcp/server/registry.py](../controldesk_mcp/server/registry.py)                         | Single registration point for tools, resources, prompts                 |
