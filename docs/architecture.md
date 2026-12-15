# ControlDesk MCP Server — Architecture

> **Scope:** Everything from the MCP host connection down to the COM automation layer.
> **Language:** Python 3.11+ · **Framework:** MCP Python SDK 2.3.0 (`MCPServer`, pinned exactly) · **Target:** ControlDesk COM automation (`ControlDeskNG.Application.<version>`)

---

## Table of Contents

1. [Project Structure](#1-project-structure)
2. [Five-Layer Architecture](#2-five-layer-architecture)
3. [Layer Rules](#3-layer-rules)
4. [Transport & Protocol Layer (L1)](#4-transport--protocol-layer-l1)
5. [Tools Layer (L2)](#5-tools-layer-l2)
6. [COM Bridge Layer (L5)](#6-com-bridge-layer-l5)
7. [Tool Design Contract](#7-tool-design-contract)
8. [Key Files](#8-key-files)
9. [Dependency Stack](#9-dependency-stack)

---

## 1. Project Structure

```
root/
│
├── pyproject.toml                     PEP 621 project, extras: dev, packaging, benchmark
├── README.md
├── CHANGELOG.md
├── ControlDeskMCP.cmd                 Source-checkout launcher (uv run)
│
├── controldesk_mcp/                   Python MCP server package
│   ├── __init__.py                    __version__
│   ├── __main__.py                    `python -m controldesk_mcp`
│   ├── main.py                        Entry point: settings, --version / --list-* inspection, stdio run
│   │
│   ├── server/                        MCP server bootstrap
│   │   ├── server.py                  MCPServer subclass: toolsets, read-only mode, validation,
│   │   │                              tool-name suggestions; the only module using SDK internals
│   │   ├── app.py                     Server instance, instructions, lifespan (STA thread start/stop)
│   │   ├── registry.py                Imports every tool, resource and prompt module
│   │   ├── observability.py           Invocation records, W3C trace context, duration metric
│   │   └── replay.py                  Replays recorded tool calls (read-only and dry_run only)
│   │
│   ├── tools/<domain>/                MCP tool adapters: @mcp.tool declarations, per-action
│   │                                  field checks, delegation to services (14 domains)
│   ├── services/                      Business orchestration, preconditions, result mapping
│   ├── models/                        Pydantic input/result models per domain, ErrorEnvelope,
│   │   │                              envelope builder, toolset models
│   │   └── tooldecorator/metainfo.py  ToolDomain, ToolGroup, AnnotationInfo, MetaInfo
│   │
│   ├── config/
│   │   ├── settings.py                pydantic-settings: env vars, .env files, timeouts
│   │   └── toolsets.py                Toolsets by ControlDesk licence; prompt → toolset map
│   │
│   ├── resources/                     MCP resources (server info, tool catalogue, domains)
│   ├── prompts/                       Workflow prompts, one module per domain
│   ├── utils/                         Stderr JSON logger, pagination helpers
│   │
│   └── com_bridge/                    The sealed COM layer — all win32com lives here
│       ├── __init__.py                Public API: startup(), ensure_connected(), dispatch(), shutdown()
│       ├── sta_thread.py              The single STA thread and its task queue
│       ├── connection.py              COM connection: connect, liveness, lost connection
│       ├── detector.py                ControlDesk version detection and ProgID resolution
│       ├── errors.py                  BridgeError hierarchy
│       ├── error_handling/
│       │   ├── hresult.py             pywintypes.com_error → typed BridgeError
│       │   └── preconditions.py       Domain-state precondition checks
│       └── domains/                   Per-domain COM wrappers (synchronous, STA thread only)
│
├── tests/
│   ├── conftest.py                    Shared fixtures; runs with CONTROLDESK_TOOLSETS=all
│   ├── test_protocol_layer.py         MCP wire tests in both protocol modes
│   ├── unit/                          COM mocked at the bridge boundary; contract, budget,
│   │                                  layer and docs tests
│   └── llm_scenarios/                 Scenario prompts for manual LLM evaluation
│
├── scripts/                           quality gate, layer check, Inspector, customer-API generator
├── benchmark/                         tools/list size and token measurement
├── packaging/                         PyInstaller spec for ControlDeskMCP.exe
│
└── docs/
    ├── README.md                      Documentation index
    ├── architecture.md                (this file)
    ├── clients.md                     Client setup, toolsets, settings
    ├── error-handling.md              Error layers, codes, envelope
    ├── mcp-inspector.md               Inspector and F5 debugging
    ├── release.md                     Release verification
    ├── variable-resolution.md         Variable resolver behaviour
    └── customer-api/                  Generated tools/resources/prompts lists (CI-checked)
```

---

## 2. Five-Layer Architecture

```
┌─────────────────────────────────────────────┐
│         MCP Host (Claude / VS Code)          │
└───────────────────┬─────────────────────────┘
                    │  stdio
┌───────────────────▼─────────────────────────┐
│  Layer 1 — Transport & Protocol              │
│  server/server.py, server/app.py             │
│  models/  — Pydantic input/output contracts  │
│  Handles: handshake, toolsets, validation,   │
│  invocation logging                          │
└───────────────────┬─────────────────────────┘
                    │ tools/
┌───────────────────▼─────────────────────────┐
│  Layer 2 — Tools (adapters)                  │
│  controldesk_mcp/tools/<domain>/             │
│  Handles: @mcp.tool declaration, per-action  │
│  required fields, delegation to a service    │
└───────────────────┬─────────────────────────┘
                    │ service call
┌───────────────────▼─────────────────────────┐
│  Layer 3 — Services                          │
│  controldesk_mcp/services/                   │
│  Business orchestration, preconditions,      │
│  BridgeError → ErrorEnvelope, result models  │
└───────────────────┬─────────────────────────┘
                    │  com_bridge.dispatch()
┌───────────────────▼─────────────────────────┐
│  Layer 4 — Dispatch Gateway                  │
│  controldesk_mcp/com_bridge/__init__.py      │
│  Single async crossing point to STA thread   │
│  Timeout + enqueue; awaits the Future        │
└───────────────────┬─────────────────────────┘
                    │  STA-thread queue
┌───────────────────▼─────────────────────────┐
│  Layer 5 — COM Bridge                        │
│  com_bridge/sta_thread.py — STA + msg pump   │
│  com_bridge/domains/      — per-domain COM   │
│  com_bridge/connection.py — lifecycle        │
│  com_bridge/error_handling/ — HRESULT maps   │
└───────────────────┬─────────────────────────┘
                    │  COM (pywin32)
           ┌────────▼────────┐
           │  ControlDesk.exe │
           │  (COM automation)│
           └─────────────────┘
```

### Why Five Layers

| Layer           | Reason                                                                                        |
| --------------- | --------------------------------------------------------------------------------------------- |
| L1 — Transport  | Separates protocol concerns (Pydantic schema, stderr logging, JSON-RPC) from all domain logic |
| L2 — Tools      | Keeps `@mcp.tool` declarations readable: schema, description and annotations at a glance      |
| L3 — Services   | Owns business orchestration and maps COM results to Pydantic models without MCP coupling      |
| L4 — Dispatch   | Single async entry point to the STA thread — enforces the apartment contract in one place     |
| L5 — COM Bridge | Isolates `win32com` and STA threading; protects upper layers from COM apartment bugs          |

---

## 3. Layer Rules

**Skipping a layer is forbidden.**

```
Layer 1 (controldesk_mcp/server/, controldesk_mcp/main.py)
    Must NOT: call COM, check domain state, import com_bridge internals
    Only server/server.py may use MCP SDK internals
Layer 2 (controldesk_mcp/tools/)
    Must NOT: call COM or handle BridgeError
    Must NOT: import win32com/comtypes or com_bridge internals
    May: check that the chosen action has its required fields (MISSING_PARAM)
Layer 3 (controldesk_mcp/services/)
    Must NOT: import from controldesk_mcp.server or controldesk_mcp.tools
    Must NOT: import win32com/comtypes directly
Layer 4 (com_bridge dispatch gateway)
    dispatch(), plus startup(), ensure_connected() and shutdown()
Layer 5 (com_bridge internals)
    Must NOT: import mcp, tools, server, or services
    Must NOT: return pywintypes.com_error or COM objects to callers
```

### Layer Check

`tests/unit/test_layer_boundaries.py` runs with the offline suite on every
platform; `scripts/check_layer_boundaries.ps1` runs it alone for the quality
gate and CI. It enforces two rules:

- Server, tool, resource and prompt code does not import
  `controldesk_mcp.com_bridge.connection`, `domains`, `error_handling` or
  `sta_thread`; it goes through services and `com_bridge.dispatch`.
- Only `controldesk_mcp/server/server.py` uses MCP SDK internals (private
  managers, the low-level server, function metadata, the middleware order).
  The SDK is pinned exactly because of them, so an upgrade touches one file.
  Other modules use its methods: `listed_tools()`, `listed_prompts()`,
  `is_registered_tool()`, `add_outer_middleware()`.

The other rules above are conventions, checked in review.

---

## 4. Transport & Protocol Layer (L1)

Layer 1 owns the handshake, which tools and prompts are offered, input
validation, and invocation logging.

### MCP Initialization Handshake

```
Host → Server:  initialize(protocolVersion, capabilities, clientInfo)
Server → Host:  initialize result(protocolVersion, capabilities, serverInfo, instructions)
Host → Server:  initialized (notification)
```

Both the legacy handshake and the 2026-07-28 `server/discover` flow are
supported. All tools are registered before the server accepts requests.
`tools/list` holds the tools of the enabled toolsets (`CONTROLDESK_TOOLSETS`,
default `core`), sorted by name; in read-only mode
(`CONTROLDESK_READ_ONLY=true`) only read-only tools. The list stays the same
for the whole process, except for 2026-07-28 clients that open
`subscriptions/listen` with `toolsListChanged`: they also get
`controldesk_toolset_enable`, which adds a toolset and sends tool- and
prompt-list change notifications. The server instructions explain the
tool-name suffixes (`_query`, `_list`, `_manage`, `_io_manage`,
`_admin_manage`, `_create`, `_configure`, `_start`, `_stop`).

### Startup Validation

`controldesk_mcp/main.py` reads the settings before importing the server. An
invalid setting prints one line per problem
(`controldesk-mcp: invalid setting NAME: problem`) and exits with code 2, as
does `MCP_TRANSPORT=streamable-http`.

The lifespan in `controldesk_mcp/server/app.py` then verifies:

1. Python ≥ 3.11
2. Process bitness = 64-bit on Windows (ControlDesk's COM automation objects are 64-bit only)

Failure raises `RuntimeError` during lifespan startup — the server exits
before accepting requests. The lifespan starts only the STA thread; the COM
connection is made by the first tool that needs it, so `initialize` answers
immediately.

### Input Validation Pipeline

```
Host sends tool call
    → 1. Unknown tool → JSON-RPC invalid params (-32602), with a
         "did you mean" suggestion for a missing prefix or a small typo
         (typos match read-only tools only; removed *_discover names
         are reported as removed)
    → 2. Tool outside the enabled toolsets → TOOLSET_DISABLED;
         state-changing tool in read-only mode → READ_ONLY_MODE
    → 3. Read-only tools only: flat arguments or a JSON-string params
         are rewrapped into {"params": {...}}
    → 4. Pydantic validation in strict JSON mode
         (invalid input → non-retryable INVALID_ARGUMENT tool error)
    → Tool logic runs (Layer 2+)
```

Unknown outer and model fields are rejected. Arguments are
validated in strict JSON mode against the published schema before the SDK's
lenient validation, so wrongly typed values (for example `"false"` for a
boolean, `"5"` for an integer, or a JSON-encoded string in place of a nested
object) are rejected instead of coerced. Enum value strings, integers for
numbers, and `null` for nullable fields remain valid.

Input models follow this shape (from `models/variable.py`):

```python
class VariableReadScalarInput(ToolInput):
    variable_name: str = Field(
        description="Name or connection path of the variable (e.g., 'control_out', 'XCP(5ms)://control_out').",
        examples=["control_out", "f_Kp_1"],
    )
    value_format: ValueFormat = Field(default=ValueFormat.Converted, description="...")
```

Rules:

- Every `Field` has a `description`; give a concrete example where it helps.
- `min_length`, `max_length`, `ge`, `le`, `pattern` are set wherever applicable.
- Tool inputs inherit `ToolInput`, which forbids unknown fields.
- Time and size parameters state their unit (checked by `tests/unit/test_server/test_tool_contract.py`).

### Logging — Non-Negotiable Rule

**The stdio transport uses stdout exclusively for JSON-RPC messages. Any non-JSON byte corrupts the stream.**

- All server-side logging → **stderr only** via the JSON logger in `controldesk_mcp/utils/logger.py`.
- `print()` in production code is a lint error — ruff `T201` catches it.
- `logging.basicConfig()` must never be called (defaults to stdout).
- The server does not use MCP logging notifications (`ctx.info()` and similar); that capability is deprecated in protocol 2026-07-28.
- Every tool call writes one invocation record to stderr (see the README's Invocation Logs).

```python
# controldesk_mcp/utils/logger.py pattern
handler = logging.StreamHandler(sys.stderr)  # ← stderr, NOT stdout
```

### Argument Naming Rules

Every tool argument should be **descriptive, unambiguous snake_case**. This
is a review convention; no check enforces it.

| Avoid             | Prefer                                           |
| ----------------- | ------------------------------------------------ |
| `arg1`, `p1`, `v` | `variable_path`, `platform_name`, `target_value` |
| `name` (bare)     | `experiment_name`, `logger_name`, `window_name`  |
| `data` (bare)     | `measurement_data`, `calibration_value`          |
| `type`            | `data_type`, `bus_type`                          |
| `file`            | `log_file_full_path`, `output_file_path`         |
| `id` (bare)       | `experiment_id`, `platform_id`                   |
| `cfg`, `val`      | `recorder_config`, `current_value`               |

### Protocol Error Codes

| JSON-RPC Code | Name             | When Used                     |
| ------------- | ---------------- | ----------------------------- |
| `-32700`      | Parse error      | Malformed JSON                |
| `-32600`      | Invalid Request  | Not valid JSON-RPC 2.0        |
| `-32601`      | Method not found | Unknown JSON-RPC method       |
| `-32602`      | Invalid params   | Unknown tool, malformed tool-call parameters, unknown or disabled prompt, invalid prompt argument |
| `-32603`      | Internal error   | Unhandled exception in server |

Domain errors (COM failures, preconditions) are **never** protocol errors — they use `isError: true` in the `result` body. See [error-handling.md](error-handling.md).
Known-tool input validation failures also use `isError: true` with an
`INVALID_ARGUMENT` JSON envelope.

### Transport Configuration

| Setting         | Default     | Description                                  |
| --------------- | ----------- | -------------------------------------------- |
| `MCP_TRANSPORT` | `stdio`     | Only `stdio`; `streamable-http` is refused at startup (not supported yet) |
| `LOG_LEVEL`     | `INFO`      | Python log level for stderr output           |

All settings are listed in [clients.md](clients.md#environment-variables-reference).

---

## 5. Tools Layer (L2)

### Stable Tool Surface

All tools are registered at server startup. `tools/list` holds the tools of
the enabled toolsets (`CONTROLDESK_TOOLSETS`), sorted by name, and does not
change during a server process unless a client that follows tool-list
changes calls `controldesk_toolset_enable`. Domain catalog resources describe
the listed tools; they do not activate or evict tools. Prompts follow the
same toolsets (`PROMPT_TOOLSETS` in `config/toolsets.py`).

The legacy `MCPToolCategory` (`tool_category=`) and `lazy_loading` decorator
arguments are still accepted and still present on most tools, but no longer
affect registration. Tool definitions carry `MetaInfo(domain, group)`, which
decides the toolset and the catalogue grouping.

Tool descriptions follow one template, enforced by
`tests/unit/test_server/test_tool_contract.py`: a specific first sentence,
the sibling tool to use instead, preconditions, the actions with their
required fields, what the tool returns, and safety notes. Other tools are
named in full ("`controldesk_x` with action='y'"), never in call syntax.

### Tool Annotations

Every tool declares `AnnotationInfo`; `scripts/validate_mcp_tools.py` fails
when a tool has no `name=`, `description=` or `annotations=`:

```python
@mcp.tool(
    name="controldesk_measurement_query",
    description="...",
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.MEASUREMENT, ToolGroup.RECORDING),
)
```

Read-only mode and the read-only argument tolerance rely on `read_only`, so
it must be true only for tools that never change ControlDesk state;
`test_tool_contract.py` checks that every `_query` and `_list` tool is
read-only.

---

## 6. COM Bridge Layer (L5)

### Why a Dedicated Bridge

ControlDesk COM objects are **apartment-bound**: they must only be called from the thread that created them. The MCP server runs on an asyncio event loop on a different thread. Without a bridge:

- Any tool handler calling COM runs on the wrong thread.
- Windows raises `RPC_E_WRONGTHREAD` (`0x8001010E`) or silently corrupts state.
- Failure is non-deterministic and hard to reproduce.

The COM bridge is the **single gatekeeper**: one dedicated STA thread owns all COM objects; every tool call crosses into it via a queue.

### STA Threading — Non-Negotiable Rules

| Rule                                                      | Consequence of Violation                                               |
| --------------------------------------------------------- | ---------------------------------------------------------------------- |
| All COM objects **created on the STA thread**             | `CoInitialize` must be called before `Dispatch()` on the same thread   |
| All COM method calls **on the STA thread**                | `RPC_E_WRONGTHREAD` → silent data corruption or crash                  |
| **Never `await`** inside an STA callback                  | Creates a second event loop on the STA thread → deadlock               |
| STA thread pumps Windows messages (`PumpWaitingMessages`) | COM callbacks require the message loop                                 |
| `CoUninitialize` called **on teardown on the STA thread** | Leaked COM refs keep ControlDesk.exe alive after server exits          |
| **One STA thread** per server process                     | Multiple STAs add marshaling complexity without benefit                |

### Module Map

```
controldesk_mcp/com_bridge/
├── __init__.py             ← Public API: startup(), ensure_connected(), dispatch(), shutdown()
├── sta_thread.py           ← STA thread + task queue
├── connection.py           ← COM lifecycle: connect, liveness, lost connection
├── detector.py             ← ControlDesk version detection, ProgID resolution
├── errors.py               ← BridgeError hierarchy
├── error_handling/
│   ├── hresult.py          ← pywintypes.com_error → typed BridgeError
│   └── preconditions.py    ← Domain-state precondition checks
└── domains/                ← Per-domain COM wrappers (14 files)
    ├── application_com.py, bus_logging_com.py, bus_monitor_com.py,
    ├── bus_replay_com.py, calibration_com.py, ecu_diagnostics_com.py,
    ├── instrument_com.py, layout_com.py, measurement_com.py,
    ├── platform_com.py, project_com.py, recorder_com.py,
    ├── tool_window_com.py, variable_com.py
```

Services import the domain wrappers and pass them to `dispatch()`; they never
call a wrapper directly. Server, tool, resource and prompt code imports only
the package's public API and `com_bridge.errors` (checked by the layer test).

### STA Thread Data Flow

```
async tool call → service → dispatch(fn, *args, timeout_ms)
      │
      ▼ asyncio
┌──────────────────────────────────────────┐
│  future = sta_thread.submit(fn, *args)   │
│  await asyncio.wait_for(                 │
│      asyncio.wrap_future(future),        │
│      timeout=timeout_ms / 1000)          │
└──────────────┬───────────────────────────┘
               │  thread boundary (queue.Queue)
               ▼ STA thread ("sta-com")
┌──────────────────────────────────────────┐
│  CoInitialize()                          │
│  while running:                          │
│    pythoncom.PumpWaitingMessages()       │
│    task = queue.get(timeout=...)         │
│    skip if task.future was cancelled     │
│    task.future.set_result(task.fn(...))  │
│  CoUninitialize()                        │
└──────────────────────────────────────────┘
               │
               ▼ asyncio (resumes)
   result returned to the service
```

A timeout counts a task's own execution, not its time in the queue. A task that
has not started within its timeout is cancelled and returns `COM_BUSY`. A task
that has started keeps the STA thread until ControlDesk returns; the bridge
marks it abandoned, and new calls fail at once with `COM_BUSY` until it
finishes (`com_thread` in `controldesk://server/connection-status` shows it).
The STA thread is a daemon thread and shutdown waits at most a few seconds for
it, so a hung call cannot keep the server process alive.

### Startup / Shutdown (lifespan)

```python
# controldesk_mcp/server/app.py
@asynccontextmanager
async def _lifespan(server):
    _validate_runtime()                                     # Python ≥ 3.11, 64-bit
    await com_bridge.startup(default_timeout_ms=cfg.com_timeout_ms)  # STA thread only
    try:
        yield {}
    finally:
        clear_resolution_cache()
        await com_bridge.shutdown()                         # stops the STA thread
```

### ProgID Resolution

Users set the human-readable `CONTROLDESK_VERSION` (for example `2026-A`), or
leave it empty for the newest installed release. `detector.resolve_prog_id()`
resolves it to the version-pinned ProgID (`ControlDeskNG.Application.<version>`)
from the Windows registry; the ProgID is never configured directly.

`DISP_E_MEMBERNOTFOUND` does not identify the running ControlDesk release. It can also come from a wrong call kind, wrong arguments, or late-bound property/method ambiguity, so the bridge reports it as `COM_MEMBER_NOT_FOUND`, not as a version mismatch.

### Connection State Machine

```
[*] → DISCONNECTED
DISCONNECTED → CONNECTED: connect() (controldesk_app_start_or_attach)
CONNECTED → DISCONNECTED: a call fails with RPC_E_DISCONNECTED, RPC_S_SERVER_UNAVAILABLE,
                          RPC_S_CALL_FAILED, RPC_E_SERVER_DIED or RPC_E_SERVER_DIED_DNE,
                          or the liveness check in ensure_connected() fails
                          (ControlDesk was closed)
```

The bridge does not retry the failed call: COM calls are not safe to repeat in
general. The error tells the client to call `controldesk_app_start_or_attach`,
which connects again. On a lost connection the bridge releases the dead
application object (`mark_lost`) before connecting again, so no stale COM
reference is reused. An attach-only request on an existing connection is
checked against the connected version (`APP_ATTACH_ONLY_VERSION_CONFLICT`).

### Modal Dialogs (UI-Blocking Prevention)

A ControlDesk dialog blocks the COM call until a person confirms it (see
[error-handling.md](error-handling.md#32-timeout-and-ui-blocking)). The ECU
diagnostics setup turns off `GeneralSettings.DisplayStatusInformation` for
its own operation and restores the previous value afterwards. The server does
not change dialog settings globally; such a change needs explicit approval.

### HRESULT Classification

`com_bridge/error_handling/hresult.py` converts `pywintypes.com_error` to a
typed `BridgeError`: a "must be in online mode" description first, then the
exact HRESULT table, then the RPC and DISPATCH facility fallbacks, then
`BRIDGE_UNKNOWN`. See
[error-handling.md](error-handling.md#33-hresult-classification) for the
order and the [code tables](error-handling.md#error-code-reference).

> **Key rule:** `DISP_E_EXCEPTION` (`0x80020009`) is ControlDesk's generic HRESULT for virtually all internal errors. The actual error text is in `IErrorInfo.Description` (`e.args[2][2]`) — not the HRESULT code.

### Domain Wrapper Rules

Each file in `domains/` wraps COM calls for one functional area:

1. **Synchronous only** — no `async def`, no `await`; they run on the STA thread.
2. **Return plain Python types** — `str`, `int`, `float`, `bool`, `list`, `dict`. Never return COM objects.
3. **Map COM errors** with `map_com_error()` (or let them propagate to the service), so callers receive a `BridgeError`, never a `pywintypes.com_error`.
4. **Checks and the action they guard run in one wrapper call** where possible, so another ControlDesk client cannot change the state in between (for example the variable-write safety checks).
5. **Optional properties** are read defensively: an unreadable value becomes `None` with a warning rather than a failure.

### COM Testing Strategy

**Unit tests (COM mocked):** Mock the bridge at `dispatch()` or the domain wrappers. Test Pydantic validation, JSON response shape, precondition logic, error mapping.

**COM bridge unit tests:** Test the `sta_thread.py` queue, timeout logic and HRESULT classification with `pywintypes.com_error`-shaped exceptions; these run on every OS.

**Contract tests:** MCP wire tests in both protocol modes (`tests/test_protocol_layer.py`), tool descriptions and prompts (`test_tool_contract.py`, `test_prompt_contract.py`), the `tools/list` budget, layer boundaries and the error-code docs.

**Integration tests (live ControlDesk):** Marked `@pytest.mark.integration`. Run with `pytest -m integration`. Skipped in CI with `pytest -m "not integration"`. The manual live playbook is `.github/prompts/controldesk-live-validation.prompt.md`.

---

## 7. Tool Design Contract

Every tool follows this shape (from `tools/measurement/management.py`):

```python
@mcp.tool(
    name="controldesk_measurement_start",
    description="Starts the online measurement on all devices of the active experiment, ...",
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.MEASUREMENT, ToolGroup.RECORDING),
)
async def measurement_start(
    params: MeasurementStartInput,
) -> MeasurementStartResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await measurement_service.dry_run_start_measurement(params)
    return await measurement_service.start_measurement(params)
```

- Input: one `params` model derived from `ToolInput`, with `Field(description=...)` on every field.
- Output: a result model or an `ErrorEnvelope`. The server serialises a
  result as JSON text; an envelope becomes an `isError: true` result. With
  `MCP_OUTPUT_SCHEMAS=true`, the success models are also published as output
  schemas and returned as `structuredContent` (`{"result": ...}`).
- No COM imports — the tool never touches `win32com` or `comtypes`.
- The body checks fields its action requires (returning `MISSING_PARAM`) and
  delegates to one service function.

### JSON-RPC Response Shapes

**Successful tool response (default, output schemas off):**

```json
{
    "jsonrpc": "2.0",
    "id": 42,
    "result": {
        "content": [
            { "type": "text", "text": "{\"started\":true,\"platforms_measuring\":[\"Platform\"],\"warnings\":[], ...}" }
        ],
        "isError": false
    }
}
```

**Domain error (isError: true — not a protocol error):**

```json
{
    "jsonrpc": "2.0",
    "id": 42,
    "result": {
        "content": [
            {
                "type": "text",
                "text": "{\"error_code\":\"BRIDGE_PLATFORM_DISCONNECTED\",\"category\":\"PRECONDITION\",\"message\":\"Platform is not connected. Connect the platform before performing this operation.\",\"detail\":\"\",\"hresult\":null,\"com_interface\":null,\"com_method\":null,\"retryable\":false,\"recovery_hint\":\"Call controldesk_platform_connect.\",\"next_tool\":\"controldesk_platform_connect\",\"correlation_id\":\"\"}"
            }
        ],
        "isError": true
    }
}
```

---

## 8. Key Files

| File                                                           | Purpose                                                                                                     |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `controldesk_mcp/main.py`                                      | Reads settings (one-line errors, exit 2), refuses HTTP, `--version` / `--list-tools` / `--list-resources` / `--list-prompts`, then `mcp.run(transport="stdio")` |
| `controldesk_mcp/server/server.py`                             | `MCPServer` subclass: toolsets, read-only mode, enable tool, strict validation, argument tolerance, unknown-tool suggestions, prompt filtering; the only module using SDK internals |
| `controldesk_mcp/server/app.py`                                | Server instance, instructions, lifespan that starts/stops the STA thread                                    |
| `controldesk_mcp/server/registry.py`                           | Single import point for all tools, resources, prompts                                                       |
| `controldesk_mcp/config/settings.py`                           | `pydantic-settings`: every setting, `%APPDATA%\ControlDeskMCP\.env` then a working-directory `.env`        |
| `controldesk_mcp/config/toolsets.py`                           | Toolset → domains and licence; prompt → toolset                                                             |
| `controldesk_mcp/tools/<domain>/`                              | Tool adapters: `@mcp.tool` declaration, per-action field checks, one service call                           |
| `controldesk_mcp/services/`                                    | Orchestration, preconditions, result mapping, `BridgeError` → `ErrorEnvelope`                               |
| `controldesk_mcp/com_bridge/__init__.py`                       | `dispatch()`, `ensure_connected()`, `startup()`, `shutdown()` — the bridge's public API                     |
| `controldesk_mcp/com_bridge/sta_thread.py`                     | The STA thread: `queue.Queue` of tasks, run synchronously, results via `concurrent.futures.Future`         |
| `controldesk_mcp/com_bridge/connection.py`                     | `ComConnection` — holds the application object; liveness check; marked lost on `RPC_E_DISCONNECTED` and similar |
| `controldesk_mcp/com_bridge/errors.py`                         | `BridgeError` hierarchy with `error_code`, `retryable` and `recovery_hint`                                  |
| `controldesk_mcp/com_bridge/error_handling/hresult.py`         | `pywintypes.com_error` → typed `BridgeError`                                                                |
| `controldesk_mcp/com_bridge/detector.py`                       | ControlDesk version detection and ProgID resolution on the local machine                                    |
| `controldesk_mcp/models/errors.py`, `envelope_builder.py`      | `ErrorEnvelope` and the `BridgeError` → envelope conversion                                                 |
| `controldesk_mcp/server/observability.py`                      | Invocation records (keyed input hash, outcome, duration), W3C trace continuation, and the `mcp.server.operation.duration` metric (no-op unless the host installs an OpenTelemetry SDK meter provider) |
| `controldesk_mcp/server/replay.py`                             | `replay_calls`: replays recorded tool calls in-process; only `readOnlyHint` tools or `dry_run=true` calls execute, all others are reported as skipped |
| `scripts/generate_customer_api_docs.py`                        | Builds `docs/customer-api/*.json` in-process; `--check` runs in CI                                          |
| `.github/copilot-instructions.md`                              | Working rules for AI coding agents: phased commits, tool contracts, live testing                            |

---

## 9. Dependency Stack

From `pyproject.toml`:

```toml
[project]
requires-python = ">=3.11"
dependencies = [
    "mcp==2.3.0",                  # MCP Python SDK; pinned exactly (server.py uses internals)
    "opentelemetry-api>=1.28.0",   # Trace context and the duration metric (no-op by default)
    "pydantic>=2.12.0",            # Input/output models
    "pydantic-settings>=2.0",      # Settings from env vars and .env files
]

[project.optional-dependencies]
dev = ["pytest", "pytest-asyncio", "pytest-mock", "pytest-cov", "ruff", "debugpy", "click", "tabulate", ...]
packaging = ["pyinstaller>=6.0", "pywin32>=306; sys_platform == 'win32'"]
benchmark = ["click>=8.1", "tabulate>=0.9"]
```

`pywin32` is needed at runtime on Windows; it is installed with `mcp` there
and declared directly only in the `packaging` extra. The released executable
bundles it.

---

_See also: [error-handling.md](error-handling.md) · [clients.md](clients.md) · [mcp-inspector.md](mcp-inspector.md) · [variable-resolution.md](variable-resolution.md)_
