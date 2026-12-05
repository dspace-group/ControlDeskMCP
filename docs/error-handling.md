# ControlDesk MCP — Error Handling Architecture

**Scope:** Python MCP server wrapping ControlDesk COM automation (`ControlDeskNG.Application.2026-A`)  
**Context:** Every failure in ControlDesk propagates back as a COM error. The architecture below converts that into structured, actionable errors for LLM agents.

---

## Architecture Overview

### Layer Stack

```mermaid
flowchart TD
    A["MCP Tool Call<br/>(LLM Agent)"]
    L1["Layer 1 - Input Validation<br/>Pydantic schemas<br/>→ Error: INPUT_VALIDATION"]
    L2["Layer 2 - Precondition Guard<br/>Domain-state checks<br/>→ Error: PRECONDITION"]
    L3["Layer 3 - Circuit Breaker<br/>Failure count tracking<br/>→ Error: CIRCUIT_OPEN"]
    L4["Layer 4 - COM Guard 🔴<br/>STA executor + timeout<br/>HRESULT classifier<br/>→ CdError subclass"]
    L5["Layer 5 - Error Envelope Builder<br/>CdError → ErrorEnvelope<br/>→ CallToolResult"]
    B["MCP Response<br/>(isError: true +<br/>structured JSON)"]

    A --> L1
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L4 --> L5
    L5 --> B

    style L4 fill:#ff6b6b
    style A fill:#e8f4f8
    style B fill:#e8f4f8
```

### Component Interaction Flow

```mermaid
flowchart TD
    TH["Tool Handler"]

    V{"[1] Validate input<br/>PydanticSchema.validate()"}
    V_FAIL["❌ Fail<br/>return ErrorEnvelope<br/>INPUT_VALIDATION"]

    PG{"[2] Check preconditions<br/>PreconditionGuard.check()"}
    PG_FAIL["❌ Fail<br/>return ErrorEnvelope<br/>PRECONDITION"]

    CB{"[3] Circuit allowed?<br/>CircuitBreaker.call_allowed()"}
    CB_FAIL["❌ Open<br/>return ErrorEnvelope<br/>CIRCUIT_OPEN"]

    STA["[4] COM Guard<br/>STAExecutor.run<br/>com_call with timeout"]

    ERR{"Error type?"}
    TIMEOUT["⏱️ TimeoutError<br/>→ CdTimeoutError"]
    COM_ERR{"COM error?"}
    RPC_ERR["RPC 0x8001...<br/>→ CdConnectionError"]
    DISP_ERR["FACILITY_DISPATCH<br/>→ CdOperationError"]
    OTHER_ERR["Other HRESULT<br/>→ CdOperationError"]
    SUCCESS["✅ Success<br/>return result"]

    ENV["[5] Envelope Builder<br/>CdError → ErrorEnvelope<br/>CallToolResult"]

    TH --> V
    V -->|fail| V_FAIL
    V -->|ok| PG
    PG -->|fail| PG_FAIL
    PG -->|ok| CB
    CB -->|open| CB_FAIL
    CB -->|closed| STA
    STA --> ERR
    ERR -->|timeout| TIMEOUT
    ERR -->|com_error| COM_ERR
    COM_ERR -->|RPC| RPC_ERR
    COM_ERR -->|DISPATCH| DISP_ERR
    COM_ERR -->|other| OTHER_ERR
    ERR -->|success| SUCCESS
    TIMEOUT --> ENV
    RPC_ERR --> ENV
    DISP_ERR --> ENV
    OTHER_ERR --> ENV
    SUCCESS --> ENV

    V_FAIL --> END["MCP Error Response"]
    PG_FAIL --> END
    CB_FAIL --> END
    ENV --> END
```

---

## Layer Definitions

### Layer 1 — Input Validation

**What:** Pydantic model bound to every `@mcp.tool()` input. Arguments are validated in strict JSON mode against the published schema before any code runs; wrongly typed values are rejected rather than coerced.

**Why:**
- Eliminates `DISP_E_TYPEMISMATCH` / `DISP_E_BADPARAMCOUNT` COM errors before they happen.
- Pydantic produces structured error messages the LLM can read and self-correct from.
- JSON Schema is auto-generated — the LLM agent knows exactly what each tool expects.
- Rust-backed core; zero latency overhead.

```python
class MeasurementStartInput(BaseModel):
    timeout_ms: int = Field(default=10000, ge=1000, le=60000)
    trigger_mode: Literal["immediate", "external"] = "immediate"
```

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

**Checks performed:**

