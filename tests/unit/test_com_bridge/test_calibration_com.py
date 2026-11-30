"""Unit tests for controldesk_mcp/com_bridge/domains/calibration_com.py.

All tests mock the COM app object — no ControlDesk required.
"""

from __future__ import annotations

from unittest.mock import MagicMock, PropertyMock, patch

import pytest

import controldesk_mcp.com_bridge.domains.calibration_com as cal_com
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError

# ── Fixtures ──────────────────────────────────────────────────────────────────


def _make_app(platform_states: tuple[object, ...] = ()) -> MagicMock:
    """Return a minimal mock ControlDesk COM app."""
    app = MagicMock()
    # CalibrationManagement (and ProposedCalibration hangs off it)
    mgmt = MagicMock()
    mgmt.StartOnlineCalibration.return_value = 0
    mgmt.State = 1
    mgmt.StopOnlineCalibration.side_effect = lambda: setattr(mgmt, "State", 0)
    proposed = mgmt.ProposedCalibration
    proposed.State = 0
    proposed.Start.side_effect = lambda: setattr(proposed, "State", 0)
    proposed.Stop.side_effect = lambda: setattr(proposed, "State", 1)
    app.CalibrationManagement = mgmt
    _set_platform_states(app, platform_states)
    return app


def _set_platform_states(app: MagicMock, states: tuple[object, ...]) -> None:
    platforms = []
    for index, state in enumerate(states):
        platform = MagicMock()
        platform.Name = f"Platform{index}"
        if isinstance(state, Exception):
            type(platform).CalibrationState = PropertyMock(side_effect=state)
        else:
            platform.CalibrationState = state
        platforms.append(platform)
    collection = app.ActiveExperiment.Platforms
    collection.Count = len(platforms)
    collection.Item.side_effect = platforms.__getitem__


# ── calibration_start ─────────────────────────────────────────────────────────


