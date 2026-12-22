# ControlDesk MCP — Error Handling Architecture

**Scope:** Python MCP server wrapping ControlDesk COM automation (`ControlDeskNG.Application.<version>`)  
**Context:** Every failure in ControlDesk propagates back as a COM error. The architecture below converts that into structured, actionable errors for LLM agents.

---

## Architecture Overview

### Layer Stack

```mermaid
flowchart TD
    A["MCP Tool Call<br/>(LLM Agent)"]
    L0["Layer 0 - Server checks<br/>unknown tool, toolset, read-only mode<br/>→ -32602 / TOOLSET_DISABLED / READ_ONLY_MODE"]
    L1["Layer 1 - Input Validation<br/>Pydantic schemas<br/>→ INVALID_ARGUMENT"]
    L2["Layer 2 - Precondition Guard<br/>Domain-state checks<br/>→ PRECONDITION codes"]
    L3["Layer 3 - COM Dispatch 🔴<br/>STA thread + timeout<br/>HRESULT classifier<br/>→ BridgeError subclass"]
    L4["Layer 4 - Error Envelope Builder<br/>BridgeError → ErrorEnvelope<br/>→ isError result"]
    B["MCP Response<br/>(isError: true +<br/>JSON envelope text)"]

    A --> L0
    L0 --> L1
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L4 --> B

    style L3 fill:#ff6b6b
    style A fill:#e8f4f8
    style B fill:#e8f4f8
```

### Component Interaction Flow

```mermaid
flowchart TD
    TH["Tool call"]

    S{"[0] Server checks<br/>registered? toolset enabled?<br/>read-only mode?"}
    S_FAIL["❌ -32602 (unknown tool)<br/>or TOOLSET_DISABLED / READ_ONLY_MODE"]

    V{"[1] Validate input<br/>published schema, strict JSON"}
    V_FAIL["❌ INVALID_ARGUMENT"]

    PG{"[2] Check preconditions<br/>service reads ControlDesk state"}
    PG_FAIL["❌ PRECONDITION envelope"]

    STA["[3] COM dispatch<br/>com_bridge.dispatch<br/>STA thread with timeout"]

    ERR{"Error type?"}
    TIMEOUT["⏱️ TimeoutError<br/>→ BridgeTimeoutError"]
    COM_ERR["COM error<br/>→ map_com_error()<br/>→ BridgeError subclass"]
    SUCCESS["✅ Success<br/>return result"]

    ENV["[4] Envelope Builder<br/>BridgeError → ErrorEnvelope"]

    TH --> S
    S -->|refused| S_FAIL
    S -->|ok| V
    V -->|fail| V_FAIL
    V -->|ok| PG
    PG -->|fail| PG_FAIL
    PG -->|ok| STA
    STA --> ERR
    ERR -->|timeout| TIMEOUT
    ERR -->|com_error| COM_ERR
    ERR -->|success| SUCCESS
    TIMEOUT --> ENV
    COM_ERR --> ENV

    S_FAIL --> END["MCP Error Response"]
    V_FAIL --> END
    PG_FAIL --> END
    ENV --> END
```

---

## Layer Definitions

### Layer 0 — Server Checks

**What:** Before a tool runs, the server (`controldesk_mcp/server/server.py`)
checks that the tool is registered and offered in this configuration.

| Situation | Result |
|-----------|--------|
| Unknown tool name | JSON-RPC `-32602`. When the name lacks the `controldesk_` prefix, or is a slight misspelling of a read-only tool, the message suggests the registered name (`Did you mean 'controldesk_measurement_query'?`). A misspelling is never matched to a tool that changes state. A removed `controldesk_<domain>_discover` name gets a message that the discover tools were removed. Otherwise it says to refresh the tool list. The requested name is never repeated. |
| Tool outside the enabled toolsets (`CONTROLDESK_TOOLSETS`) | `TOOLSET_DISABLED`: names the toolset, its ControlDesk licence and the setting. For clients that can use `controldesk_toolset_enable`, the hint and `next_tool` name that tool. |
| State-changing tool while `CONTROLDESK_READ_ONLY=true` | `READ_ONLY_MODE`: the change was not made. |
| `controldesk_toolset_enable` called by a client that does not follow tool-list changes | `TOOLSET_ENABLE_UNAVAILABLE`: use `CONTROLDESK_TOOLSETS` instead. |

These envelopes have category `PRECONDITION` and are not retryable.
`prompts/get` follows the same rules for prompts: an unknown prompt, a prompt
of a disabled toolset, or an invalid prompt argument is a JSON-RPC `-32602`
error that names the problem.

---

### Layer 1 — Input Validation

**What:** Every tool input is a Pydantic model published as the tool's input
schema. Tool fields go inside `params`; unknown fields are rejected at both
levels. Arguments are validated in strict JSON mode before any service code
runs; wrongly typed values are rejected rather than coerced.

Read-only tools also accept their fields without `params`
(`{"action": "get_state"}`) and `params` sent as a JSON string, because some
models write calls that way. The server rewraps those before validation.
Tools that change state accept only the published shape, so a malformed call
can never stop a measurement or write a value.

A failure returns a non-retryable `INVALID_ARGUMENT` envelope with category
`INPUT_VALIDATION`. Its detail names the affected fields and safe expected
constraints; rejected values and mapping keys are omitted, unknown parameter
names are reported, and when the fields were not inside `params` the hint
shows how to write them.

Some requirements depend on the `action` and are checked by the tool adapter
instead of the schema. A missing field there returns `MISSING_PARAM`, and an
action the tool does not support returns `INVALID_ACTION`; both name the field
or action.

**Why:**
- Eliminates `DISP_E_TYPEMISMATCH` / `DISP_E_BADPARAMCOUNT` COM errors before they happen.
- Pydantic produces structured error messages the LLM can read and self-correct from.
- JSON Schema is generated from the same models, so the published contract and the check cannot drift.

---

### Layer 2 — Precondition Guard

**What:** Domain-specific checks before selected mutations. Some checks read
current COM state on the STA thread immediately before the action; they are
snapshots, not locks, and coverage is not yet complete.

**Why:**
- Precondition failures are **not COM errors** — wrapping them in HRESULT classification loses context.
- Avoids a round-trip COM call that would fail anyway.
- Error codes here are deterministic and not retryable until the user fixes domain state.
- Unknown safety metadata fails closed where the relevant guard is implemented.
  A mutation that returns no confirmed outcome is non-retryable and requires
  inspecting the target state before another attempt.