| Check | Error Code |
|-------|-----------|
| No active experiment | `CD_NO_EXPERIMENT` |
| Platform not connected | `CD_PLATFORM_DISCONNECTED` |
| Measurement already running | `CD_MEASUREMENT_ACTIVE` |
| Calibration not started | `CD_CALIBRATION_NOT_STARTED` |
| 32-bit Python process | `CD_WRONG_BITNESS` |

---

### Layer 3 — Circuit Breaker

**What:** Per-interface failure counter with three states. Prevents cascading COM calls to a broken ControlDesk instance.

**Why:**
- COM calls to a frozen ControlDesk still block the STA thread for the full timeout before failing. A circuit breaker makes subsequent calls fail instantly.
- Per-interface scope — one broken interface does not affect others.
- Enables graceful degradation during ControlDesk instability.

**States:**

```
CLOSED    --[N failures in window]--> OPEN
OPEN      --[cool-down expires]-----> HALF-OPEN
HALF-OPEN --[probe succeeds]---------> CLOSED
HALF-OPEN --[probe fails]-----------> OPEN
```

**Configuration (per interface):**

| Parameter | Default | Description |
|-----------|---------|-------------|
| `failure_threshold` | 3 | Consecutive failures to open the circuit |
| `window_seconds` | 60 | Rolling window for counting failures |
| `cooldown_seconds` | 30 | Time in OPEN state before probing |

**Interfaces covered:** `controldesk_app_start_or_attach`, `controldesk_platform_connect`, `experiment_load_and_activate`.
All other interfaces rely on COM Guard retry only.

**Error code produced:** `CIRCUIT_OPEN`  
**Recovery hint:** `"Wait 30 s and retry, or call controldesk_app_start_or_attach to reset the connection."`

---

### Layer 4 — COM Guard

**What:** Async context manager wrapping every COM call. Owns four responsibilities: STA thread dispatch, timeout enforcement, HRESULT classification, and `ILoLog` correlation write.

**Why:**
- ControlDesk COM objects are **STA-bound** — they must be called from the thread that created them. `asyncio` runs on a different thread; without an STA executor every COM call raises `RPC_E_WRONGTHREAD` (`0x8001010E`).
- ControlDesk can open a modal dialog during any COM call and block the thread indefinitely. Without a timeout, the MCP tool call hangs forever with no error.
- HRESULT values alone are ambiguous — `FACILITY_ITF` codes are per-interface. The guard adds interface name, method name, and `IErrorInfo` description.
- Writing to `Application.Log` via `ILoLog` creates a cross-system audit trail linked by `correlation_id`.

#### 4.1 STA Threading

ControlDesk's COM automation (`IDispatch`) runs on an **STA (Single-Threaded Apartment)** — meaning the COM object must be called from the exact OS thread that created it. The `asyncio` event loop runs on a different thread.

**Solution:** A dedicated single-thread `ThreadPoolExecutor` initialised with `CoInitialize()`.

```python
import concurrent.futures, pythoncom

sta_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=1,
    initializer=pythoncom.CoInitialize   # COM STA init on this thread only
)

# All COM calls dispatched via:
result = await asyncio.get_event_loop().run_in_executor(sta_executor, com_call)
```

**If skipped:** `RPC_E_WRONGTHREAD` (`0x8001010E`) — appears as a misleading "wrong thread" error with no obvious cause.

#### 4.2 Timeout and UI Blocking

**Root cause (documented in ControlDeskMCD3Automation.pdf §8.5):**
> *"ControlDesk's error messages are not transported to the automation system. The automation sequence is paused until the error message is confirmed by the user."*

Any modal dialog (error box, warning, confirmation) in ControlDesk **blocks the COM call on the STA thread**. From Python the call simply hangs — `com_error` is never raised.

The bridge's `dispatch()` uses `asyncio.wait_for` with `COM_TIMEOUT_MS`,
default 8000 ms. Platform connect/disconnect and measurement/calibration
start/stop instead use `COM_STATE_CHANGE_TIMEOUT_MS`, default 60000 ms; launch
and hardware registration have separate settings.

A timeout cancels queued work where possible, but cannot stop a COM call that
has started. The timeout is non-retryable by default: wait for ControlDesk and
inspect the relevant state before considering another call. Do not globally
change dialog settings as a timeout workaround; any such state change needs
explicit approval.

**Signals that UI blocking is happening:**
- `RPC_E_CALL_REJECTED` (`0x80010001`) — STA message pump is busy (dialog open).
- `asyncio.TimeoutError` on an otherwise healthy connection.

#### 4.3 HRESULT Classification

