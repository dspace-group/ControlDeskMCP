"""Offline tests for the main recorder COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.recorder_com import (
    add_signal,
    configure_main_recorder,
    export_recorder,
    get_config,
    get_state,
    import_signals,
    invoke_trigger,
    list_signals,
    remove_signal,
    start_recorder,
    stop_recorder,
)
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeError

_DECLARATION_TARGETS = {
    "start": ("controldesk_recorder_main_start", "default"),
    "stop": ("controldesk_recorder_main_stop", "default"),
    "trigger": ("controldesk_recorder_main_manage", "invoke_trigger"),
}


def _assert_error_is_declared(tool_name: str, action: str, error_code: str) -> None:
    from controldesk_mcp.models.error_catalogue import ERROR_CODE_GROUPS
    from controldesk_mcp.tools.recorder.error_codes import RECORDER_ERROR_DECLARATIONS

    declaration = RECORDER_ERROR_DECLARATIONS[tool_name]
    action_declaration = declaration.actions[action]
    declared_codes = set(action_declaration.codes)
    for group in (*declaration.groups, *action_declaration.groups):
        declared_codes.update(ERROR_CODE_GROUPS[group])
    assert error_code in declared_codes, f"{error_code} is not declared for {tool_name} action {action}"


def _app_with_signals(signals: list[object]) -> SimpleNamespace:
    collection = SimpleNamespace(Count=len(signals), Item=signals.__getitem__)
    recorder = SimpleNamespace(Signals=collection)
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))


def _app_with_recorder(recorder: object) -> SimpleNamespace:
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))


_CONFIG_PROPERTIES = {
    "BaseFileName": "configured.mf4",
    "AutomaticNamingEnabled": True,
    "AutomaticNamingStartIndex": 4,
    "AutomaticNamingMinimumDigits": 3,
    "AddToExperimentEnabled": True,
    "OpenInMeasurementDataPoolEnabled": False,
    "WriteToFileEnabled": True,
    "AutomaticSignalConfigurationEnabled": False,
    "Description": "bench run",
}


def _recorder() -> SimpleNamespace:
    return SimpleNamespace(
        **_CONFIG_PROPERTIES,
        State=1,
        LastRecordedFiles=(),
        Signals=SimpleNamespace(Insert=MagicMock(), Remove=MagicMock()),
        Start=MagicMock(),
        Stop=MagicMock(),
        InvokeTrigger=MagicMock(),
        Export=MagicMock(),
        ImportSignals=MagicMock(),
    )


def _configure_recorder(app: SimpleNamespace) -> None:
    configure_main_recorder(
        app,
        base_filename="configured.mf4",
        automatic_naming_enabled=False,
        automatic_naming_start_index=1,
        automatic_naming_minimum_digits=3,
        add_to_experiment_enabled=False,
        open_in_data_pool_enabled=False,
        write_to_file_enabled=True,
        automatic_signal_configuration_enabled=True,
        description="",
    )


def _signal() -> SimpleNamespace:
    return SimpleNamespace(
        Identifier=SimpleNamespace(Path="Platform(10ms)://Folder/Signal"),
        VariableName="Signal",
        PlatformName="Platform",
        RasterName="10ms",
        Active=False,
        RecordingEnabled=False,
    )


def test_list_signals_uses_the_documented_connection_path() -> None:
    result = list_signals(_app_with_signals([_signal()]))

    assert result == {
        "total_count": 1,
        "signals": [
            {
                "connection_path": "Platform(10ms)://Folder/Signal",
                "variable_name": "Signal",
                "platform_name": "Platform",
                "raster_name": "10ms",
                "active": False,
                "recording_enabled": False,
            }
        ],
    }


@pytest.mark.parametrize("member", ["PlatformName", "Active", "RecordingEnabled"])
def test_list_signals_does_not_guess_missing_properties(member: str) -> None:
    signal = _signal()
    delattr(signal, member)

    with pytest.raises(BridgeError) as caught:
        list_signals(_app_with_signals([signal]))

    assert caught.value.com_interface == "IXaMeasurementSignal"
    assert caught.value.com_method == member


def test_list_signals_preserves_path_com_error() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    identifier = MagicMock()
    setattr(type(identifier), "Path", PropertyMock(side_effect=error))
    signal = _signal()
    signal.Identifier = identifier

    with pytest.raises(BridgeError) as caught:
        list_signals(_app_with_signals([signal]))

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaVariableIdentifier"
    assert caught.value.com_method == "Path"


def test_list_signals_does_not_fabricate_an_unavailable_item() -> None:
    with pytest.raises(BridgeError, match="Signal at index 0 is unavailable"):
        list_signals(_app_with_signals([None]))


@pytest.mark.parametrize("recorded_files", [(), ("first.mf4", "second.mf4")])
def test_state_reports_last_recorded_files_not_configured_filename(recorded_files: tuple[str, ...]) -> None:
    recorder = SimpleNamespace(
        State=0,
        BaseFileName="configured.mf4",
        LastRecordedFiles=recorded_files,
    )
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))

    result = get_state(app)

    assert result["state"] == "Idling"
    assert result["is_running"] is False
    assert result["last_recorded_files"] == list(recorded_files)


def test_state_preserves_last_recorded_files_com_error() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    recorder = MagicMock(State=0, BaseFileName="configured.mf4")
    setattr(type(recorder), "LastRecordedFiles", PropertyMock(side_effect=error))
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))

    with pytest.raises(BridgeError) as caught:
        get_state(app)

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaMainRecorder"
    assert caught.value.com_method == "LastRecordedFiles"


@pytest.mark.parametrize("recorded_files", [None, "not-an-array.mf4", [None], 42])
def test_state_rejects_invalid_recorded_files_collection(recorded_files: object) -> None:
    recorder = SimpleNamespace(State=0, LastRecordedFiles=recorded_files)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))

    with pytest.raises(BridgeError, match="invalid LastRecordedFiles collection"):
        get_state(app)


@pytest.mark.parametrize("raw", [3, "Paused", None, 0.5, True, False])
def test_unknown_recorder_state_is_not_reported_as_idle(raw: object) -> None:
    recorder = SimpleNamespace(State=raw, LastRecordedFiles=())
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))

    with pytest.raises(BridgeError) as caught:
        get_state(app)

    assert caught.value.error_code == "RECORDER_STATE_UNKNOWN"


@pytest.mark.parametrize(
    ("raw", "state", "is_running"),
    [(0, "Idling", False), ("1", "WaitingForTrigger", False), (2, "Running", True), ("Running", "Running", True)],
)
def test_known_recorder_states(raw: object, state: str, is_running: bool) -> None:
    recorder = SimpleNamespace(State=raw, LastRecordedFiles=())
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))

    result = get_state(app)

    assert result["state"] == state
    assert result["is_running"] is is_running


@pytest.mark.parametrize(
    ("with_trigger", "raw_state", "expected_state"),
    [(True, 1, "WaitingForTrigger"), (True, 2, "Running"), (False, 2, "Running")],
)
def test_start_reports_observed_state(with_trigger: bool, raw_state: int, expected_state: str) -> None:
    recorder = SimpleNamespace(Start=MagicMock(), BaseFileName="configured.mf4", State=0)
    recorder.Start.side_effect = lambda *_args: setattr(recorder, "State", raw_state)

    result = start_recorder(_app_with_recorder(recorder), with_trigger, False)

    recorder.Start.assert_called_once_with(with_trigger, False)
    assert result["started"] is True
    assert result["base_filename"] == "configured.mf4"
    assert result["state"] == expected_state
    assert result["warnings"] == []


@pytest.mark.parametrize(("member", "field"), [("BaseFileName", "base_filename"), ("State", "state")])
def test_start_preserves_success_when_metadata_read_fails(member: str, field: str) -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    recorder = MagicMock(spec_set=["Start", "BaseFileName", "State"])
    recorder.BaseFileName = "configured.mf4"
    recorder.State = 0
    setattr(type(recorder), member, PropertyMock(side_effect=[0, error] if member == "State" else error))

    result = start_recorder(_app_with_recorder(recorder), False, False)

    recorder.Start.assert_called_once_with(False, False)
    assert result["started"] is True
    assert result[field] is None
    assert any(f"IXaMainRecorder.{member}" in warning for warning in result["warnings"])
    assert any("COM_TYPE_LIBRARY_UNAVAILABLE" in warning for warning in result["warnings"])
    assert any("do not retry" in warning.lower() for warning in result["warnings"])


def test_start_preserves_success_when_state_is_unknown() -> None:
    recorder = SimpleNamespace(Start=MagicMock(), BaseFileName="configured.mf4", State=0)
    recorder.Start.side_effect = lambda *_args: setattr(recorder, "State", 3)

    result = start_recorder(_app_with_recorder(recorder), True, False)

    recorder.Start.assert_called_once_with(True, False)
    assert result["started"] is True
    assert result["state"] is None
    assert any("RECORDER_STATE_UNKNOWN" in warning for warning in result["warnings"])


@pytest.mark.parametrize(
    ("raw_state", "attributed"),
    [(2, True), (1, False)],
    ids=["running", "waiting_for_trigger"],
)
def test_stop_attributes_files_only_when_recording_was_running(raw_state: int, attributed: bool) -> None:
    recorder = SimpleNamespace(
        State=raw_state, BaseFileName="configured.mf4", LastRecordedFiles=("previous.mf4",), ElapsedTime=6.6
    )

    def stop() -> None:
        recorder.LastRecordedFiles = ("recent.mf4",)

    recorder.Stop = MagicMock(side_effect=stop)

    result = stop_recorder(_app_with_recorder(recorder))

    recorder.Stop.assert_called_once_with()
    assert result["stopped"] is True
    assert result["output_files"] == (["recent.mf4"] if attributed else None)
    assert result["last_recorded_files"] == ["recent.mf4"]
    assert result["elapsed_time_s"] == 6.6
    assert any("not necessarily" in warning.lower() for warning in result["warnings"]) is not attributed


@pytest.mark.parametrize(("elapsed", "expected"), [(-1.0, None), (0, 0.0), (17.4015, 17.4015)])
def test_get_state_reports_elapsed_time_and_treats_negative_as_not_acquired(
    elapsed: float, expected: float | None
) -> None:
    recorder = SimpleNamespace(State=0, LastRecordedFiles=(), ElapsedTime=elapsed)

    result = get_state(_app_with_recorder(recorder))

    assert result["elapsed_time_s"] == expected
    assert result["warnings"] == []


def test_get_state_survives_unreadable_elapsed_time() -> None:
    recorder = MagicMock(spec_set=["State", "LastRecordedFiles", "ElapsedTime"])
    recorder.State = 0
    recorder.LastRecordedFiles = ()
    setattr(type(recorder), "ElapsedTime", PropertyMock(side_effect=Exception(-2147312566, "Type library")))

    result = get_state(_app_with_recorder(recorder))

    assert result["state"] == "Idling"
    assert result["elapsed_time_s"] is None
    assert any("ElapsedTime" in warning for warning in result["warnings"])


def test_stop_preserves_success_when_recent_files_cannot_be_read() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    recorder = MagicMock(spec_set=["Stop", "State", "BaseFileName", "LastRecordedFiles"])
    recorder.State = 2
    recorder.BaseFileName = "configured.mf4"
    setattr(type(recorder), "LastRecordedFiles", PropertyMock(side_effect=error))

    result = stop_recorder(_app_with_recorder(recorder))

    recorder.Stop.assert_called_once_with()
    assert result["stopped"] is True
    assert result["output_files"] is None
    assert result["last_recorded_files"] is None
    assert any("IXaMainRecorder.LastRecordedFiles" in warning for warning in result["warnings"])
    assert any("COM_TYPE_LIBRARY_UNAVAILABLE" in warning for warning in result["warnings"])
    assert any("do not retry" in warning.lower() for warning in result["warnings"])


@pytest.mark.parametrize("operation", ["start", "configure", "add", "remove", "export", "import"])
def test_recorder_failure_does_not_echo_exception_text(operation: str) -> None:
    secret = RuntimeError(r"secret C:\Users\someone\value=42")
    recorder = _recorder()
    recorder.State = 0
    recorder.Start.side_effect = secret
    recorder.Signals.Insert.side_effect = secret
    recorder.Signals.Remove.side_effect = secret
    recorder.Export.side_effect = secret
    recorder.ImportSignals.side_effect = secret
    app = _app_with_recorder(recorder)
    app.MeasurementDataManagement.MeasurementConfiguration = SimpleNamespace(
        Signals=SimpleNamespace(Contains=lambda _path: True, Item=lambda _path: _signal())
    )

    class _RejectingRecorder:
        locals().update(_CONFIG_PROPERTIES)

        def __setattr__(self, name: str, value: object) -> None:
            raise secret

    actions = {
        "start": lambda: start_recorder(app, False, False),
        "configure": lambda: _configure_recorder(_app_with_recorder(_RejectingRecorder())),
        "add": lambda: add_signal(app, "P(10ms)://S"),
        "remove": lambda: remove_signal(app, "P(10ms)://S"),
        "export": lambda: export_recorder(app, r"C:\out.rec", False),
        "import": lambda: import_signals(app, r"C:\in.rec"),
    }

    with pytest.raises(BridgeError) as caught:
        actions[operation]()

    assert "secret" not in str(caught.value)
    assert "RuntimeError" in str(caught.value)
    assert caught.value.retryable is False


@pytest.mark.parametrize("operation", ["start", "stop"])
def test_failed_recorder_mutation_is_not_retried(operation: str) -> None:
    action = MagicMock(side_effect=RuntimeError("COM call failed"))
    recorder = SimpleNamespace(Start=action, Stop=action, State=0 if operation == "start" else 2)

    with pytest.raises(BridgeError) as caught:
        if operation == "start":
            start_recorder(_app_with_recorder(recorder), False, False)
        else:
            stop_recorder(_app_with_recorder(recorder))

    action.assert_called_once()
    assert caught.value.retryable is False
    if operation == "start":
        assert caught.value.error_code == "RECORDER_START_REFUSED"
    else:
        assert "may have taken effect" in caught.value.recovery_hint


@pytest.mark.parametrize("operation", ["start", "stop", "trigger", "add", "remove", "export", "import"])
def test_recorder_operation_uses_current_experiment_after_switch(operation: str) -> None:
    previous = _recorder()
    current = _recorder()
    if operation == "start":
        current.State = 0
    app = _app_with_recorder(previous)
    measurement_signal = object()
    app.MeasurementDataManagement.MeasurementConfiguration = SimpleNamespace(
        Signals=SimpleNamespace(Contains=lambda _path: True, Item=lambda _path: measurement_signal)
    )
    _configure_recorder(app)
    app.MeasurementDataManagement.MainRecorder = current

    actions = {
        "start": (lambda: start_recorder(app, False, False), previous.Start, current.Start),
        "stop": (lambda: stop_recorder(app), previous.Stop, current.Stop),
        "trigger": (lambda: invoke_trigger(app), previous.InvokeTrigger, current.InvokeTrigger),
        "add": (lambda: add_signal(app, "signal"), previous.Signals.Insert, current.Signals.Insert),
        "remove": (lambda: remove_signal(app, "signal"), previous.Signals.Remove, current.Signals.Remove),
        "export": (lambda: export_recorder(app, "recorder.xml", False), previous.Export, current.Export),
        "import": (lambda: import_signals(app, "recorder.xml"), previous.ImportSignals, current.ImportSignals),
    }
    action, previous_method, current_method = actions[operation]

    action()

    previous_method.assert_not_called()
    current_method.assert_called_once()


@pytest.mark.parametrize("operation", ["start", "stop"])
def test_recorder_operation_fails_when_current_experiment_has_no_recorder(
    operation: str,
) -> None:
    previous = _recorder()
    app = _app_with_recorder(previous)
    _configure_recorder(app)
    app.MeasurementDataManagement.MainRecorder = None

    with pytest.raises(BridgeError, match="Main recorder is unavailable"):
        if operation == "start":
            start_recorder(app, False, False)
        else:
            stop_recorder(app)

    previous.Start.assert_not_called()
    previous.Stop.assert_not_called()


@pytest.mark.parametrize(
    "call",
    [get_state, list_signals, lambda app: start_recorder(app, False, False)],
    ids=["get_state", "list_signals", "start"],
)
@pytest.mark.parametrize(
    ("project", "expected_code"),
    [(None, "BRIDGE_NO_PROJECT"), (object(), "BRIDGE_NO_EXPERIMENT")],
    ids=["no_project", "no_experiment"],
)
def test_missing_recorder_reports_missing_project_or_experiment(call, project, expected_code) -> None:
    app = SimpleNamespace(
        ActiveProject=project,
        ActiveExperiment=None,
        MeasurementDataManagement=SimpleNamespace(MainRecorder=None),
    )

    with pytest.raises(BridgeError) as excinfo:
        call(app)

    assert excinfo.value.error_code == expected_code
    assert excinfo.value.retryable is False


@pytest.mark.parametrize("operation", ["start", "stop"])
def test_recorder_operation_preserves_current_recorder_lookup_failure(operation: str) -> None:
    previous = _recorder()
    app = _app_with_recorder(previous)
    _configure_recorder(app)
    error = Exception(-2147312566, "Type library cannot be loaded")
    manager = MagicMock(spec_set=["MainRecorder"])
    setattr(type(manager), "MainRecorder", PropertyMock(side_effect=error))
    app.MeasurementDataManagement = manager

    with pytest.raises(BridgeError) as caught:
        if operation == "start":
            start_recorder(app, False, False)
        else:
            stop_recorder(app)

    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    tool_name, action = _DECLARATION_TARGETS[operation]
    _assert_error_is_declared(tool_name, action, caught.value.error_code)
    assert caught.value.com_interface == "IXaMeasurementDataManagement"
    assert caught.value.com_method == "MainRecorder"
    previous.Start.assert_not_called()
    previous.Stop.assert_not_called()


@pytest.mark.parametrize(
    ("operation", "state", "error_code"),
    [
        ("start", 1, "RECORDER_ALREADY_STARTED"),
        ("start", 2, "RECORDER_ALREADY_STARTED"),
        ("stop", 0, "RECORDER_NOT_STARTED"),
        ("trigger", 0, "RECORDER_NOT_WAITING_FOR_TRIGGER"),
        ("trigger", 2, "RECORDER_NOT_WAITING_FOR_TRIGGER"),
    ],
)
def test_recorder_lifecycle_rejects_incompatible_state(operation: str, state: int, error_code: str) -> None:
    recorder = _recorder()
    recorder.State = state
    app = _app_with_recorder(recorder)
    actions = {
        "start": (lambda: start_recorder(app, False, False), recorder.Start),
        "stop": (lambda: stop_recorder(app), recorder.Stop),
        "trigger": (lambda: invoke_trigger(app), recorder.InvokeTrigger),
    }
    action, method = actions[operation]

    with pytest.raises(BridgeError) as caught:
        action()

    assert caught.value.error_code == error_code
    tool_name, action_name = _DECLARATION_TARGETS[operation]
    _assert_error_is_declared(tool_name, action_name, caught.value.error_code)
    assert caught.value.retryable is False
    method.assert_not_called()


@pytest.mark.parametrize("operation", ["start", "stop", "trigger"])
@pytest.mark.parametrize("state", [None, 3, True])
def test_recorder_lifecycle_rejects_unknown_state(operation: str, state: object) -> None:
    recorder = _recorder()
    recorder.State = state
    app = _app_with_recorder(recorder)
    actions = {
        "start": (lambda: start_recorder(app, False, False), recorder.Start),
        "stop": (lambda: stop_recorder(app), recorder.Stop),
        "trigger": (lambda: invoke_trigger(app), recorder.InvokeTrigger),
    }
    action, method = actions[operation]

    with pytest.raises(BridgeError) as caught:
        action()

    assert caught.value.error_code == "RECORDER_STATE_UNKNOWN"
    tool_name, action_name = _DECLARATION_TARGETS[operation]
    _assert_error_is_declared(tool_name, action_name, caught.value.error_code)
    method.assert_not_called()


@pytest.mark.parametrize("operation", ["start", "stop", "trigger"])
def test_recorder_lifecycle_does_not_mutate_when_state_read_fails(operation: str) -> None:
    recorder = MagicMock(spec_set=["State", "Start", "Stop", "InvokeTrigger"])
    error = Exception(-2147312566, "Type library cannot be loaded")
    setattr(type(recorder), "State", PropertyMock(side_effect=error))
    app = _app_with_recorder(recorder)
    actions = {
        "start": (lambda: start_recorder(app, False, False), recorder.Start),
        "stop": (lambda: stop_recorder(app), recorder.Stop),
        "trigger": (lambda: invoke_trigger(app), recorder.InvokeTrigger),
    }
    action, method = actions[operation]

    with pytest.raises(BridgeError) as caught:
        action()

    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    assert caught.value.com_interface == "IXaMainRecorder"
    assert caught.value.com_method == "State"
    method.assert_not_called()


@pytest.mark.parametrize(("operation", "state"), [("start", 0), ("stop", 1), ("trigger", 1)])
def test_recorder_lifecycle_never_retries_a_failed_mutation(operation: str, state: int) -> None:
    recorder = _recorder()
    recorder.State = state
    app = _app_with_recorder(recorder)
    actions = {
        "start": (lambda: start_recorder(app, False, False), recorder.Start),
        "stop": (lambda: stop_recorder(app), recorder.Stop),
        "trigger": (lambda: invoke_trigger(app), recorder.InvokeTrigger),
    }
    action, method = actions[operation]

    def fail(*_args: object) -> None:
        recorder.State = 1  # the request may have reached ControlDesk before the connection dropped
        raise BridgeConnectionError("Connection lost after request")

    method.side_effect = fail

    with pytest.raises(BridgeError) as caught:
        action()

    assert caught.value.error_code == "RECORDER_OPERATION_OUTCOME_UNKNOWN"
    tool_name, action_name = _DECLARATION_TARGETS[operation]
    _assert_error_is_declared(tool_name, action_name, caught.value.error_code)
    assert caught.value.retryable is False
    assert "may have" in caught.value.recovery_hint
    method.assert_called_once()


def test_start_refusal_is_definite_when_recorder_stays_idling() -> None:
    recorder = _recorder()
    recorder.State = 0
    recorder.Start.side_effect = Exception(
        -2147352567,
        "Exception occurred.",
        (
            0,
            "ControlDesk",
            "The files already exist. Use the OverwriteExisting option to overwrite these files.",
            None,
            0,
            0,
        ),
        None,
    )

    with pytest.raises(BridgeError) as caught:
        start_recorder(_app_with_recorder(recorder), False, False)

    assert caught.value.error_code == "RECORDER_START_REFUSED"
    _assert_error_is_declared(*_DECLARATION_TARGETS["start"], caught.value.error_code)
    assert caught.value.retryable is False
    assert "already exist" in str(caught.value)
    assert "overwrite_existing=True" in caught.value.recovery_hint
    # ControlDesk refuses even with automatic naming on when the numbered file already exists.
    assert "automatic_naming_start_index" in caught.value.recovery_hint
    assert "enable automatic naming" not in caught.value.recovery_hint
    assert caught.value.com_method == "Start"
    recorder.Start.assert_called_once_with(False, False)


def test_start_failure_stays_unknown_when_state_cannot_be_read() -> None:
    recorder = MagicMock(spec_set=["State", "Start"])
    setattr(type(recorder), "State", PropertyMock(side_effect=[0, Exception(-2147312566, "Type library")]))
    recorder.Start.side_effect = BridgeConnectionError("Connection lost after request")

    with pytest.raises(BridgeError) as caught:
        start_recorder(_app_with_recorder(recorder), False, False)

    assert caught.value.error_code == "RECORDER_OPERATION_OUTCOME_UNKNOWN"
    _assert_error_is_declared(*_DECLARATION_TARGETS["start"], caught.value.error_code)
    assert caught.value.retryable is False


@pytest.mark.parametrize("post_state", [3, Exception(-2147312566, "Type library cannot be loaded")])
def test_trigger_preserves_success_when_post_state_is_unavailable(post_state: object) -> None:
    recorder = MagicMock(spec_set=["State", "InvokeTrigger"])
    setattr(type(recorder), "State", PropertyMock(side_effect=[1, post_state]))

    result = invoke_trigger(_app_with_recorder(recorder))

    recorder.InvokeTrigger.assert_called_once_with()
    assert result["triggered"] is True
    assert result["state"] is None
    assert any("do not retry" in warning.lower() for warning in result["warnings"])


def test_get_config_reads_every_configurable_recorder_setting() -> None:
    recorder = _recorder()
    recorder.AutomaticNamingStartIndex = 4.0

    result = get_config(_app_with_recorder(recorder))

    assert {key: value for key, value in result.items() if key != "timestamp_utc"} == {
        "base_filename": "configured.mf4",
        "automatic_naming_enabled": True,
        "automatic_naming_start_index": 4,
        "automatic_naming_minimum_digits": 3,
        "add_to_experiment_enabled": True,
        "open_in_data_pool_enabled": False,
        "write_to_file_enabled": True,
        "automatic_signal_configuration_enabled": False,
        "description": "bench run",
    }


@pytest.mark.parametrize(("member", "value"), [("AutomaticNamingEnabled", 1), ("AutomaticNamingStartIndex", True)])
def test_get_config_rejects_invalid_property_types(member: str, value: object) -> None:
    recorder = _recorder()
    setattr(recorder, member, value)

    with pytest.raises(BridgeError) as caught:
        get_config(_app_with_recorder(recorder))

    assert caught.value.com_method == member


def test_configure_returns_previous_settings_for_restore() -> None:
    recorder = _recorder()

    result = configure_main_recorder(
        _app_with_recorder(recorder),
        base_filename="new.mf4",
        automatic_naming_enabled=False,
        automatic_naming_start_index=1,
        automatic_naming_minimum_digits=2,
        add_to_experiment_enabled=False,
        open_in_data_pool_enabled=True,
        write_to_file_enabled=True,
        automatic_signal_configuration_enabled=True,
        description="",
    )

    assert result["previous"]["base_filename"] == "configured.mf4"
    assert result["previous"]["automatic_naming_start_index"] == 4
    assert result["previous"]["description"] == "bench run"
    assert result["automatic_naming_start_index"] == 1
    assert recorder.BaseFileName == "new.mf4"
    assert recorder.AutomaticNamingMinimumDigits == 2


def test_configure_writes_nothing_when_current_settings_cannot_be_read() -> None:
    recorder = MagicMock(spec_set=list(_CONFIG_PROPERTIES))
    setattr(type(recorder), "BaseFileName", PropertyMock(side_effect=RuntimeError("busy")))
    writes = PropertyMock()
    setattr(type(recorder), "Description", writes)

    with pytest.raises(BridgeError) as caught:
        _configure_recorder(_app_with_recorder(recorder))

    assert caught.value.com_method == "BaseFileName"
    writes.assert_not_called()


def test_configure_write_failure_reports_unknown_outcome() -> None:
    recorder = _recorder()
    app = _app_with_recorder(recorder)

    class _PartlyWritable(SimpleNamespace):
        def __setattr__(self, name: str, value: object) -> None:
            if name == "WriteToFileEnabled":
                raise RuntimeError("rejected")
            super().__setattr__(name, value)

    app.MeasurementDataManagement.MainRecorder = _PartlyWritable(**vars(recorder))

    with pytest.raises(BridgeError) as caught:
        _configure_recorder(app)

    assert caught.value.error_code == "RECORDER_CONFIGURE_OUTCOME_UNKNOWN"
    _assert_error_is_declared("controldesk_recorder_main_manage", "configure", caught.value.error_code)
    assert caught.value.retryable is False
    assert caught.value.com_method == "WriteToFileEnabled"
    assert "get_config" in caught.value.recovery_hint
