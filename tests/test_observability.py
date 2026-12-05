"""MCP invocation logging and trace propagation."""

import asyncio
import io
import json
import logging
import os
import re
import sys
import tempfile
import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, PropertyMock

import pytest
from mcp import Client
from opentelemetry import trace
from pydantic import BaseModel

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.server.server import MCPServer


class _Input(BaseModel):
    value: int
    secret: str


@pytest.fixture
def invocation_log(monkeypatch):
    from controldesk_mcp.server import observability
    from controldesk_mcp.utils.logger import get_logger

    stream = io.StringIO()
    logger = get_logger(f"test.invocations.{uuid.uuid4().hex}", audit=True)
    monkeypatch.setattr(logger.handlers[0], "stream", stream)
    monkeypatch.setattr(observability, "_log", logger)
    return stream


def _server() -> MCPServer:
    from controldesk_mcp.server.observability import InvocationMiddleware

    server = MCPServer(name="observability-test")
    server.middleware.insert(1, InvocationMiddleware(server))
    return server


def _records(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_invocations_are_structured_private_and_classified(mode, invocation_log, caplog):
    from mcp.shared.exceptions import MCPError
    from mcp_types import INVALID_PARAMS

    from controldesk_mcp import __version__
    from controldesk_mcp.utils.logger import configure_root_level

    server = _server()
    caplog.set_level(logging.INFO, logger="mcp.server.mcpserver.server")

    @server.tool(name="test_run")
    async def test_run(params: _Input) -> str | ErrorEnvelope:
        if params.value == 2:
            return ErrorEnvelope(error_code="TEST_FAILURE", category="PRECONDITION", message=params.secret)
        if params.value == 3:
            raise RuntimeError(params.secret)
        return "ok"

    secret = "sensitive-value-123"
    try:
        configure_root_level("CRITICAL")
        async with Client(server, mode=mode) as client:
            ok = await client.call_tool("test_run", {"params": {"value": 1, "secret": secret}})
            await client.call_tool("test_run", {"params": {"secret": secret, "value": 1}})
            invalid = await client.call_tool("test_run", {"params": {"value": "invalid", "secret": secret}})
            domain = await client.call_tool("test_run", {"params": {"value": 2, "secret": secret}})
            failure = await client.call_tool("test_run", {"params": {"value": 3, "secret": secret}})
            with pytest.raises(MCPError) as unknown:
                await client.call_tool(secret, {"params": {"value": 1}})
    finally:
        configure_root_level("INFO")

    assert not ok.is_error
    assert all(result.is_error for result in (invalid, domain, failure))
    assert unknown.value.code == INVALID_PARAMS
    records = _records(invocation_log)
    assert len(records) == 6
    assert [record["properties"]["OutcomeCode"] for record in records] == [
        "OK",
        "OK",
        "INVALID_ARGUMENT",
        "TEST_FAILURE",
        "TOOL_OUTCOME_UNKNOWN",
        "PROTOCOL_-32602",
    ]
    assert records[-1]["properties"]["ToolName"] == "<unknown>"
    assert records[0]["properties"]["InputHash"] == records[1]["properties"]["InputHash"]
    assert records[0]["properties"]["InputHash"] != records[3]["properties"]["InputHash"]
    assert secret not in invocation_log.getvalue()
    assert secret not in caplog.text
    for record in records:
        properties = record["properties"]
        assert record["eventId"]["name"] == "ToolInvocationCompleted"
        assert record["service"]["version"] == __version__
        assert properties["ToolVersion"] == __version__
        assert re.fullmatch(r"[0-9a-f]{64}", properties["InputHash"])
        assert properties["DurationMs"] >= 0
        assert re.fullmatch(r"[0-9a-f]{32}", record["traceId"])
        assert re.fullmatch(r"[0-9a-f]{16}", record["spanId"])
        assert record["timestamp"].endswith("Z")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_trace_context_is_continued_across_concurrent_sta_calls(mode, invocation_log, monkeypatch):
    from controldesk_mcp.com_bridge.sta_thread import STAThread
    from controldesk_mcp.utils.logger import get_logger

    sta = STAThread()
    monkeypatch.setattr(sta, "_co_initialize", lambda: None)
    sta.start()
    server = _server()
    backend_stream = io.StringIO()
    backend_logger = get_logger(f"test.backend.{uuid.uuid4().hex}")
    monkeypatch.setattr(backend_logger.handlers[0], "stream", backend_stream)

    def backend_call():
        backend_logger.warning("backend work")
        return trace.get_current_span().get_span_context()

    @server.tool(name="trace_check")
    async def trace_check(params: _Input) -> str:
        context = await asyncio.wrap_future(sta.submit(backend_call))
        return json.dumps(
            {
                "traceId": f"{context.trace_id:032x}",
                "spanId": f"{context.span_id:016x}",
                "tracestate": context.trace_state.to_header(),
            }
        )

    trace_ids = ["4bf92f3577b34da6a3ce929d0e0e4736", "0123456789abcdef0123456789abcdef"]
    parent_ids = ["00f067aa0ba902b7", "fedcba9876543210"]
    try:
        async with Client(server, mode=mode) as client:
            results = await asyncio.gather(
                *(
                    client.call_tool(
                        "trace_check",
                        {"params": {"value": index, "secret": "not-logged"}},
                        meta={"traceparent": f"00-{trace_id}-{parent_id}-01", "tracestate": "sample=ok"},
                    )
                    for index, (trace_id, parent_id) in enumerate(zip(trace_ids, parent_ids))
                )
            )
    finally:
        sta.stop()

    records = _records(invocation_log)
    assert len(records) == 2
    by_trace = {record["traceId"]: record for record in records}
    backend_by_trace = {record["traceId"]: record for record in _records(backend_stream)}
    for result, trace_id, parent_id in zip(results, trace_ids, parent_ids):
        returned = json.loads(result.content[0].text)
        record = by_trace[trace_id]
        assert returned["traceId"] == trace_id
        assert returned["spanId"] == record["spanId"] != parent_id
        assert record["parentSpanId"] == parent_id
        assert returned["tracestate"] == "sample=ok"
        assert backend_by_trace[trace_id]["spanId"] == record["spanId"]
        assert backend_by_trace[trace_id]["parentSpanId"] == parent_id


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_domain_diagnostic_logs_do_not_include_tool_arguments(mode, invocation_log, monkeypatch):
    from controldesk_mcp import com_bridge
    from controldesk_mcp.com_bridge.errors import BridgeError
    from controldesk_mcp.server.app import mcp
    from controldesk_mcp.services import layout_service

    stream = io.StringIO()
    monkeypatch.setattr(layout_service._log.handlers[0], "stream", stream)
    monkeypatch.setattr(
        com_bridge,
        "dispatch",
        AsyncMock(side_effect=BridgeError("private-backend-detail", error_code="TEST_FAILURE")),
    )
    secret = "sensitive-layout-name"
    async with Client(mcp, mode=mode) as client:
        result = await client.call_tool("controldesk_layout_manage", {"params": {"action": "open", "name": secret}})

    assert result.is_error
    assert secret not in stream.getvalue()
    assert "private-backend-detail" not in stream.getvalue()
    (diagnostic,) = _records(stream)
    (invocation,) = _records(invocation_log)
    assert diagnostic["msg"] == "layout_open failed (error_code=TEST_FAILURE)"
    assert diagnostic["traceId"] == invocation["traceId"]
    assert diagnostic["spanId"] == invocation["spanId"]
    assert invocation["properties"]["OutcomeCode"] == "TEST_FAILURE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (
            "bridge",
            {"level": "WARNING", "msg": "platform_rename failed (error_code=TEST_FAILURE)"},
        ),
        (
            "unexpected",
            {"level": "ERROR", "msg": "platform_rename unexpected error (exception_type=RuntimeError)"},
        ),
    ],
)
async def test_service_failure_logs_omit_caller_values_and_exception_text(raised, expected, monkeypatch):
    from controldesk_mcp import com_bridge
    from controldesk_mcp.com_bridge.errors import BridgeError
    from controldesk_mcp.models.platform import PlatformRenameInput
    from controldesk_mcp.services import platform_service

    secret_name = "sensitive-platform-name"
    secret_detail = "private-backend-detail sensitive-platform-name"
    exc = BridgeError(secret_detail, error_code="TEST_FAILURE") if raised == "bridge" else RuntimeError(secret_detail)
    stream = io.StringIO()
    monkeypatch.setattr(platform_service._log.handlers[0], "stream", stream)
    monkeypatch.setattr(com_bridge, "dispatch", AsyncMock(side_effect=exc))

    result = await platform_service.rename_platform(
        PlatformRenameInput(platform_name=secret_name, new_name="sensitive-new-name")
    )

    assert isinstance(result, ErrorEnvelope)
    output = stream.getvalue()
    assert "sensitive" not in output
    assert "private-backend-detail" not in output
    assert "Traceback" not in output
    (record,) = _records(stream)
    assert {key: record[key] for key in expected} == expected
    assert "exception" not in record


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("operation", ["create", "import"])
async def test_project_com_diagnostic_omits_input_and_retains_sta_trace(mode, operation, invocation_log, monkeypatch):
    from controldesk_mcp.com_bridge.domains import project_com
    from controldesk_mcp.com_bridge.sta_thread import STAThread

    sta = STAThread()
    monkeypatch.setattr(sta, "_co_initialize", lambda: None)
    stream = io.StringIO()
    monkeypatch.setattr(project_com._log.handlers[0], "stream", stream)
    server = _server()

    def backend(secret):
        app = MagicMock()
        obj = MagicMock()
        if operation == "create":
            type(obj).DirectoryName = PropertyMock(side_effect=RuntimeError("private-backend-detail"))
            app.ActiveProjectRoot.Projects.Add.return_value = obj
            return project_com.project_create(app, secret)
        type(obj).Name = PropertyMock(side_effect=RuntimeError("private-backend-detail"))
        app.ActiveProject.Experiments.Import.return_value = obj
        return project_com.experiment_import(app, secret, "example")

    @server.tool(name="test_run")
    async def test_run(params: _Input) -> str:
        await asyncio.wrap_future(sta.submit(backend, params.secret))
        return "ok"

    secret = "sensitive-diagnostic-value"
    sta.start()
    try:
        async with Client(server, mode=mode) as client:
            result = await client.call_tool("test_run", {"params": {"value": 1, "secret": secret}})
    finally:
        sta.stop()

    assert not result.is_error
    records = _records(stream)
    assert len(records) == 1
    assert secret not in stream.getvalue()
    assert "private-backend-detail" not in stream.getvalue()
    expected = {
        "create": "Project created, but IXaProject.DirectoryName could not be read.",
        "import": "Experiment imported, but IXaExperiment.Name could not be read.",
    }
    assert records[0]["msg"] == expected[operation]
    assert records[0]["traceId"] == _records(invocation_log)[0]["traceId"]
    assert records[0]["spanId"] == _records(invocation_log)[0]["spanId"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_cancelled_sta_call_log_omits_callable_representation(mode, invocation_log, monkeypatch):
    import threading

    from controldesk_mcp.com_bridge import sta_thread

    sta = sta_thread.STAThread()
    monkeypatch.setattr(sta, "_co_initialize", lambda: None)
    stream = io.StringIO()
    monkeypatch.setattr(sta_thread._log.handlers[0], "stream", stream)
    monkeypatch.setattr(sta_thread._log.handlers[0], "level", logging.DEBUG)
    started = threading.Event()
    release = threading.Event()
    secret = "sensitive-callable-representation"

    class SensitiveCallable:
        def __repr__(self):
            return secret

        def __call__(self):
            raise AssertionError("cancelled call must not execute")

    server = _server()

    @server.tool(name="test_cancel")
    async def test_cancel() -> str:
        blocker = sta.submit(lambda: (started.set(), release.wait(timeout=3)))
        assert await asyncio.to_thread(started.wait, 2)
        pending = sta.submit(SensitiveCallable())
        assert pending.cancel()
        release.set()
        await asyncio.wrap_future(blocker)
        await asyncio.wrap_future(sta.submit(lambda: None))
        return "ok"

    sta.start()
    try:
        async with Client(server, mode=mode) as client:
            result = await client.call_tool("test_cancel", {})
    finally:
        release.set()
        sta.stop()

    assert not result.is_error
    diagnostics = [record for record in _records(stream) if "skipping cancelled" in record["msg"]]
    assert len(diagnostics) == 1
    assert secret not in stream.getvalue()
    assert diagnostics[0]["traceId"] == _records(invocation_log)[0]["traceId"]
    assert diagnostics[0]["spanId"] == _records(invocation_log)[0]["spanId"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_production_server_emits_invocation_records(mode, invocation_log):
    from controldesk_mcp.server.app import mcp

    async with Client(mcp, mode=mode) as client:
        result = await client.call_tool("controldesk_app_get_logs", {})

    assert not result.is_error
    (record,) = _records(invocation_log)
    assert record["properties"]["ToolName"] == "controldesk_app_get_logs"
    assert record["properties"]["OutcomeCode"] == "OK"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_malformed_tool_request_is_logged_before_validation(mode, invocation_log):
    from mcp.shared.exceptions import MCPError
    from mcp_types import CallToolResult, Request

    server = _server()
    async with Client(server, mode=mode) as client:
        with pytest.raises(MCPError):
            await client.session.send_request(Request(method="tools/call", params={"arguments": {}}), CallToolResult)

    (record,) = _records(invocation_log)
    assert record["properties"]["ToolName"] == "<invalid>"
    assert record["properties"]["OutcomeCode"] in {"INVALID_REQUEST", "PROTOCOL_-32602"}


@pytest.mark.asyncio
async def test_stdio_keeps_invocation_logs_off_the_protocol_stream():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    environment = dict(os.environ)
    environment.pop("CONTROLDESK_VERSION", None)
    environment["LOG_LEVEL"] = "ERROR"
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "controldesk_mcp.main"],
        cwd=os.getcwd(),
        env=environment,
    )
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr:
        async with stdio_client(server, errlog=stderr) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("controldesk_app_get_logs", {})
        stderr.seek(0)
        records = [json.loads(line) for line in stderr]

    assert not result.is_error
    invocation = [record for record in records if record.get("eventId", {}).get("name") == "ToolInvocationCompleted"]
    assert len(invocation) == 1
    assert invocation[0]["properties"]["ToolName"] == "controldesk_app_get_logs"
    assert invocation[0]["properties"]["OutcomeCode"] == "OK"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_invalid_trace_context_starts_a_new_root(mode, invocation_log):
    server = _server()

    @server.tool(name="trace_check")
    async def trace_check() -> str:
        return "ok"

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("trace_check", {}, meta={"traceparent": "not-a-valid-traceparent"})

    assert not result.is_error
    (record,) = _records(invocation_log)
    assert int(record["traceId"], 16) != 0
    assert int(record["spanId"], 16) != 0
    assert "parentSpanId" not in record
    assert "not-a-valid-traceparent" not in invocation_log.getvalue()