class TestCalibrationStart:
    @pytest.mark.parametrize(
        ("raw_result", "started", "start_result", "has_warning"),
        [
            (0, True, "All", False),
            (1, True, "AtLeastOne", True),
            (2, False, "NoChange", True),
            (99, None, None, True),
            (None, None, None, True),
        ],
    )
    def test_reports_documented_start_result(
        self, raw_result: int | None, started: bool | None, start_result: str | None, has_warning: bool
    ) -> None:
        app = _make_app()
        app.CalibrationManagement.StartOnlineCalibration.return_value = raw_result

        result = cal_com.calibration_start(app)

        assert result["started"] is started
        assert result["start_result"] == start_result
        assert bool(result["warnings"]) is has_warning
        if has_warning:
            assert "state" in " ".join(result["warnings"]).lower()

    def test_returns_started_true(self) -> None:
        app = _make_app()
        result = cal_com.calibration_start(app)
        assert result["started"] is True

    def test_calls_start_online_calibration(self) -> None:
        app = _make_app()
        cal_com.calibration_start(app)
        app.CalibrationManagement.StartOnlineCalibration.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.StartOnlineCalibration.side_effect = Exception(-2147417848, "COM disconnected")
        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_start(app)
        assert caught.value.error_code == "CALIBRATION_OPERATION_OUTCOME_UNKNOWN"
        assert caught.value.hresult == 0x80010108
        assert caught.value.retryable is False
        assert "state" in caught.value.recovery_hint.lower()

    def test_skips_start_when_every_platform_is_started(self) -> None:
        app = _make_app(platform_states=(1, 1))

        result = cal_com.calibration_start(app)

        assert result == {"started": False, "start_result": None, "already_started": True, "warnings": []}
        app.CalibrationManagement.StartOnlineCalibration.assert_not_called()

    @pytest.mark.parametrize(
        ("global_state", "platform_states"),
        [
            (0, (1, 1)),
            (1, ()),
            (1, (1, 0)),
            (1, (1, None)),
            (1, (1, Exception(-2147352567, "Exception occurred"))),
        ],
    )
    def test_attempts_start_unless_every_platform_is_confirmed_started(
        self, global_state: int, platform_states: tuple[object, ...]
    ) -> None:
        app = _make_app(platform_states=platform_states)
        app.CalibrationManagement.State = global_state

        result = cal_com.calibration_start(app)

        assert result["already_started"] is False
        app.CalibrationManagement.StartOnlineCalibration.assert_called_once()

    def test_attempts_start_when_platforms_cannot_be_enumerated(self) -> None:
        app = _make_app()
        type(app.ActiveExperiment.Platforms).Count = PropertyMock(side_effect=Exception(-2147417848, "gone"))

        check = cal_com.calibration_start_check(app)
        cal_com.calibration_start(app)

        assert check == {"calibration_state": "Started", "platforms": None, "already_started": False}
        app.CalibrationManagement.StartOnlineCalibration.assert_called_once()

    @pytest.mark.parametrize("state", [None, 2, Exception(-2147417848, "COM disconnected")])
    def test_unknown_global_state_does_not_start(self, state: object) -> None:
        app = _make_app(platform_states=(1,))
        if isinstance(state, Exception):
            type(app.CalibrationManagement).State = PropertyMock(side_effect=state)
        else:
            app.CalibrationManagement.State = state

        with pytest.raises(BridgeError):
            cal_com.calibration_start(app)

        app.CalibrationManagement.StartOnlineCalibration.assert_not_called()

    def test_check_reports_platform_states(self) -> None:
        app = _make_app(platform_states=(1, 0, Exception(-2147352567, "Exception occurred")))

        check = cal_com.calibration_start_check(app)

        assert check["already_started"] is False
        assert [p["calibration_state"] for p in check["platforms"]] == ["Started", "Stopped", "Unknown"]
        assert check["platforms"][2]["platform_name"] == "Platform2"

    def test_check_does_not_read_platforms_when_globally_stopped(self) -> None:
        app = _make_app(platform_states=(1,))
        app.CalibrationManagement.State = 0

        check = cal_com.calibration_start_check(app)

        assert check == {"calibration_state": "Stopped", "platforms": None, "already_started": False}
        app.ActiveExperiment.Platforms.Item.assert_not_called()


# ── calibration_stop ──────────────────────────────────────────────────────────