**Common checks** (services add domain-specific codes such as
`BRIDGE_LOGGER_NOT_FOUND` or `VARIABLE_NOT_WRITABLE`):

| Check | Error Code |
|-------|-----------|
| No project open | `BRIDGE_NO_PROJECT` |
| No active experiment | `BRIDGE_NO_EXPERIMENT` |
| Platform not connected | `BRIDGE_PLATFORM_DISCONNECTED` |
| Measurement running where it must not be | `BRIDGE_MEASUREMENT_ACTIVE` |
| Measurement already running (start) | `MEASUREMENT_ALREADY_RUNNING` |
| Calibration not started | `BRIDGE_CALIBRATION_NOT_STARTED` |
| 32-bit Python process | `BRIDGE_WRONG_BITNESS` |
| Attach-only request for a different version than the connected one | `APP_ATTACH_ONLY_VERSION_CONFLICT` |
| A bus `clear_all` preview cannot bind to the resolved physical access because it exposes neither `UniqueName` nor `Name` | `BRIDGE_PRECONDITION` |
| Target, options or affected items for a bus `clear_all` or hardware `clear_registered` / `refresh_interface_connections` differ from the `dry_run` preview whose `preview_token` was passed | `PREVIEW_STALE` |

Codes ending in `_STATE_UNKNOWN` mean a required state could not be read, so
the action was refused. Codes ending in `_OUTCOME_UNKNOWN` mean the action may
have taken effect; inspect the state before trying again.

---

### Layer 3 — COM Dispatch

**What:** `com_bridge.dispatch()` runs every COM call on the single STA thread
with a timeout, and `error_handling/hresult.py` classifies COM errors. It does
not retry: COM calls are not safe to repeat in general.

**Why:**
- ControlDesk COM objects are **STA-bound** — they must be called from the thread that created them. `asyncio` runs on a different thread; without an STA executor every COM call raises `RPC_E_WRONGTHREAD` (`0x8001010E`).
- ControlDesk can open a modal dialog during any COM call and block the thread indefinitely. Without a timeout, the MCP tool call hangs forever with no error.
- HRESULT values alone are ambiguous — `FACILITY_ITF` codes are per-interface. The classifier adds the `IErrorInfo` description.

#### 3.1 STA Threading

ControlDesk's COM automation (`IDispatch`) runs on an **STA (Single-Threaded Apartment)** — meaning the COM object must be called from the exact OS thread that created it. The `asyncio` event loop runs on a different thread.

**Solution:** `com_bridge/sta_thread.py` runs one dedicated thread
(`sta-com`). It calls `CoInitialize` when it starts and `CoUninitialize` when
it stops, takes tasks from a queue one at a time, runs each synchronously, and
pumps Windows messages (`PumpWaitingMessages`) between tasks. `dispatch()`
submits a task and awaits its `Future` with a timeout:

```python
future = get_sta_thread().submit(fn, *args)
return await asyncio.wait_for(asyncio.wrap_future(future), timeout=timeout_ms / 1000)
```

**If skipped:** `RPC_E_WRONGTHREAD` (`0x8001010E`) — appears as a misleading "wrong thread" error with no obvious cause.

#### 3.2 Timeout and UI Blocking

**Root cause (documented in ControlDeskMCD3Automation.pdf §8.5):**
> *"ControlDesk's error messages are not transported to the automation system. The automation sequence is paused until the error message is confirmed by the user."*

Any modal dialog (error box, warning, confirmation) in ControlDesk **blocks the COM call on the STA thread**. From Python the call simply hangs — `com_error` is never raised.

The bridge's `dispatch()` uses `asyncio.wait_for` with `COM_TIMEOUT_MS`,
default 8000 ms. Platform connect/disconnect and measurement/calibration
start/stop instead use `COM_STATE_CHANGE_TIMEOUT_MS`, default 60000 ms; launch
and hardware registration have separate settings.

A timeout covers a call's own execution, not the time it waits behind other
calls. A call that has not started within its timeout is cancelled and never
runs: it raises `BridgeBusyError` (`COM_BUSY`), which is retryable because
nothing was executed. A call that started and did not finish raises
`BridgeTimeoutError` (`COM_TIMEOUT`). The bridge cannot stop a COM call that
has started: it keeps the STA thread busy. The bridge marks it abandoned, and
until it finishes, every new call fails at once with `COM_BUSY` naming the
blocking operation instead of queueing behind it. The
`controldesk://server/connection-status` resource reports that call under
`com_thread` (`operation`, `running_ms`, `abandoned`) without making a COM
call; retry once `com_thread.busy` is false. The `COM_TIMEOUT` itself is
non-retryable: wait for ControlDesk and inspect the relevant state
before considering another call. Do not globally change dialog settings as a
timeout workaround; any such state change needs explicit approval.

**Signals that UI blocking is happening:**
- `RPC_E_CALL_REJECTED` (`0x80010001`) — STA message pump is busy (dialog open).
- `COM_TIMEOUT` on an otherwise healthy connection.

#### 3.3 HRESULT Classification

**Key rule:** `DISP_E_EXCEPTION` (`0x80020009`) is the HRESULT ControlDesk uses for virtually all internal errors. The actual error text is in `IErrorInfo.Description` — `e.args[2][2]` — not the HRESULT code.

`map_com_error()` in `com_bridge/error_handling/hresult.py` classifies in this
order:

1. A description containing "must be in online mode" → `DEVICE_NOT_ONLINE`
   (`BridgePreconditionError`), whatever the HRESULT.