@pytest.mark.asyncio
async def test_existing_tracer_span_is_used_for_the_invocation(invocation_log, monkeypatch):
    from opentelemetry import context as otel_context

    from controldesk_mcp.server import observability

    class Tracer:
        @contextmanager
        def start_as_current_span(self, _name, **_kwargs):
            parent = trace.get_current_span().get_span_context()
            context = trace.SpanContext(
                trace_id=parent.trace_id,
                span_id=0x1234567890ABCDEF,
                is_remote=False,
                trace_flags=parent.trace_flags,
                trace_state=parent.trace_state,
            )
            token = otel_context.attach(trace.set_span_in_context(trace.NonRecordingSpan(context)))
            try:
                yield trace.get_current_span()
            finally:
                otel_context.detach(token)

    monkeypatch.setattr(observability, "_tracer", Tracer())
    server = _server()

    @server.tool(name="trace_check")
    async def trace_check() -> str:
        return f"{trace.get_current_span().get_span_context().span_id:016x}"

    parent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    async with Client(server, mode="legacy") as client:
        result = await client.call_tool("trace_check", {}, meta={"traceparent": parent})

    (record,) = _records(invocation_log)
    assert record["spanId"] == result.content[0].text == "1234567890abcdef"
    assert record["parentSpanId"] == "00f067aa0ba902b7"