**Key rule:** `DISP_E_EXCEPTION` (`0x80020009`) is the HRESULT ControlDesk uses for virtually all internal errors. The actual error text is in `IErrorInfo.Description` — `e.args[2][2]` — not the HRESULT code.

```python
def _classify(e: pywintypes.com_error, iface, method, corr_id) -> CdError:
    hr = e.args[0] & 0xFFFFFFFF           # normalise to unsigned
    facility = (hr >> 16) & 0x1FFF
    desc = (e.args[2][2] if e.args[2] else None) or str(e.args[1])

    if hr in (0x80010001, 0x80010108):    # RPC_E_CALL_REJECTED, RPC_E_DISCONNECTED
        return CdBlockedByUiError(desc, hresult=hr, ...)
    if hr == 0x80004007:                  # CO_E_SERVER_STOPPING
        return CdConnectionError(desc, hresult=hr, ...)
    if facility == 1:                     # FACILITY_RPC
        return CdConnectionError(desc, hresult=hr, ...)
    if facility == 2:                     # FACILITY_DISPATCH — not proof of a version mismatch
        return CdOperationError(desc, hresult=hr, ...)
    if hr == 0x80020009:                  # DISP_E_EXCEPTION — read IErrorInfo
        return CdOperationError(desc, hresult=hr, ...)
    return CdOperationError(desc, hresult=hr, ...)
```

#### 4.4 Retry Logic

Applied for `retryable=True` errors only. Exponential backoff with jitter.

```
Attempt 1 -> fail (retryable)
Wait: 500 ms +/- 200 ms jitter  ->  Attempt 2
Wait: 1000 ms +/- 200 ms jitter ->  Attempt 3
                                 ->  Raise final CdError
```

| Parameter | Value |
|-----------|-------|
| `max_attempts` | 3 |
| `base_delay_ms` | 500 |
| `jitter_ms` | +/- 200 |

`retryable` means: repeating the same call unchanged, after a short wait, may
succeed. Errors that need something to change first are not retryable: a lost
connection (call `controldesk_app_start_or_attach`), a modal dialog (a person
must close it), or invalid input.

**Retryable errors:** `CdCircuitOpenError` (wait), `COM_SERVER_FAULT`,
`BRIDGE_OUT_OF_MEMORY`.

**Non-retryable:** `CdConnectionError`, `CdBlockedByUiError`, `CdTimeoutError`
by default, `CdOperationError`, `CdVersionError`, `CdPreconditionError`.

---

### Layer 5 — Error Envelope Builder

**What:** Converts a `CdError` into a Pydantic `ErrorEnvelope`. The MCP server registration adapter translates a returned envelope into the SDK's `ToolError`, which produces `isError: true` and JSON-serialized envelope text in the tool result.

**Why:**
- The JSON envelope in tool-result text lets clients parse `category`, `retryable`, and `recovery_hint`.
- Domain envelopes are directly parseable JSON in tool-result text. This path
  does not populate `structuredContent`; unrelated SDK `ToolError` handling is
  unchanged.
- `correlation_id` links the MCP error to an `ILoLog` entry in ControlDesk's own log.
- `recovery_hint` makes every error actionable without human intervention.
- Single Pydantic model is serialisable, testable, and version-stable.

```python
class ErrorEnvelope(BaseModel):
    error_code:     str                  # e.g. "COM_DISCONNECTED"
    category:       ErrorCategory        # see error code table
    message:        str                  # one-sentence human description
    detail:         str                  # HRESULT hex + IErrorInfo text
    hresult:        int | None           # raw HRESULT (unsigned), None if not COM
    com_interface:  str | None           # COM interface name
    com_method:     str | None           # COM method name
    retryable:      bool                 # True = the same call, unchanged, may succeed
    recovery_hint:  str                  # actionable instruction
    next_tool:      str | None           # first tool named in recovery_hint
    correlation_id: str                  # UUID -> ILoLog entry
```

The MCP registration adapter raises `ToolError` with the JSON-serialized
envelope. The SDK sets `isError: true`; callers of the underlying domain
functions still receive the `ErrorEnvelope` object directly.

Unknown tool names and malformed tool-call requests are protocol errors, not
domain errors: the server returns JSON-RPC `-32602`. Unknown names are not
echoed; refresh the tool list before correcting the request.