class TestCalibrationStop:
    def test_returns_stopped_true(self) -> None:
        app = _make_app()
        result = cal_com.calibration_stop(app)
        assert result["stopped"] is True

    def test_calls_stop_online_calibration(self) -> None:
        app = _make_app()
        cal_com.calibration_stop(app)
        app.CalibrationManagement.StopOnlineCalibration.assert_called_once()

    def test_uses_current_management_ref(self) -> None:
        old_app = _make_app()
        cal_com.calibration_start(old_app)
        current_app = _make_app()
        cal_com.calibration_stop(current_app)
        old_app.CalibrationManagement.StopOnlineCalibration.assert_not_called()
        current_app.CalibrationManagement.StopOnlineCalibration.assert_called_once()

    def test_does_not_repeat_when_already_stopped(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 0
        with pytest.raises(BridgePreconditionError) as caught:
            cal_com.calibration_stop(app)
        assert caught.value.error_code == "CALIBRATION_NOT_RUNNING"
        app.CalibrationManagement.StopOnlineCalibration.assert_not_called()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.StopOnlineCalibration.side_effect = Exception(-2147417848, "COM disconnected")
        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_stop(app)
        assert caught.value.error_code == "CALIBRATION_OPERATION_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert caught.value.hresult == 0x80010108

    @pytest.mark.parametrize("state", [None, "Stopped", True, 2, 0.0])
    def test_unknown_initial_state_does_not_stop(self, state: object) -> None:
        app = _make_app()
        app.CalibrationManagement.State = state
        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_stop(app)
        assert caught.value.error_code == "CALIBRATION_STATE_UNKNOWN"
        app.CalibrationManagement.StopOnlineCalibration.assert_not_called()

    def test_initial_state_read_failure_does_not_stop(self) -> None:
        app = _make_app()
        mgmt = app.CalibrationManagement
        error = Exception(-2147417848, "COM disconnected")
        type(mgmt).State = PropertyMock(side_effect=error)
        with pytest.raises(BridgeError) as caught:
            cal_com.calibration_stop(app)
        assert caught.value.__cause__ is error
        assert caught.value.com_method == "State"
        mgmt.StopOnlineCalibration.assert_not_called()

    @pytest.mark.parametrize("state", [1, None, Exception(-2147417848, "COM disconnected")])
    def test_stop_with_unconfirmed_state_is_not_retryable(self, state: object) -> None:
        app = _make_app()
        mgmt = app.CalibrationManagement
        mgmt.StopOnlineCalibration.side_effect = None
        type(mgmt).State = PropertyMock(side_effect=[1, state])
        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_stop(app)
        assert caught.value.error_code == "CALIBRATION_OPERATION_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        mgmt.StopOnlineCalibration.assert_called_once()


@pytest.mark.parametrize(
    ("action", "method"),
    [
        ("calibration_activate_reference_page", "ActivateReferencePageForSupportingPlatforms"),
        ("calibration_activate_working_page", "ActivateWorkingPageForSupportingPlatforms"),
        ("calibration_refresh_parameters", "RefreshConnectedParameters"),
    ],
)
def test_calibration_operations_use_current_management(action: str, method: str) -> None:
    old_app = _make_app()
    cal_com.calibration_start(old_app)
    current_app = _make_app()

    getattr(cal_com, action)(current_app)

    getattr(old_app.CalibrationManagement, method).assert_not_called()
    getattr(current_app.CalibrationManagement, method).assert_called_once()


# ── calibration_activate_reference_page ───────────────────────────────────────


class TestCalibrationActivateReferencePage:
    def test_returns_activated_true(self) -> None:
        app = _make_app()
        result = cal_com.calibration_activate_reference_page(app)
        assert result["activated"] is True
        assert result["page"] == "ReferencePage"

    def test_calls_activate_reference_page(self) -> None:
        app = _make_app()
        cal_com.calibration_activate_reference_page(app)
        app.CalibrationManagement.ActivateReferencePageForSupportingPlatforms.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        method = app.CalibrationManagement.ActivateReferencePageForSupportingPlatforms
        method.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.calibration_activate_reference_page(app)


# ── calibration_activate_working_page ─────────────────────────────────────────


class TestCalibrationActivateWorkingPage:
    def test_returns_activated_true(self) -> None:
        app = _make_app()
        result = cal_com.calibration_activate_working_page(app)
        assert result["activated"] is True
        assert result["page"] == "WorkingPage"

    def test_calls_activate_working_page(self) -> None:
        app = _make_app()
        cal_com.calibration_activate_working_page(app)
        app.CalibrationManagement.ActivateWorkingPageForSupportingPlatforms.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        method = app.CalibrationManagement.ActivateWorkingPageForSupportingPlatforms
        method.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.calibration_activate_working_page(app)


# ── calibration_refresh_parameters ────────────────────────────────────────────


class TestCalibrationRefreshParameters:
    def test_returns_refreshed_true(self) -> None:
        app = _make_app()
        result = cal_com.calibration_refresh_parameters(app)
        assert result["refreshed"] is True
        assert result["timestamp_utc"].endswith("Z")

    def test_calls_refresh_parameters(self) -> None:
        app = _make_app()
        cal_com.calibration_refresh_parameters(app)
        app.CalibrationManagement.RefreshConnectedParameters.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.RefreshConnectedParameters.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.calibration_refresh_parameters(app)


# ── proposed_calibration_start ────────────────────────────────────────────────


class TestProposedCalibrationStart:
    def test_returns_started_true(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.State = 1
        result = cal_com.proposed_calibration_start(app)
        assert result["started"] is True
        assert result["proposed_calibration_active"] is True

    def test_calls_start_on_proposed_calibration(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.State = 1
        cal_com.proposed_calibration_start(app)
        app.CalibrationManagement.ProposedCalibration.Start.assert_called_once()

    def test_already_started_is_a_no_op(self) -> None:
        app = _make_app()
        result = cal_com.proposed_calibration_start(app)
        assert result["already_active"] is True
        app.CalibrationManagement.ProposedCalibration.Start.assert_not_called()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.State = 1
        app.CalibrationManagement.ProposedCalibration.Start.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError) as caught:
            cal_com.proposed_calibration_start(app)
        assert caught.value.error_code == "PROPOSED_CALIBRATION_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False

    def test_does_not_start_while_online_calibration_is_stopped(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 0
        app.CalibrationManagement.ProposedCalibration.State = 1
        with pytest.raises(BridgePreconditionError) as caught:
            cal_com.proposed_calibration_start(app)
        assert caught.value.error_code == "CALIBRATION_NOT_RUNNING"
        app.CalibrationManagement.ProposedCalibration.Start.assert_not_called()


# ── proposed_calibration_stop ─────────────────────────────────────────────────


class TestProposedCalibrationStop:
    def test_returns_stopped_true(self) -> None:
        app = _make_app()
        result = cal_com.proposed_calibration_stop(app)
        assert result["stopped"] is True
        assert result["changes_applied"] is None
        assert result["proposed_calibration_active"] is False
        assert "appl" in " ".join(result["warnings"]).lower()

    def test_calls_stop_on_proposed_calibration(self) -> None:
        app = _make_app()
        cal_com.proposed_calibration_stop(app)
        app.CalibrationManagement.ProposedCalibration.Stop.assert_called_once()

    def test_uses_current_proposed_ref(self) -> None:
        old_app = _make_app()
        old_app.CalibrationManagement.ProposedCalibration.State = 1
        cal_com.proposed_calibration_start(old_app)
        current_app = _make_app()
        cal_com.proposed_calibration_stop(current_app)
        old_app.CalibrationManagement.ProposedCalibration.Stop.assert_not_called()
        current_app.CalibrationManagement.ProposedCalibration.Stop.assert_called_once()

    def test_already_stopped_is_a_no_op(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.State = 1
        result = cal_com.proposed_calibration_stop(app)
        assert result["already_stopped"] is True
        assert result["changes_applied"] is False
        app.CalibrationManagement.ProposedCalibration.Stop.assert_not_called()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.Stop.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.proposed_calibration_stop(app)


# ── proposed_calibration_apply ────────────────────────────────────────────────


class TestProposedCalibrationApply:
    def test_returns_applied_true(self) -> None:
        app = _make_app()
        result = cal_com.proposed_calibration_apply(app)
        assert result["applied"] is True
        assert result["proposed_calibration_active"] is True

    def test_calls_apply_on_proposed_calibration(self) -> None:
        app = _make_app()
        cal_com.proposed_calibration_apply(app)
        app.CalibrationManagement.ProposedCalibration.Apply.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.Apply.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.proposed_calibration_apply(app)


# ── proposed_calibration_cancel ───────────────────────────────────────────────


class TestProposedCalibrationCancel:
    def test_returns_cancelled_true(self) -> None:
        app = _make_app()
        result = cal_com.proposed_calibration_cancel(app)
        assert result["cancelled"] is True
        assert result["proposed_calibration_active"] is True

    def test_calls_cancel_on_proposed_calibration(self) -> None:
        app = _make_app()
        cal_com.proposed_calibration_cancel(app)
        app.CalibrationManagement.ProposedCalibration.Cancel.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        app.CalibrationManagement.ProposedCalibration.Cancel.side_effect = Exception("COM error")
        with pytest.raises(BridgeOperationError):
            cal_com.proposed_calibration_cancel(app)


@pytest.mark.parametrize("action", ["start", "stop", "apply", "cancel"])
@pytest.mark.parametrize("state", [None, "0", True, 2, 0.0])
def test_proposed_calibration_does_not_mutate_when_state_is_unknown(action: str, state: object) -> None:
    app = _make_app()
    proposed = app.CalibrationManagement.ProposedCalibration
    proposed.State = state

    with pytest.raises(BridgeOperationError) as caught:
        getattr(cal_com, f"proposed_calibration_{action}")(app)

    assert caught.value.error_code == "PROPOSED_CALIBRATION_STATE_UNKNOWN"
    getattr(proposed, action.capitalize()).assert_not_called()


@pytest.mark.parametrize("action", ["apply", "cancel"])
def test_proposed_calibration_requires_active_state(action: str) -> None:
    app = _make_app()
    proposed = app.CalibrationManagement.ProposedCalibration
    proposed.State = 1

    with pytest.raises(BridgePreconditionError) as caught:
        getattr(cal_com, f"proposed_calibration_{action}")(app)

    assert caught.value.error_code == "PROPOSED_CALIBRATION_NOT_ACTIVE"
    getattr(proposed, action.capitalize()).assert_not_called()


@pytest.mark.parametrize("action", ["start", "stop", "apply", "cancel"])
def test_proposed_calibration_reports_unreadable_state_after_success(action: str) -> None:
    app = _make_app()
    proposed = app.CalibrationManagement.ProposedCalibration
    getattr(proposed, action.capitalize()).side_effect = None
    type(proposed).State = PropertyMock(side_effect=[1 if action == "start" else 0, Exception("state read failed")])

    result = getattr(cal_com, f"proposed_calibration_{action}")(app)

    assert result["proposed_calibration_active"] is None
    assert result["warnings"]
    getattr(proposed, action.capitalize()).assert_called_once()


def test_proposed_stop_reports_an_observed_still_active_state() -> None:
    app = _make_app()
    app.CalibrationManagement.ProposedCalibration.Stop.side_effect = None

    result = cal_com.proposed_calibration_stop(app)

    assert result["stopped"] is False
    assert result["proposed_calibration_active"] is True
    assert result["changes_applied"] is None
    assert len(result["warnings"]) == 2


@pytest.mark.parametrize("action", ["start", "stop", "apply", "cancel"])
def test_proposed_calibration_mutation_failure_is_non_retryable(action: str) -> None:
    app = _make_app()
    proposed = app.CalibrationManagement.ProposedCalibration
    proposed.State = 1 if action == "start" else 0
    getattr(proposed, action.capitalize()).side_effect = Exception(-2147417848, "COM disconnected")

    with pytest.raises(BridgeOperationError) as caught:
        getattr(cal_com, f"proposed_calibration_{action}")(app)

    assert caught.value.error_code == "PROPOSED_CALIBRATION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108


# ── calibration_get_state ─────────────────────────────────────────────────────


class TestCalibrationGetState:
    def test_returns_started_when_state_1(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 1
        app.CalibrationManagement.ProposedCalibration.State = 1
        result = cal_com.calibration_get_state(app)
        assert result["calibration_state"] == "Started"
        assert result["calibration_state_raw"] == 1

    def test_returns_stopped_when_state_0(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 0
        app.CalibrationManagement.ProposedCalibration.State = 1
        result = cal_com.calibration_get_state(app)
        assert result["calibration_state"] == "Stopped"
        assert result["calibration_state_raw"] == 0

    def test_returns_proposed_active_when_state_0(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 1
        app.CalibrationManagement.ProposedCalibration.State = 0
        result = cal_com.calibration_get_state(app)
        assert result["proposed_calibration_state"] == "Active"
        assert result["proposed_calibration_state_raw"] == 0

    def test_returns_proposed_inactive_when_state_1(self) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 1
        app.CalibrationManagement.ProposedCalibration.State = 1
        result = cal_com.calibration_get_state(app)
        assert result["proposed_calibration_state"] == "Inactive"
        assert result["proposed_calibration_state_raw"] == 1

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        state_mock = MagicMock()
        state_mock.__int__ = MagicMock(side_effect=Exception("COM fail"))
        app.CalibrationManagement.State = state_mock
        with pytest.raises(BridgeOperationError):
            cal_com.calibration_get_state(app)

    @pytest.mark.parametrize("raw_state", [2, -1, None, "1", True, 0.0])
    def test_unknown_online_state_does_not_report_stopped(self, raw_state: object) -> None:
        app = _make_app()
        app.CalibrationManagement.State = raw_state
        app.CalibrationManagement.ProposedCalibration.State = 1

        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_get_state(app)

        assert caught.value.error_code == "CALIBRATION_STATE_UNKNOWN"
        assert caught.value.retryable is False

    @pytest.mark.parametrize("raw_state", [2, -1, None, "1", True, 0.0])
    def test_unknown_proposed_state_does_not_report_inactive(self, raw_state: object) -> None:
        app = _make_app()
        app.CalibrationManagement.State = 0
        app.CalibrationManagement.ProposedCalibration.State = raw_state

        with pytest.raises(BridgeOperationError) as caught:
            cal_com.calibration_get_state(app)

        assert caught.value.error_code == "PROPOSED_CALIBRATION_STATE_UNKNOWN"
        assert caught.value.retryable is False


# ── calibration_copy_working_page_to_reference ────────────────────────────────


class TestCalibrationCopyWorkingPageToReference:
    def test_returns_copied_true(self) -> None:
        app = _make_app()
        plat = MagicMock()
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            result = cal_com.calibration_copy_working_page_to_reference(app, "XCP")
        assert result["copied"] is True
        assert result["platform_name"] == "XCP"
        assert result["source_page"] == "WorkingPage"
        assert result["target_page"] == "ReferencePage"

    def test_calls_copy_working_to_reference(self) -> None:
        app = _make_app()
        plat = MagicMock()
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            cal_com.calibration_copy_working_page_to_reference(app, "XCP")
        plat.CopyWorkingPageToReferencePage.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        plat = MagicMock()
        plat.CopyWorkingPageToReferencePage.side_effect = Exception("COM error")
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            with pytest.raises(BridgeOperationError):
                cal_com.calibration_copy_working_page_to_reference(app, "XCP")


# ── calibration_copy_reference_page_to_working ────────────────────────────────


class TestCalibrationCopyReferencePageToWorking:
    def test_returns_copied_true(self) -> None:
        app = _make_app()
        plat = MagicMock()
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            result = cal_com.calibration_copy_reference_page_to_working(app, "XCP")
        assert result["copied"] is True
        assert result["platform_name"] == "XCP"
        assert result["source_page"] == "ReferencePage"
        assert result["target_page"] == "WorkingPage"

    def test_calls_copy_reference_to_working(self) -> None:
        app = _make_app()
        plat = MagicMock()
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            cal_com.calibration_copy_reference_page_to_working(app, "XCP")
        plat.CopyReferencePageToWorkingPage.assert_called_once()

    def test_raises_on_com_error(self) -> None:
        app = _make_app()
        plat = MagicMock()
        plat.CopyReferencePageToWorkingPage.side_effect = Exception("COM error")
        with patch(
            "controldesk_mcp.com_bridge.domains.calibration_com._get_platform",
            return_value=plat,
        ):
            with pytest.raises(BridgeOperationError):
                cal_com.calibration_copy_reference_page_to_working(app, "XCP")