@pytest.mark.asyncio
async def test_hash_failure_is_reported_without_changing_the_result(invocation_log, monkeypatch):
    from controldesk_mcp.server import observability

    monkeypatch.setattr(observability, "_input_hash", lambda _arguments: (None, "UNAVAILABLE"))
    server = _server()

    @server.tool(name="test_run")
    async def test_run() -> str:
        return "ok"

    async with Client(server, mode="legacy") as client:
        result = await client.call_tool("test_run", {})

    assert not result.is_error
    (record,) = _records(invocation_log)
    assert record["properties"]["InputHash"] is None
    assert record["properties"]["InputHashStatus"] == "UNAVAILABLE"


@pytest.mark.asyncio
async def test_input_required_is_not_counted_as_a_completed_success(invocation_log):
    from mcp_types import InputRequiredResult

    server = _server()

    @server.tool(name="ask")
    async def ask() -> InputRequiredResult:
        return InputRequiredResult(requestState="opaque")

    async with Client(server, mode="2026-07-28") as client:
        result = await client.session.call_tool("ask", {}, allow_input_required=True)

    assert isinstance(result, InputRequiredResult)
    (record,) = _records(invocation_log)
    assert record["properties"]["OutcomeCode"] == "INPUT_REQUIRED"


class _FakeHistogram:
    def __init__(self, error: Exception | None = None) -> None:
        self.records: list[tuple[float, dict[str, str]]] = []
        self._error = error

    def record(self, amount: float, attributes: dict[str, str]) -> None:
        if self._error is not None:
            raise self._error
        self.records.append((amount, dict(attributes)))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_invocation_duration_metric_follows_mcp_semantic_conventions(mode, invocation_log, monkeypatch):
    from mcp.shared.exceptions import MCPError

    from controldesk_mcp.server import observability

    histogram = _FakeHistogram()
    monkeypatch.setattr(observability, "_duration", histogram)
    server = _server()
    started = asyncio.Event()

    @server.tool(name="test_run")
    async def test_run(params: _Input) -> str | ErrorEnvelope:
        if params.value == 2:
            return ErrorEnvelope(error_code="TEST_FAILURE", category="PRECONDITION", message=params.secret)
        return "ok"

    @server.tool(name="wait")
    async def wait() -> str:
        started.set()
        await asyncio.Event().wait()
        return "unreachable"

    secret = "sensitive-value-123"
    async with Client(server, mode=mode) as client:
        await client.call_tool("test_run", {"params": {"value": 1, "secret": secret}})
        await client.call_tool("test_run", {"params": {"value": 2, "secret": secret}})
        with pytest.raises(MCPError):
            await client.call_tool(secret, {})
        task = asyncio.create_task(client.call_tool("wait", {}))
        await asyncio.wait_for(started.wait(), timeout=3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    common = {"mcp.method.name": "tools/call", "gen_ai.operation.name": "execute_tool"}
    assert [attributes for _amount, attributes in histogram.records] == [
        {**common, "gen_ai.tool.name": "test_run"},
        {
            **common,
            "gen_ai.tool.name": "test_run",
            "error.type": "tool_error",
            "controldesk.error.code": "TEST_FAILURE",
        },
        {**common, "gen_ai.tool.name": "<unknown>", "error.type": "-32602", "rpc.status_code": "-32602"},
        {**common, "gen_ai.tool.name": "wait", "error.type": "CANCELLED"},
    ]
    durations_ms = [record["properties"]["DurationMs"] for record in _records(invocation_log)]
    for (amount, _attributes), duration_ms in zip(histogram.records, durations_ms, strict=True):
        assert amount == pytest.approx(duration_ms / 1000, abs=1e-6)
    assert secret not in repr(histogram.records)


@pytest.mark.asyncio
async def test_metric_recording_failure_does_not_change_the_result(invocation_log, monkeypatch):
    from controldesk_mcp.server import observability

    monkeypatch.setattr(observability, "_duration", _FakeHistogram(RuntimeError("exporter down")))
    server = _server()

    @server.tool(name="test_run")
    async def test_run() -> str:
        return "ok"

    async with Client(server, mode="legacy") as client:
        result = await client.call_tool("test_run", {})

    assert not result.is_error
    (record,) = _records(invocation_log)
    assert record["properties"]["OutcomeCode"] == "OK"


@pytest.mark.asyncio
async def test_sdk_log_filter_does_not_hide_uninstrumented_servers(invocation_log, caplog):
    from mcp.server import MCPServer as SDKServer

    _server()
    server = SDKServer(name="uninstrumented-test")
    caplog.set_level(logging.ERROR, logger="mcp.server.mcpserver.server")

    @server.tool(name="failure")
    async def failure() -> str:
        raise RuntimeError("unmonitored-probe")

    async with Client(server, mode="legacy") as client:
        result = await client.call_tool("failure", {})

    assert result.is_error
    assert "unmonitored-probe" in caplog.text
    assert _records(invocation_log) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_cancellation_records_the_outcome(mode, invocation_log):
    server = _server()
    started = asyncio.Event()
    stopped = asyncio.Event()

    @server.tool(name="wait")
    async def wait() -> str:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()
        return "unreachable"

    async with Client(server, mode=mode) as client:
        task = asyncio.create_task(client.call_tool("wait", {}))
        await asyncio.wait_for(started.wait(), timeout=3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(stopped.wait(), timeout=3)

    (record,) = _records(invocation_log)
    assert record["properties"]["OutcomeCode"] == "CANCELLED"


@pytest.mark.asyncio
@pytest.mark.parametrize("service", ["platform", "variable"])
async def test_unexpected_service_errors_omit_exception_text_from_envelope(service, monkeypatch):
    from controldesk_mcp import com_bridge
    from controldesk_mcp.models.platform import PlatformRenameInput
    from controldesk_mcp.models.variable import VariableFindInput
    from controldesk_mcp.services import platform_service, variable_service

    secret = "private-backend-detail sensitive-name"
    monkeypatch.setattr(com_bridge, "dispatch", AsyncMock(side_effect=KeyError(secret)))

    if service == "platform":
        result = await platform_service.rename_platform(
            PlatformRenameInput(platform_name="sensitive-name", new_name="sensitive-new")
        )
    else:
        result = await variable_service.find_variable(VariableFindInput(identifier="sensitive-name"))

    assert isinstance(result, ErrorEnvelope)
    assert result.error_code == "BRIDGE_UNKNOWN"
    assert result.retryable is False
    assert "KeyError" in result.message
    assert "sensitive" not in result.model_dump_json()
    assert "private-backend-detail" not in result.model_dump_json()