Known-tool input failures return a non-retryable `INVALID_ARGUMENT` envelope.
Its detail names affected fields and safe expected constraints; rejected
values and mapping keys are omitted. Unknown parameter names are reported.
Both outer tool arguments and nested `ToolInput` models reject unknown fields.
Unexpected execution or output-conversion failures return non-retryable
`TOOL_OUTCOME_UNKNOWN`; inspect ControlDesk state before considering a retry.
Unexpected failures caught inside the platform and variable services return
non-retryable `BRIDGE_UNKNOWN` through `unexpected_error_envelope`, which
reports only the exception type, never its message. Mapped COM
errors keep the ControlDesk `IErrorInfo` description but omit non-COM
exception text; the calibration and measurement post-call
state-read messages interpolate only such sanitized `BridgeError` text.

Tools whose annotations are neither read-only nor idempotent can change state
before a failure. For them the server turns any `retryable=true` domain
envelope (for example `COM_DISCONNECTED` or `COM_UI_BLOCKING`) into
`retryable=false`. It keeps the `error_code` and prefixes `recovery_hint`
with an instruction to inspect state before retrying. Read-only and idempotent
tools keep the mapped flag. Consolidated tools that mix read and write actions
are annotated as state-changing, so their read actions are also reported
conservatively until mixed actions are split.

---

## CdError Exception Hierarchy

```python
CdError                          # base: retryable=False
+-- CdConnectionError            # retryable=False -- RPC disconnect / server stop; reconnect first
+-- CdBlockedByUiError           # retryable=False -- RPC_E_CALL_REJECTED / dialog; close it first
+-- CdTimeoutError               # retryable=False -- asyncio.TimeoutError
+-- CdPreconditionError          # retryable=False -- domain state not ready
+-- CdOperationError             # retryable=False -- DISP_E_EXCEPTION / E_FAIL
+-- CdVersionError               # retryable=False -- explicit release mismatch
+-- CdCircuitOpenError           # retryable=True  -- circuit breaker OPEN
```

The `retryable=True` defaults above apply as mapped. State-changing tools
report them as `retryable=false`; see the previous section.

---

## Pydantic: Why We Use It

| Reason | Benefit |
|--------|---------|
| **Schema enforcement** | Strict JSON-mode validation rejects `"10"` for an integer or `"false"` for a boolean; no hand-written parsing |
| **JSON Schema generation** | LLM agents see the exact input contract for every tool |
| **Structured error reports** | Validation failure output says exactly which field and why |
| **Rust core** | Sub-millisecond validation; no performance cost on tool calls |

Inputs that do not match the published JSON schema are
rejected as non-retryable `INVALID_ARGUMENT` errors before any service call.
This includes JSON-encoded strings sent in place of objects or arrays, which
the SDK previously parsed for some clients. Enum value strings, integers for
numbers, and `null` for nullable fields remain valid. Integral floats such as
`5.0` are rejected for integer fields.

---

## Error Code Reference

| `error_code` | Category | HRESULT(s) | Retryable | Recovery Hint |
|---|---|---|:---:|---|
| `CD_BAD_INPUT` | `INPUT_VALIDATION` | — | No | Fix the tool call arguments |
| `CD_NO_EXPERIMENT` | `PRECONDITION` | — | No | Call `experiment_load_and_activate` |
| `CD_PLATFORM_DISCONNECTED` | `PRECONDITION` | — | No | Call `controldesk_platform_connect` |
| `CD_MEASUREMENT_ACTIVE` | `PRECONDITION` | — | No | Stop measurement first |
| `CD_CALIBRATION_NOT_STARTED` | `PRECONDITION` | — | No | Call `controldesk_calibration_start` |
| `DEVICE_NOT_ONLINE` | `PRECONDITION` | Any, with IErrorInfo "must be in online mode" | No | Start measurement (signals) or online calibration (parameters), then retry |
| `CD_WRONG_BITNESS` | `PRECONDITION` | — | No | Use 64-bit Python |
| `CIRCUIT_OPEN` | `CIRCUIT` | — | Yes | Wait cool-down; call `controldesk_app_start_or_attach` |
| `COM_TIMEOUT` | `TIMEOUT` | — | No | The operation may still be running or may have changed state; inspect state before retrying |
| `COM_UI_BLOCKING` | `UI_BLOCKING` | `0x80010001` | Yes | Dismiss the dialog and verify operation state before retrying |
| `COM_DISCONNECTED` | `CONNECTION` | `0x80010108` | Yes | Call `controldesk_app_start_or_attach` |
| `COM_SERVER_STOPPING` | `CONNECTION` | `0x80004007` | Yes | Wait and call `controldesk_app_start_or_attach` |
| `COM_WRONG_THREAD` | `CONNECTION` | `0x8001010E` | No | STA executor not initialised — server config error |
| `COM_MEMBER_NOT_FOUND` | `OPERATION` | `0x80020003` | No | Check the member name, call kind, and arguments against the installed automation interface |
| `COM_UNKNOWN_NAME` | `OPERATION` | `0x80020006` | No | Check the member name against the installed automation interface |
| `COM_DISPATCH_ERROR` | `OPERATION` | Other `FACILITY_DISPATCH` HRESULTs | No | Inspect the HRESULT and the installed automation interface |
| `COM_TYPE_LIBRARY_UNAVAILABLE` | `SYSTEM` | `0x80029C4A` | No | Repair the ControlDesk installation or COM registration |
| `CD_OPERATION_FAILED` | `OPERATION` | `0x80004005`, `0x80020009` | No | Check ControlDesk Messages pane; use `correlation_id` |
| `CD_INVALID_ARGUMENT` | `OPERATION` | `0x80070057` | No | Fix the parameter value |
| `CD_ACCESS_DENIED` | `SYSTEM` | `0x80070005` | No | Check dSPACE license and user rights |
| `CD_OUT_OF_MEMORY` | `SYSTEM` | `0x8007000E` | Yes | Free resources and retry |
| `CD_NOT_LICENSED` | `SYSTEM` | `0x80040112` | No | Install correct dSPACE license |
| `CD_OBJECT_INVALID` | `OPERATION` | `0x80020009` + `"Object is invalid"` | No | COM object released; re-acquire via `app.ActiveExperiment` |
| `CD_UNKNOWN` | `UNKNOWN` | any | No | Inspect dSPACE Log via `correlation_id` |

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