2. An HRESULT in the table `_HRESULT_MAP` → that row's code, class, retryable
   flag and recovery hint (see [Error Code Reference](#error-code-reference)).
3. Any other `FACILITY_RPC` HRESULT → `COM_DISCONNECTED`
   (`BridgeConnectionError`); any other `FACILITY_DISPATCH` HRESULT →
   `COM_DISPATCH_ERROR` (`BridgeOperationError`).
4. Anything else, including non-COM exceptions → `BRIDGE_UNKNOWN`. Non-COM
   exception text is replaced by its type name, because it can echo caller
   values or local paths.

When a call fails because ControlDesk is gone (`RPC_E_DISCONNECTED`,
`RPC_S_SERVER_UNAVAILABLE`, `RPC_S_CALL_FAILED`, `RPC_E_SERVER_DIED`,
`RPC_E_SERVER_DIED_DNE`), the bridge also marks the connection lost, so the next
`controldesk_app_start_or_attach` connects again.

#### 3.4 Retryable errors

The server never retries a call itself; `retryable` tells the client.
`retryable` means: repeating the same call unchanged, after a short wait, may
succeed. Errors that need something to change first are not retryable: a lost
connection (call `controldesk_app_start_or_attach`), a modal dialog (a person
must close it), or invalid input.

**Retryable errors:** `COM_SERVER_FAULT`, `BRIDGE_OUT_OF_MEMORY`, `COM_BUSY`.

**Everything else is non-retryable**, including every `BridgeConnectionError`
except `COM_SERVER_FAULT`, `BridgeUiBlockedError`, `BridgeTimeoutError`,
`BridgeOperationError` except `BRIDGE_OUT_OF_MEMORY`, `BridgePreconditionError`
and `BridgeNotInstalledError`.

---

### Layer 4 — Error Envelope Builder

**What:** `models/envelope_builder.py` converts a `BridgeError` into a Pydantic `ErrorEnvelope`. The MCP server registration adapter translates a returned envelope into the SDK's `ToolError`, which produces `isError: true` and JSON-serialized envelope text in the tool result.

**Why:**
- The JSON envelope in tool-result text lets clients parse `category`, `retryable`, `recovery_hint` and `next_tool`.
- Domain envelopes are directly parseable JSON in tool-result text, without a
  prefix. This path does not populate `structuredContent`, and output schemas
  describe only success results.
- `recovery_hint` makes every error actionable; it names tools by their full name.
- Single Pydantic model is serialisable, testable, and version-stable.

```python
class ErrorEnvelope(BaseModel):
    error_code:     str                  # e.g. "COM_DISCONNECTED"
    category:       Literal["CONNECTION", "UI_BLOCKING", "PRECONDITION", "OPERATION",
                            "VERSION_MISMATCH", "TIMEOUT", "INPUT_VALIDATION", "SYSTEM", "UNKNOWN"]
    message:        str                  # one-sentence human description
    detail:         str                  # HRESULT hex, or field details for INVALID_ARGUMENT
    hresult:        int | None           # raw HRESULT (unsigned), None if not COM
    com_interface:  str | None           # COM interface name
    com_method:     str | None           # COM method name
    retryable:      bool                 # True = the same call, unchanged, may succeed
    recovery_hint:  str                  # actionable instruction
    next_tool:      str | None           # first tool named in recovery_hint
    correlation_id: str                  # reserved; currently always empty
```

The category comes from the exception class (`BridgeConnectionError` →
`CONNECTION`, `BridgeUiBlockedError` → `UI_BLOCKING`, `BridgePreconditionError`
→ `PRECONDITION`, `BridgeTimeoutError` → `TIMEOUT`, `BridgeVersionError` →
`VERSION_MISMATCH`, `BridgeOperationError` → `OPERATION`), except that
`BRIDGE_ACCESS_DENIED`, `BRIDGE_OUT_OF_MEMORY`, `BRIDGE_NOT_LICENSED` and
`COM_TYPE_LIBRARY_UNAVAILABLE` are `SYSTEM`, `BRIDGE_BAD_INPUT` is
`INPUT_VALIDATION`, and `BRIDGE_UNKNOWN` is `UNKNOWN`.

`correlation_id` is reserved for linking an error to a ControlDesk log entry;
nothing fills it yet. To correlate an error with server logs, use the trace
and span IDs of the invocation record on stderr (see the README's
[Invocation Logs](../README.md#invocation-logs)).

The MCP registration adapter raises `ToolError` with the JSON-serialized
envelope. The SDK sets `isError: true`; callers of the underlying domain
functions still receive the `ErrorEnvelope` object directly.

Unexpected execution or output-conversion failures return non-retryable
`TOOL_OUTCOME_UNKNOWN` (category `SYSTEM`); inspect ControlDesk state before
considering a retry. Unexpected failures caught inside the platform and
variable services return non-retryable `BRIDGE_UNKNOWN` through
`unexpected_error_envelope`, which reports only the exception type, never its
message. Mapped COM errors keep the ControlDesk `IErrorInfo` description but
omit non-COM exception text; the calibration and measurement post-call
state-read messages interpolate only such sanitized `BridgeError` text.

Tools whose annotations are neither read-only nor idempotent can change state
before a failure. For them the server turns any `retryable=true` domain
envelope (`COM_SERVER_FAULT` or `BRIDGE_OUT_OF_MEMORY`) into
`retryable=false`. It keeps the `error_code` and prefixes `recovery_hint`
with an instruction to inspect state before retrying. Read-only and idempotent
tools keep the mapped flag. Consolidated tools that mix read and write actions
are annotated as state-changing, so their read actions are also reported
conservatively until mixed actions are split.

---

## BridgeError Exception Hierarchy

Defined in `controldesk_mcp/com_bridge/errors.py`. Every class takes an
`error_code`, `retryable` flag and `recovery_hint`; the defaults are:

```python
BridgeError                      # BRIDGE_ERROR,           retryable=False
+-- BridgeConnectionError        # COM_DISCONNECTED,       retryable=False -- reconnect first
+-- BridgeUiBlockedError         # COM_UI_BLOCKING,        retryable=False -- close the dialog first
+-- BridgeTimeoutError           # COM_TIMEOUT,            retryable=False
+-- BridgeBusyError              # COM_BUSY,               retryable=True  -- call never started
+-- BridgePreconditionError      # BRIDGE_PRECONDITION,    retryable=False -- domain state not ready
+-- BridgeOperationError         # BRIDGE_OPERATION_ERROR, retryable=False -- DISP_E_EXCEPTION / E_FAIL
+-- BridgeVersionError           # COM_VERSION_MISMATCH,   retryable=False -- defined, not raised yet
+-- BridgeNotInstalledError      # BRIDGE_NOT_INSTALLED,   retryable=False -- ControlDesk not found
```

`BridgeNotInstalledError` has no category of its own, so its envelopes have
category `UNKNOWN`.

The HRESULT table sets `retryable=True` only for `COM_SERVER_FAULT` and
`BRIDGE_OUT_OF_MEMORY`; the bridge also raises retryable `COM_BUSY`.
State-changing tools report those as `retryable=false`, because an earlier
COM call of the same tool may already have run; see the previous section.

---

## Pydantic: Why We Use It

| Reason | Benefit |
|--------|---------|
| **Schema enforcement** | Strict JSON-mode validation rejects `"10"` for an integer or `"false"` for a boolean; no hand-written parsing |
| **JSON Schema generation** | LLM agents see the exact input contract for every tool |
| **Structured error reports** | Validation failure output says exactly which field and why |
| **Rust core** | Sub-millisecond validation; no performance cost on tool calls |

Inputs that do not match the published JSON schema are rejected as
non-retryable `INVALID_ARGUMENT` errors before any service call. Strings are
not converted to numbers or booleans, and JSON-encoded strings sent in place
of nested objects or arrays are rejected. The one exception is the whole
`params` object of a read-only tool, which may be sent as a JSON string (see
[Layer 1](#layer-1--input-validation)). Enum value strings, integers for
numbers, and `null` for nullable fields remain valid. Integral floats such as
`5.0` are rejected for integer fields.

---

## Error Code Reference

Codes the server and the COM bridge produce for every tool. Domain services
add their own precondition and outcome codes (see
[Layer 2](#layer-2--precondition-guard)); each comes with a message, a
recovery hint and, where one applies, `next_tool`.
[`controldesk_mcp/models/error_catalogue.py`](../controldesk_mcp/models/error_catalogue.py)
is the authoritative catalogue of produced codes, categories, retryability
and concise summaries. The AST-based
[`scripts/audit_error_codes.py`](../scripts/audit_error_codes.py) audit checks
that it covers every producer, including dynamic code expressions and
pass-through sites.

Two codes have multiple observed categories because they are produced through
different paths: `BRIDGE_INVALID_ARGUMENT` is `OPERATION` for HRESULT
classification and `PRECONDITION` for domain-state checks;
`EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED` is `INPUT_VALIDATION` at the tool
boundary and `PRECONDITION` in the COM bridge. The catalogue records both
categories; this phase does not change either producer.

### Complete error-code catalogue (generated)

The complete catalogue below is generated from
[`controldesk_mcp/models/error_catalogue.py`](../controldesk_mcp/models/error_catalogue.py).
Run `python scripts/generate_error_code_docs.py` to update it;
`python scripts/generate_error_code_docs.py --check` verifies it.

<!-- BEGIN GENERATED ERROR CODE CATALOGUE -->
| `error_code` | Category | Retryable | Summary |
|---|---|:---:|---|
| `APP_ATTACH_ONLY_SWITCH_UNSUPPORTED` | PRECONDITION | No | APP attach only switch unsupported. |
| `APP_ATTACH_ONLY_VERSION_CONFLICT` | PRECONDITION | No | APP attach only version conflict. |
| `APP_FIXED_TARGET_CONFLICT` | PRECONDITION | No | APP fixed target conflict. |
| `BRIDGE_ACCESS_DENIED` | SYSTEM | No | Bridge access denied. |
| `BRIDGE_BAD_INPUT` | INPUT_VALIDATION | No | Bridge bad input. |
| `BRIDGE_BUS_ACCESS_NOT_FOUND` | PRECONDITION | No | Bridge bus access not found. |
| `BRIDGE_BUS_PLATFORM_NOT_FOUND` | PRECONDITION | No | Bridge bus platform not found. |
| `BRIDGE_BUS_SYSTEM_NOT_FOUND` | PRECONDITION | No | Bridge bus system not found. |
| `BRIDGE_CALIBRATION_NOT_STARTED` | PRECONDITION | No | Bridge calibration not started. |
| `BRIDGE_DIAG_INTERFACE_NOT_FOUND` | PRECONDITION | No | Bridge DIAG interface not found. |
| `BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION` | PRECONDITION | No | Bridge DIAG invalid physical connection. |
| `BRIDGE_DIAG_INVALID_PROTOCOL` | PRECONDITION | No | Bridge DIAG invalid protocol. |
| `BRIDGE_DIAG_LINK_NOT_FOUND` | PRECONDITION | No | Bridge DIAG link not found. |
| `BRIDGE_DIAG_NO_DATABASE` | PRECONDITION | No | Bridge DIAG no database. |
| `BRIDGE_DIAG_PLATFORM_CONNECTED` | PRECONDITION | No | Bridge DIAG platform connected. |
| `BRIDGE_DIAG_PLATFORM_NOT_FOUND` | PRECONDITION | No | Bridge DIAG platform not found. |
| `BRIDGE_DIAG_STATUS_SETTING_UNKNOWN` | PRECONDITION | No | Bridge DIAG status setting unknown. |
| `BRIDGE_DIAG_VEHICLE_NOT_FOUND` | PRECONDITION | No | Bridge DIAG vehicle not found. |
| `BRIDGE_DIAG_WRONG_TYPE` | PRECONDITION | No | Bridge DIAG wrong type. |
| `BRIDGE_ERROR` | UNKNOWN | No | A ControlDesk bridge error occurred. |
| `BRIDGE_EXPERIMENT_NOT_FOUND` | PRECONDITION | No | Bridge experiment not found. |
| `BRIDGE_GROUP_NOT_FOUND` | PRECONDITION | No | Bridge group not found. |
| `BRIDGE_INSTRUMENT_NOT_FOUND` | PRECONDITION | No | Bridge instrument not found. |
| `BRIDGE_INTERNAL_ERROR` | PRECONDITION | No | Bridge internal error. |
| `BRIDGE_INVALID_ARGUMENT` | OPERATION, PRECONDITION | No | ControlDesk rejected an argument as invalid. |
| `BRIDGE_INVALID_BUS_TYPE` | PRECONDITION | No | Bridge invalid bus type. |
| `BRIDGE_INVALID_TIME_AXIS` | PRECONDITION | No | Bridge invalid time axis. |
| `BRIDGE_LAYOUT_NOT_FOUND` | PRECONDITION | No | Bridge layout not found. |
| `BRIDGE_LOGGER_ALREADY_RUNNING` | PRECONDITION | No | Bridge logger already running. |
| `BRIDGE_LOGGER_NOT_FOUND` | PRECONDITION | No | Bridge logger not found. |
| `BRIDGE_LOGGER_STATE_UNKNOWN` | PRECONDITION | No | Bridge logger state unknown. |
| `BRIDGE_MEASUREMENT_ACTIVE` | PRECONDITION | No | Bridge measurement active. |
| `BRIDGE_MONITOR_ALREADY_RUNNING` | PRECONDITION | No | Bridge monitor already running. |
| `BRIDGE_MONITOR_NOT_FOUND` | PRECONDITION | No | Bridge monitor not found. |
| `BRIDGE_MONITOR_STATE_UNKNOWN` | PRECONDITION | No | Bridge monitor state unknown. |
| `BRIDGE_NOT_INSTALLED` | UNKNOWN | No | No ControlDesk installation was found. |
| `BRIDGE_NOT_LICENSED` | SYSTEM | No | Bridge not licensed. |
| `BRIDGE_NO_ACTIVE_LAYOUT` | PRECONDITION | No | Bridge no active layout. |
| `BRIDGE_NO_BUS_NAVIGATOR` | PRECONDITION | No | Bridge no bus navigator. |
| `BRIDGE_NO_DATA_SETS` | PRECONDITION | No | Bridge no data sets. |
| `BRIDGE_NO_EXPERIMENT` | PRECONDITION | No | No experiment is currently open. |
| `BRIDGE_NO_PROJECT` | PRECONDITION | No | No project is currently open. |
| `BRIDGE_NO_ROOT` | PRECONDITION | No | Bridge no root. |
| `BRIDGE_NO_VARIABLE_DESCRIPTION` | PRECONDITION | No | Bridge no variable description. |
| `BRIDGE_OPERATION_ERROR` | OPERATION | No | Bridge operation error. |
| `BRIDGE_OPERATION_FAILED` | OPERATION | No | Bridge operation failed. |
| `BRIDGE_OUT_OF_MEMORY` | SYSTEM | Yes | Bridge out of memory. |
| `BRIDGE_PLATFORM_DISCONNECTED` | PRECONDITION | No | Bridge platform disconnected. |
| `BRIDGE_PLATFORM_NOT_FOUND` | PRECONDITION | No | Bridge platform not found. |
| `BRIDGE_PRECONDITION` | PRECONDITION | No | Bridge precondition. |
| `BRIDGE_PROJECT_NOT_FOUND` | PRECONDITION | No | Bridge project not found. |
| `BRIDGE_REPLAY_NOT_FOUND` | PRECONDITION | No | Bridge replay not found. |
| `BRIDGE_ROOT_NOT_FOUND` | PRECONDITION | No | Bridge root not found. |
| `BRIDGE_SYSTEM_NOT_FOUND` | PRECONDITION | No | Bridge system not found. |
| `BRIDGE_UNKNOWN` | UNKNOWN | No | The bridge could not determine the cause of the failure. |
| `BRIDGE_VARIABLE_AMBIGUOUS` | PRECONDITION | No | Bridge variable ambiguous. |
| `BRIDGE_VARIABLE_DESCRIPTION_NOT_FOUND` | PRECONDITION | No | Bridge variable description not found. |
| `BRIDGE_VARIABLE_NOT_FOUND` | PRECONDITION | No | Bridge variable not found. |
| `BRIDGE_VARIABLE_NOT_STRING` | PRECONDITION | No | Bridge variable not string. |
| `BRIDGE_WINDOW_NOT_FOUND` | PRECONDITION | No | Bridge window not found. |
| `BRIDGE_WINDOW_NOT_NORMAL` | PRECONDITION | No | Bridge window not normal. |
| `BRIDGE_WRONG_BITNESS` | PRECONDITION | No | Bridge wrong bitness. |
| `BUS_LOGGER_START_OUTCOME_UNKNOWN` | OPERATION | No | Bus logger start outcome unknown. |
| `BUS_LOGGER_STOP_OUTCOME_UNKNOWN` | OPERATION | No | Bus logger stop outcome unknown. |
| `BUS_MONITOR_START_OUTCOME_UNKNOWN` | OPERATION | No | Bus monitor start outcome unknown. |
| `BUS_MONITOR_STOP_OUTCOME_UNKNOWN` | OPERATION | No | Bus monitor stop outcome unknown. |
| `BUS_REPLAY_ACTIVATE_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay activate outcome unknown. |
| `BUS_REPLAY_ALREADY_RUNNING` | PRECONDITION | No | Bus replay already running. |
| `BUS_REPLAY_CLEAR_ALL_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay clear all outcome unknown. |
| `BUS_REPLAY_CONFIGURE_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay configure outcome unknown. |
| `BUS_REPLAY_CREATE_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay create outcome unknown. |
| `BUS_REPLAY_REMOVE_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay remove outcome unknown. |
| `BUS_REPLAY_RENAME_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay rename outcome unknown. |
| `BUS_REPLAY_START_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay start outcome unknown. |
| `BUS_REPLAY_STATE_UNKNOWN` | PRECONDITION | No | Bus replay state unknown. |
| `BUS_REPLAY_STOP_OUTCOME_UNKNOWN` | OPERATION | No | Bus replay stop outcome unknown. |
| `CALIBRATION_NOT_RUNNING` | PRECONDITION | No | Calibration not running. |
| `CALIBRATION_OPERATION_OUTCOME_UNKNOWN` | OPERATION | No | Calibration operation outcome unknown. |
| `CALIBRATION_STATE_UNKNOWN` | OPERATION | No | Calibration state unknown. |
| `COM_ACTIVE_OBJECT_UNAVAILABLE` | CONNECTION | No | COM active object unavailable. |
| `COM_BUSY` | TIMEOUT | Yes | The call did not start because an earlier ControlDesk call is still running; nothing was executed. |
| `COM_DISCONNECTED` | CONNECTION | No | COM disconnected. |
| `COM_DISPATCH_ERROR` | OPERATION | No | COM dispatch error. |
| `COM_FIXED_TARGET_MISMATCH` | CONNECTION | No | COM fixed target mismatch. |
| `COM_FIXED_TARGET_UNAVAILABLE` | CONNECTION | No | COM fixed target unavailable. |
| `COM_MEMBER_NOT_FOUND` | OPERATION | No | COM member not found. |
| `COM_SERVER_EXEC_FAILED` | CONNECTION | No | ControlDesk could not start or accept COM activation. |
| `COM_SERVER_FAULT` | CONNECTION | Yes | COM server fault. |
| `COM_SERVER_STOPPING` | CONNECTION | No | COM server stopping. |
| `COM_SERVER_UNAVAILABLE` | CONNECTION | No | COM server unavailable. |
| `COM_TIMEOUT` | TIMEOUT | No | COM timeout. |
| `COM_TYPE_LIBRARY_UNAVAILABLE` | SYSTEM | No | COM type library unavailable. |
| `COM_UI_BLOCKING` | UI_BLOCKING | No | COM UI blocking. |
| `COM_UNKNOWN_NAME` | OPERATION | No | COM unknown name. |
| `COM_VERSION_MISMATCH` | VERSION_MISMATCH | No | COM version mismatch. |
| `COM_WRONG_THREAD` | OPERATION | No | COM wrong thread. |
| `DATA_LOGGER_ALREADY_EXISTS` | PRECONDITION | No | Data logger already exists. |
| `DATA_LOGGER_NOT_FOUND` | PRECONDITION | No | Data logger not found. |
| `DATA_LOGGER_OPERATION_OUTCOME_UNKNOWN` | OPERATION | No | Data logger operation outcome unknown. |
| `DATA_LOGGER_PLATFORM_NOT_FOUND` | PRECONDITION | No | Data logger platform not found. |
| `DATA_SET_ACTIVATION_PARTIAL` | OPERATION | No | Data set activation partial. |
| `DEVICE_NOT_ONLINE` | PRECONDITION | No | Device not online. |
| `DIAG_DATABASE_FILE_SOURCE_PATH_INVALID` | OPERATION | No | DIAG database file source path invalid. |
| `DIAG_INTERFACE_SELECTION_OUTCOME_UNKNOWN` | OPERATION | No | DIAG interface selection outcome unknown. |
| `DIAG_LINK_CONFIGURATION_OUTCOME_UNKNOWN` | OPERATION | No | DIAG link configuration outcome unknown. |
| `DIAG_LINK_SELECTION_OUTCOME_UNKNOWN` | OPERATION | No | DIAG link selection outcome unknown. |
| `DIAG_ODX_FILE_OUTCOME_UNKNOWN` | OPERATION | No | DIAG ODX file outcome unknown. |
| `DIAG_SELECTION_STATE_UNKNOWN` | OPERATION | No | DIAG selection state unknown. |
| `DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN` | OPERATION | No | DIAG vehicle selection outcome unknown. |
| `ECU_DIAG_SETUP_RESULT_MISSING` | UNKNOWN | No | ECU DIAG setup result missing. |
| `EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED` | INPUT_VALIDATION, PRECONDITION | No | ControlDesk cannot create a new experiment without activating it. |
| `EXPERIMENT_STATE_UNKNOWN` | PRECONDITION | No | Experiment state unknown. |
| `INSTRUMENT_ADD_OUTCOME_UNKNOWN` | OPERATION | No | Instrument add outcome unknown. |
| `INSTRUMENT_ARRANGE_OUTCOME_UNKNOWN` | OPERATION | No | Instrument arrange outcome unknown. |
| `INSTRUMENT_CONFIGURE_OUTCOME_UNKNOWN` | OPERATION | No | Instrument configure outcome unknown. |
| `INSTRUMENT_CONNECT_OUTCOME_UNKNOWN` | OPERATION | No | Instrument connect outcome unknown. |
| `INSTRUMENT_DISCONNECT_OUTCOME_UNKNOWN` | OPERATION | No | Instrument disconnect outcome unknown. |
| `INSTRUMENT_MOVE_OUTCOME_UNKNOWN` | OPERATION | No | Instrument move outcome unknown. |
| `INSTRUMENT_REMOVE_OUTCOME_UNKNOWN` | OPERATION | No | Instrument remove outcome unknown. |
| `INSTRUMENT_SIGNAL_STATE_UNKNOWN` | OPERATION | No | Instrument signal state unknown. |
| `INSTRUMENT_XY_PLOTTER_UNSUPPORTED` | PRECONDITION | No | Instrument xy plotter unsupported. |
| `INVALID_ACTION` | INPUT_VALIDATION | No | Invalid action. |
| `INVALID_ARGUMENT` | INPUT_VALIDATION | No | Invalid argument. |
| `INVALID_PARAM` | INPUT_VALIDATION | No | Invalid param. |
| `LOG_ENUMERATION_FAILED` | OPERATION | No | Log enumeration failed. |
| `MEASUREMENT_ALREADY_RUNNING` | PRECONDITION | No | Measurement already running. |
| `MEASUREMENT_CONFIGURATION_UNKNOWN` | PRECONDITION | No | Measurement configuration unknown. |
| `MEASUREMENT_NOT_RUNNING` | PRECONDITION | No | Measurement not running. |
| `MEASUREMENT_OPERATION_OUTCOME_UNKNOWN` | OPERATION | No | Measurement operation outcome unknown. |
| `MEASUREMENT_PLATFORM_NOT_CONNECTED` | PRECONDITION | No | Measurement platform not connected. |
| `MEASUREMENT_PLATFORM_STATE_UNKNOWN` | PRECONDITION | No | Measurement platform state unknown. |
| `MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN` | OPERATION | No | Measurement raster add outcome unknown. |
| `MEASUREMENT_RASTER_NAME_EXISTS` | PRECONDITION | No | Measurement raster name exists. |
| `MEASUREMENT_RASTER_NOT_FOUND` | PRECONDITION | No | Measurement raster not found. |
| `MEASUREMENT_RASTER_NOT_REMOVABLE` | PRECONDITION | No | Measurement raster not removable. |
| `MEASUREMENT_SIGNAL_LIST_EMPTY` | PRECONDITION | No | Measurement signal list empty. |
| `MEASUREMENT_STATE_UNKNOWN` | OPERATION | No | Measurement state unknown. |
| `MISSING_PARAM` | INPUT_VALIDATION | No | Missing param. |
| `PLATFORM_CALIBRATION_ACTIVE` | PRECONDITION | No | Platform calibration active. |
| `PLATFORM_MEASUREMENT_ACTIVE` | PRECONDITION | No | Platform measurement active. |
| `PLATFORM_OPERATION_OUTCOME_UNKNOWN` | OPERATION | No | Platform operation outcome unknown. |
| `PLATFORM_STATE_UNKNOWN` | PRECONDITION | No | Platform state unknown. |
| `PREVIEW_STALE` | PRECONDITION | No | The preview token no longer matches the current target, options or items; nothing was changed. |
| `PROJECT_OVERWRITE_UNSUPPORTED` | PRECONDITION | No | Project overwrite unsupported. |
| `PROJECT_SETTINGS_UNSUPPORTED` | PRECONDITION | No | Project settings unsupported. |
| `PROPOSED_CALIBRATION_NOT_ACTIVE` | PRECONDITION | No | Proposed calibration not active. |
| `PROPOSED_CALIBRATION_OUTCOME_UNKNOWN` | OPERATION | No | Proposed calibration outcome unknown. |
| `PROPOSED_CALIBRATION_STATE_UNKNOWN` | OPERATION | No | Proposed calibration state unknown. |
| `READ_ONLY_MODE` | PRECONDITION | No | Read only mode. |
| `RECORDER_ALREADY_STARTED` | PRECONDITION | No | Recorder already started. |
| `RECORDER_CONFIGURE_OUTCOME_UNKNOWN` | OPERATION | No | Recorder configure outcome unknown. |
| `RECORDER_NOT_STARTED` | PRECONDITION | No | Recorder not started. |
| `RECORDER_NOT_WAITING_FOR_TRIGGER` | PRECONDITION | No | Recorder not waiting for trigger. |
| `RECORDER_OPERATION_OUTCOME_UNKNOWN` | OPERATION | No | Recorder operation outcome unknown. |
| `RECORDER_START_REFUSED` | OPERATION | No | Recorder start refused. |
| `RECORDER_STATE_UNKNOWN` | OPERATION | No | Recorder state unknown. |
| `RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN` | OPERATION | No | Recorder stop condition outcome unknown. |
| `TOOLSET_DISABLED` | PRECONDITION | No | Toolset disabled. |
| `TOOLSET_ENABLE_UNAVAILABLE` | PRECONDITION | No | Toolset enable unavailable. |
| `TOOL_OUTCOME_UNKNOWN` | SYSTEM | No | The tool may have changed ControlDesk state, but its final outcome could not be confirmed. |
| `VARIABLE_APPLICATION_STATE_UNKNOWN` | PRECONDITION | No | Variable application state unknown. |
| `VARIABLE_INIT_ONLY_LOCKED` | PRECONDITION | No | Variable init only locked. |
| `VARIABLE_NOT_FOUND` | INPUT_VALIDATION | No | Variable not found. |
| `VARIABLE_NOT_WRITABLE` | PRECONDITION | No | Variable not writable. |
| `VARIABLE_PARENT_UNVERIFIED` | PRECONDITION | No | Variable parent unverified. |
| `VARIABLE_RESOLUTION_AMBIGUOUS` | INPUT_VALIDATION | No | Variable resolution ambiguous. |
| `VARIABLE_RESOLUTION_FAILED` | INPUT_VALIDATION | No | Variable resolution failed. |
| `VARIABLE_TYPE_MISMATCH` | PRECONDITION | No | Variable type mismatch. |
| `VARIABLE_WRITE_OUTCOME_UNKNOWN` | OPERATION | No | Variable write outcome unknown. |
| `VARIABLE_WRITE_SAFETY_UNKNOWN` | PRECONDITION | No | Variable write safety unknown. |
| `WINDOW_VISIBILITY_UNKNOWN` | OPERATION | No | Window visibility unknown. |
<!-- END GENERATED ERROR CODE CATALOGUE -->

### Selected server recovery guidance

The following hand-maintained tables preserve detailed recovery guidance for
common server, COM, and domain failures. Their category and retryability
columns are informative; the generated catalogue above is authoritative.

| `error_code` | Category | Retryable | Recovery Hint |
|---|---|:---:|---|
| `INVALID_ARGUMENT` | `INPUT_VALIDATION` | No | Fix the fields named in `detail`; tool fields go inside `params` |
| `MISSING_PARAM` | `INPUT_VALIDATION` | No | Add the field the chosen `action` requires |
| `INVALID_ACTION` | `INPUT_VALIDATION` | No | Use an action the tool lists |
| `TOOLSET_DISABLED` | `PRECONDITION` | No | Enable the named toolset (`CONTROLDESK_TOOLSETS` or `controldesk_toolset_enable`) |
| `READ_ONLY_MODE` | `PRECONDITION` | No | The change was not made; turn off `CONTROLDESK_READ_ONLY` to allow it |
| `TOOLSET_ENABLE_UNAVAILABLE` | `PRECONDITION` | No | Add the toolset to `CONTROLDESK_TOOLSETS` and restart the server |
| `TOOL_OUTCOME_UNKNOWN` | `SYSTEM` | No | Inspect ControlDesk state before deciding whether to retry |

### Selected COM bridge recovery guidance

| `error_code` | Category | HRESULT(s) | Retryable | Recovery Hint |
|---|---|---|:---:|---|
| `COM_TIMEOUT` | `TIMEOUT` | — | No | The operation may still be running or may have changed state; inspect state before retrying |
| `COM_BUSY` | `TIMEOUT` | — | Yes | The call did not run because an earlier call still occupies the COM thread; wait, then retry |
| `COM_UI_BLOCKING` | `UI_BLOCKING` | `0x80010001` | No | Dismiss the open ControlDesk dialog, verify the operation state, then retry only if safe to repeat |
| `COM_DISCONNECTED` | `CONNECTION` | `0x80010108`, other `FACILITY_RPC` HRESULTs | No | Call `controldesk_app_start_or_attach` |
| `COM_FIXED_TARGET_UNAVAILABLE` | `CONNECTION` | — | No | Check the pinned process and its window; if the process exited or could not be pinned, restart the MCP server with the intended running PID |
| `COM_FIXED_TARGET_MISMATCH` | `CONNECTION` | — | No | The registered COM object does not belong to the pinned PID; check which instance is registered |
| `APP_FIXED_TARGET_CONFLICT` | `PRECONDITION` | — | No | Use the configured instance; for a different instance, update the MCP configuration and restart the MCP server |
| `COM_SERVER_UNAVAILABLE` | `CONNECTION` | `0x800706BA` | No | ControlDesk is not running or was closed; call `controldesk_app_start_or_attach` |
| `COM_SERVER_STOPPING` | `CONNECTION` | `0x80004007` | No | Wait and call `controldesk_app_start_or_attach` |
| `COM_SERVER_FAULT` | `CONNECTION` | `0x80010105` | Yes | Restart ControlDesk if the issue persists |
| `COM_WRONG_THREAD` | `OPERATION` | `0x8001010E` | No | STA executor not initialised — server configuration error |
| `COM_MEMBER_NOT_FOUND` | `OPERATION` | `0x80020003` | No | Check the member name, call kind, and arguments against the installed automation interface |
| `COM_UNKNOWN_NAME` | `OPERATION` | `0x80020006` | No | Check the member name against the installed automation interface |
| `COM_DISPATCH_ERROR` | `OPERATION` | Other `FACILITY_DISPATCH` HRESULTs | No | Inspect the HRESULT and the installed automation interface |
| `COM_TYPE_LIBRARY_UNAVAILABLE` | `SYSTEM` | `0x80029C4A` | No | Repair the ControlDesk installation or COM registration |
| `BRIDGE_OPERATION_FAILED` | `OPERATION` | `0x80004005`, `0x80020009`, `0x80004002`, `0x80000001` | No | Check the ControlDesk Messages pane |
| `MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN` | `OPERATION` | Underlying COM error while reading the added raster's name or sampling period | No | List rasters and inspect state before retrying |
| `MEASUREMENT_RASTER_NOT_FOUND` | `PRECONDITION` | — | No | List rasters to get valid platform and raster names |
| `MEASUREMENT_RASTER_NAME_EXISTS` | `PRECONDITION` | — | No | Choose a different `new_raster_name` or use the existing raster |
| `MEASUREMENT_RASTER_NOT_REMOVABLE` | `PRECONDITION` | — | No | Only additional rasters (`is_additional=true`) can be removed |
| `BRIDGE_INVALID_ARGUMENT` | `OPERATION` | `0x80070057`, `0x80020005`, `0x8002000B`, `0x8002000E` | No | Fix the parameter value |
| `BRIDGE_ACCESS_DENIED` | `SYSTEM` | `0x80070005` | No | Check dSPACE license and user rights |
| `BRIDGE_OUT_OF_MEMORY` | `SYSTEM` | `0x8007000E` | Yes | Free resources and retry |
| `BRIDGE_NOT_LICENSED` | `SYSTEM` | `0x80040112` | No | Install the correct dSPACE license |
| `BRIDGE_NOT_INSTALLED` | `UNKNOWN` | — | No | Install ControlDesk or set `CONTROLDESK_VERSION` to an installed release |
| `DEVICE_NOT_ONLINE` | `PRECONDITION` | Any, with IErrorInfo "must be in online mode" | No | Start measurement (signals) or online calibration (parameters), then retry |
| `BRIDGE_UNKNOWN` | `UNKNOWN` | any other | No | Check the ControlDesk Messages pane and the server log |

Variable setter failures return `VARIABLE_WRITE_OUTCOME_UNKNOWN` because the
setter, or an earlier step of a curve or map write, may have changed values.
The message includes the mapped cause, including `DEVICE_NOT_ONLINE` for an
explicit "must be in online mode" error. Inspect the target values and state
before retrying; offline parameter reads can reflect mirrored memory only.

Initialization-only writes return `VARIABLE_APPLICATION_STATE_UNKNOWN` without
calling the setter when the named platform has sub-platforms or its exposed
sub-platform count cannot be read. The parent platform's real-time application
state does not establish which application owns the variable or a common axis.

Curve and map reads and writes return `VARIABLE_TYPE_MISMATCH` (non-retryable)
without accessing values when the variable reports a different known type, for
example a `ValueBlock` table. The recovery hint names the matching `read_type`
or `action`. An unreadable type falls through to the COM call.

### Warning codes

Warnings come with a successful result; they are not errors.

| Warning code | Where | Meaning |
|---|---|---|
| `TOOL_DEPRECATED` | `deprecation.code` in results of `controldesk_ecu_diagnostics_link_setup` | The tool still works but will be removed; call `deprecation.replacement_tool` with `action=deprecation.replacement_action` instead |
| `MEASUREMENT_NOT_RUNNING` | `warnings[].code` in results of `controldesk_variable_read` | A measurement signal returned no value because measurement is not running; start measurement before relying on the value |

### HRESULT Quick Reference

| HRESULT | Hex | Facility | Note |
|---------|-----|----------|------|
| `E_FAIL` | `0x80004005` | NULL | Generic failure — maps to `BRIDGE_OPERATION_FAILED` |
| `E_NOINTERFACE` | `0x80004002` | NULL | Interface not supported on this object |
| `E_NOTIMPL` | `0x80000001` | NULL | Method not implemented |
| `CO_E_SERVER_STOPPING` | `0x80004007` | NULL | ControlDesk is shutting down |
| `CLASS_E_NOTLICENSED` | `0x80040112` | ITF | No dSPACE license |
| `RPC_E_CALL_REJECTED` | `0x80010001` | RPC | STA busy — ControlDesk dialog is open |
| `RPC_E_DISCONNECTED` | `0x80010108` | RPC | ControlDesk process closed |
| `RPC_E_WRONGTHREAD` | `0x8001010E` | RPC | COM called from wrong thread — STA executor missing |
| `RPC_E_SERVERFAULT` | `0x80010105` | RPC | Exception propagated from COM server |
| `RPC_S_SERVER_UNAVAILABLE` | `0x800706BA` | WIN32 | ControlDesk is not running |
| `DISP_E_MEMBERNOTFOUND` | `0x80020003` | DISPATCH | Member call not accepted — not proof of a version mismatch |
| `DISP_E_TYPEMISMATCH` | `0x80020005` | DISPATCH | Wrong argument type |
| `DISP_E_UNKNOWNNAME` | `0x80020006` | DISPATCH | Property name not recognised |
| `DISP_E_EXCEPTION` | `0x80020009` | DISPATCH | **ControlDesk app-level error — read `IErrorInfo.Description`** |
| `DISP_E_BADINDEX` | `0x8002000B` | DISPATCH | Collection index out of range |
| `DISP_E_BADPARAMCOUNT` | `0x8002000E` | DISPATCH | Wrong number of arguments |

---

## End-to-End Example

**Tool:** `controldesk_measurement_start`
**Scenario:** LLM calls the tool, but ControlDesk has a modal dialog open that blocks the COM thread.

### Request
```json
{ "name": "controldesk_measurement_start", "arguments": { "params": { "dry_run": false } } }
```

### Flow

```
[0] Server checks
    OK  Tool is registered, in the core toolset, read-only mode is off

[1] Input Validation
    OK  params.dry_run=false matches the schema

[2] Precondition Guard
    OK  Experiment is active
    OK  Measurement is not already running

[3] COM Dispatch
    -> dispatch(start_measurement, timeout_ms=COM_STATE_CHANGE_TIMEOUT_MS)
    -> asyncio.wait_for(..., 60 s)
    X   60 seconds elapse -- ControlDesk had an error dialog open
    -> TimeoutError caught
    -> raise BridgeTimeoutError("COM call timed out after 60000 ms")

[4] Envelope Builder
    -> ErrorEnvelope(
           error_code="COM_TIMEOUT",
           category="TIMEOUT",
           retryable=False,
           recovery_hint="The operation may still be running or may have changed state; check state before retrying.",
       )
```

### Response
```json
{
  "isError": true,
  "content": [{
    "type": "text",
    "text": "{\"error_code\":\"COM_TIMEOUT\",\"category\":\"TIMEOUT\",\"message\":\"COM call timed out after 60000 ms\",\"retryable\":false,\"recovery_hint\":\"The operation may still be running or may have changed state; check state before retrying.\",\"next_tool\":null, ...}"
  }]
}
```

**Agent next action:** Parses `retryable=false` and the `recovery_hint`. Waits for ControlDesk to respond and checks the measurement state with `controldesk_measurement_query` before deciding whether another operation is appropriate.

---

*See also: [architecture.md](architecture.md) for the server architecture and COM bridge internals.*