### HRESULT Quick Reference

| HRESULT | Hex | Facility | Note |
|---------|-----|----------|------|
| `E_FAIL` | `0x80004005` | NULL | Generic failure — most `CD_OPERATION_FAILED` map here |
| `E_NOINTERFACE` | `0x80004002` | NULL | Interface not supported on this object |
| `E_NOTIMPL` | `0x80000001` | NULL | Method not implemented |
| `CO_E_SERVER_STOPPING` | `0x80004007` | NULL | ControlDesk is shutting down |
| `CLASS_E_NOTLICENSED` | `0x80040112` | ITF | No dSPACE license |
| `RPC_E_CALL_REJECTED` | `0x80010001` | RPC | STA busy — ControlDesk dialog is open |
| `RPC_E_DISCONNECTED` | `0x80010108` | RPC | ControlDesk process closed |
| `RPC_E_WRONGTHREAD` | `0x8001010E` | RPC | COM called from wrong thread — STA executor missing |
| `RPC_E_SERVERFAULT` | `0x80010105` | RPC | Exception propagated from COM server |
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
{ "tool": "controldesk_measurement_start", "arguments": { "timeout_ms": 8000 } }
```

### Flow

```
[1] Input Validation
    OK  timeout_ms=8000 is valid (range: 1000-60000)

[2] Precondition Guard
    OK  Experiment is active
    OK  Platform is connected
    OK  Measurement not already running

[3] Circuit Breaker
    OK  IXaMeasurementConfiguration -> CLOSED (no recent failures)

[4] COM Guard
    -> run_in_executor(sta_thread, app.MeasurementDataManagement.Start)
    -> asyncio.timeout(8.0 s)
    X   8 seconds elapse -- ControlDesk had an error dialog open
    -> asyncio.TimeoutError caught
    -> raise CdTimeoutError(
           message="IXaMeasurementConfiguration.Start exceeded 8000 ms",
           recovery_hint="The operation may still be running or may have changed state; check state before retrying.",
           correlation_id="f3a1b2c4-..."
       )
    -> writes ILoLog entry with correlation_id="f3a1b2c4-..."

[5] Envelope Builder
    -> ErrorEnvelope(
           error_code="COM_TIMEOUT",
           category="TIMEOUT",
           retryable=False,
           recovery_hint="The operation may still be running or may have changed state; check state before retrying.",
           correlation_id="f3a1b2c4-..."
       )
```

### Response
```json
{
  "isError": true,
  "content": [{
    "type": "text",
    "text": "Error executing tool controldesk_measurement_start: {\"error_code\":\"COM_TIMEOUT\",\"category\":\"TIMEOUT\",\"message\":\"Start timed out.\",\"retryable\":false,\"recovery_hint\":\"The operation may still be running or may have changed state; check state before retrying.\",\"correlation_id\":\"f3a1b2c4-...\"}"
  }]
}
```

**Agent next action:** Parses `retryable=false` and the `recovery_hint`. Waits for ControlDesk to respond and checks the measurement state before deciding whether another operation is appropriate.

---

*See also: [architecture.md](architecture.md) for the five-layer server architecture and COM bridge internals.*
