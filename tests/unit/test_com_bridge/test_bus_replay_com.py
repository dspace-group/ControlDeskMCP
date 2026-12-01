"""Unit tests for controldesk_mcp.com_bridge.domains.bus_replay_com."""

from __future__ import annotations

from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.bus_replay_com import (
    clear_all_replays,
    configure_replay,
    create_replay,
    get_replay_state,
    list_replays,
    remove_replay,
    rename_replay,
    set_replay_activated,
    start_replay,
    stop_replay,
)
from controldesk_mcp.com_bridge.errors import BridgeError, BridgePreconditionError

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_replay(
    name: str = "CAN Replay",
    state: int = 0,
    activated: bool = False,
) -> MagicMock:
    """Return a mock IBnReplay."""
    rep = MagicMock()
    rep.Name = name
    rep.State = state
    rep.Activated = activated
    cfg = MagicMock()
    cfg.LogFileFullPath = f"C:\\Logs\\{name}.asc"
    cfg.ReplayMode = 0
    cfg.NumberOfPasses = 1
    cfg.Duration = 0.0
    cfg.RollingMode = False
    rep.Configuration = cfg
    return rep


def _make_replays_collection(replays: list[MagicMock] | None = None) -> MagicMock:
    """Return a mock IBnReplays collection."""
    col = MagicMock()
    items = replays or []
    col.Count = len(items)

    def _item(idx):
        # Support both integer (list) and string (name) lookups
        if isinstance(idx, int):
            return items[idx]
        for r in items:
            if r.Name == idx:
                return r
        raise KeyError(f"Replay '{idx}' not found")

    col.Item.side_effect = _item

    def _add(name):
        new_rep = _make_replay(name=name)
        return new_rep

    col.Add.side_effect = _add
    return col


def _make_app(
    replays: list[MagicMock] | None = None,
    bus_type: str = "CAN",
) -> MagicMock:
    """Return a mock app with BusNavigator hierarchy."""
    app = MagicMock()
    bus_nav = MagicMock()

    system = MagicMock()
    bus_platform = MagicMock()

    bus_system = MagicMock()

    pba = MagicMock()
    pba.Replays = _make_replays_collection(replays)

    pba_col = MagicMock()
    pba_col.Item.side_effect = lambda idx: pba
    bus_system.PhysicalBusAccesses = pba_col

    # Support all bus types
    bus_platform.CANBusSystem = bus_system
    bus_platform.LINBusSystem = bus_system
    bus_platform.FlexRayBusSystem = bus_system
    bus_platform.EthernetBusSystem = bus_system

    bp_col = MagicMock()
    bp_col.Item.side_effect = lambda idx: bus_platform
    system.BusPlatforms = bp_col

    sys_col = MagicMock()
    sys_col.Item.side_effect = lambda idx: system
    bus_nav.Systems = sys_col

    app.BusNavigator = bus_nav
    return app


# ── create_replay ─────────────────────────────────────────────────────────────


class TestCreateReplay:
    def test_creates_replay_successfully(self) -> None:
        app = _make_app()
        result = create_replay(app, "TestReplay", 0, "CAN")
        assert result["replay_name"] == "TestReplay"
        assert result["system_index"] == 0
        assert result["bus_type"] == "CAN"
        assert result["created"] is True

    def test_add_failure_has_non_retryable_unknown_outcome(self) -> None:
        app = _make_app()
        pba = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0).CANBusSystem.PhysicalBusAccesses.Item(0)
        pba.Replays.Add.side_effect = RuntimeError("Add may have completed")
        with pytest.raises(BridgeError) as caught:
            create_replay(app, "L1", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_CREATE_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert caught.value.com_interface == "IBnReplays"
        assert caught.value.com_method == "Add"


# ── get_replay_state ──────────────────────────────────────────────────────────


class TestGetReplayState:
    def test_confirmed_absence_has_specific_code(self) -> None:
        with pytest.raises(BridgePreconditionError) as caught:
            get_replay_state(_make_app(), "Missing", 0, "CAN")
        assert caught.value.error_code == "BRIDGE_REPLAY_NOT_FOUND"

    @pytest.mark.parametrize("member", ["Count", "Item", "Name"])
    def test_collection_read_failure_is_not_absence(self, member: str) -> None:
        replay = _make_replay(name="Other")
        app = _make_app(replays=[replay])
        platform = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        collection = platform.CANBusSystem.PhysicalBusAccesses.Item(0).Replays
        if member == "Item":
            collection.Item.side_effect = RuntimeError("Collection read failed")
        else:
            owner = replay if member == "Name" else collection
            setattr(type(owner), member, PropertyMock(side_effect=RuntimeError("Collection read failed")))

        with pytest.raises(BridgeError) as caught:
            get_replay_state(app, "Missing", 0, "CAN")
        assert caught.value.error_code != "BRIDGE_REPLAY_NOT_FOUND"

    def test_preserves_navigation_errors(self) -> None:
        app = _make_app()
        app.BusNavigator.Systems.Item.side_effect = RuntimeError("System unavailable")
        with pytest.raises(BridgePreconditionError) as caught:
            get_replay_state(app, "Missing", 0, "CAN")
        assert caught.value.error_code == "BRIDGE_SYSTEM_NOT_FOUND"
        assert "system_index" in caught.value.recovery_hint

    def test_preserves_successful_named_lookup(self) -> None:
        replay = _make_replay(name="CAN Replay")
        app = _make_app(replays=[replay])
        platform = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        collection = platform.CANBusSystem.PhysicalBusAccesses.Item(0).Replays
        collection.Item.side_effect = None
        collection.Item.return_value = replay
        type(collection).Count = PropertyMock(side_effect=RuntimeError("Enumeration unavailable"))

        assert get_replay_state(app, "can replay", 0, "CAN")["state"] == "Stopped"
        collection.Item.assert_called_once_with("can replay")

    def test_failed_named_lookup_of_existing_replay_is_not_absence(self) -> None:
        replay = _make_replay(name="CAN Replay")
        app = _make_app(replays=[replay])
        platform = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        collection = platform.CANBusSystem.PhysicalBusAccesses.Item(0).Replays
        collection.Item.side_effect = [RuntimeError("Named lookup failed"), replay]

        with pytest.raises(BridgeError) as caught:
            get_replay_state(app, "can replay", 0, "CAN")
        assert caught.value.error_code != "BRIDGE_REPLAY_NOT_FOUND"

    def test_returns_stopped_state(self) -> None:
        rep = _make_replay(name="CAN Replay", state=0)
        app = _make_app(replays=[rep])
        result = get_replay_state(app, "CAN Replay", 0, "CAN")
        assert result["state"] == "Stopped"
        assert result["is_running"] is False

    def test_returns_running_state(self) -> None:
        rep = _make_replay(name="CAN Replay", state=1)
        app = _make_app(replays=[rep])
        result = get_replay_state(app, "CAN Replay", 0, "CAN")
        assert result["state"] == "Running"
        assert result["is_running"] is True


# ── list_replays ──────────────────────────────────────────────────────────────


class TestListReplays:
    def test_returns_empty_list(self) -> None:
        app = _make_app(replays=[])
        result = list_replays(app, 0, "CAN")
        assert result["replays"] == []
        assert result["total_count"] == 0

    def test_returns_replay_info(self) -> None:
        rep = _make_replay(name="CAN Replay", state=0)
        app = _make_app(replays=[rep])
        result = list_replays(app, 0, "CAN")
        assert len(result["replays"]) == 1
        assert result["replays"][0]["name"] == "CAN Replay"
        assert result["replays"][0]["state"] == "Stopped"

    def test_returns_multiple_replays(self) -> None:
        rep1 = _make_replay(name="Rep1", state=0)
        rep2 = _make_replay(name="Rep2", state=1)
        app = _make_app(replays=[rep1, rep2])
        result = list_replays(app, 0, "CAN")
        assert result["total_count"] == 2
        assert result["replays"][0]["name"] == "Rep1"
        assert result["replays"][1]["name"] == "Rep2"


class TestReplayLifecyclePreconditions:
    def test_start_rejects_already_running_replay_before_mutation(self) -> None:
        replay = _make_replay(state=1, activated=True)
        with pytest.raises(BridgePreconditionError) as caught:
            start_replay(_make_app(replays=[replay]), "CAN Replay", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_ALREADY_RUNNING"
        replay.Start.assert_not_called()
        assert replay.Activated is True

    def test_start_rejects_unknown_state_before_mutation(self) -> None:
        replay = _make_replay(state=2)
        with pytest.raises(BridgePreconditionError) as caught:
            start_replay(_make_app(replays=[replay]), "CAN Replay", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_STATE_UNKNOWN"
        replay.Start.assert_not_called()
        assert replay.Activated is False

    def test_start_requires_observed_running_state(self) -> None:
        replay = _make_replay(state=0)
        with pytest.raises(BridgeError) as caught:
            start_replay(_make_app(replays=[replay]), "CAN Replay", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_START_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        replay.Start.assert_called_once()

    def test_stop_requires_observed_stopped_state(self) -> None:
        replay = _make_replay(state=1, activated=True)
        with pytest.raises(BridgeError) as caught:
            stop_replay(_make_app(replays=[replay]), "CAN Replay", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_STOP_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        replay.Stop.assert_called_once()


# ── remove_replay ─────────────────────────────────────────────────────────────


class TestRemoveReplay:
    def test_removes_successfully(self) -> None:
        rep = _make_replay(name="CAN Replay")
        app = _make_app(replays=[rep])
        result = remove_replay(app, "CAN Replay", 0, "CAN")
        assert result["removed"] is True
        assert result["replay_name"] == "CAN Replay"

    def test_remove_failure_has_non_retryable_unknown_outcome(self) -> None:
        replay = _make_replay()
        replay.Remove.side_effect = RuntimeError("Remove may have completed")
        with pytest.raises(BridgeError) as caught:
            remove_replay(_make_app(replays=[replay]), "CAN Replay", 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_REMOVE_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert caught.value.com_method == "Remove"


class TestClearAllReplays:
    def test_clear_failure_has_non_retryable_unknown_outcome(self) -> None:
        app = _make_app()
        pba = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0).CANBusSystem.PhysicalBusAccesses.Item(0)
        pba.Replays.Clear.side_effect = RuntimeError("Clear may have completed")
        with pytest.raises(BridgeError) as caught:
            clear_all_replays(app, 0, "CAN")
        assert caught.value.error_code == "BUS_REPLAY_CLEAR_ALL_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert caught.value.com_interface == "IBnReplays"
        assert caught.value.com_method == "Clear"


# ── rename_replay ─────────────────────────────────────────────────────────────


class TestRenameReplay:
    def test_renames_successfully(self) -> None:
        rep = _make_replay(name="CAN Replay")
        app = _make_app(replays=[rep])
        result = rename_replay(app, "CAN Replay", "NewReplay", 0, "CAN")
        assert result["old_name"] == "CAN Replay"
        assert result["new_name"] == "NewReplay"
        assert rep.Name == "NewReplay"


@pytest.mark.parametrize("target_change", ["application", "platform", "access"])
@pytest.mark.parametrize("action", ["configure", "start", "stop", "activate", "rename"])
def test_mutations_resolve_current_replay_target(target_change: str, action: str) -> None:
    original = _make_replay()
    target = _make_replay()
    original.Start.side_effect = lambda: setattr(original, "State", 1)
    target.Start.side_effect = lambda: setattr(target, "State", 1)
    target.Stop.side_effect = lambda: setattr(target, "State", 0)
    app = _make_app(replays=[original])
    start_replay(app, "CAN Replay", 0, "CAN")
    original.reset_mock()
    original.Activated = False

    platform_index = 0
    access_index = 0
    if target_change == "application":
        app = _make_app(replays=[target])
    elif target_change == "platform":
        platform_index = 1
        system = app.BusNavigator.Systems.Item(0)
        other_platform = _make_app(replays=[target]).BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        first_platform = system.BusPlatforms.Item(0)
        system.BusPlatforms.Item.side_effect = lambda index: [first_platform, other_platform][index]
    else:
        access_index = 1
        platform = app.BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        accesses = platform.CANBusSystem.PhysicalBusAccesses
        first_access = accesses.Item(0)
        other_access = _make_app(replays=[target]).BusNavigator.Systems.Item(0).BusPlatforms.Item(0)
        other_access = other_access.CANBusSystem.PhysicalBusAccesses.Item(0)
        accesses.Item.side_effect = lambda index: [first_access, other_access][index]

    indices = {"bus_platform_index": platform_index, "physical_bus_access_index": access_index}
    if action == "configure":
        configure_replay(app, "CAN Replay", 0, "CAN", "new.asc", **indices)
        assert target.Configuration.LogFileFullPath == "new.asc"
    elif action == "start":
        start_replay(app, "CAN Replay", 0, "CAN", **indices)
        target.Start.assert_called_once()
    elif action == "stop":
        stop_replay(app, "CAN Replay", 0, "CAN", **indices)
        target.Stop.assert_called_once()
    elif action == "activate":
        set_replay_activated(app, "CAN Replay", 0, "CAN", True, **indices)
        assert target.Activated is True
    else:
        rename_replay(app, "CAN Replay", "Renamed", 0, "CAN", **indices)
        assert target.Name == "Renamed"

    assert original.Name == "CAN Replay"
    assert original.Activated is False
    assert original.Configuration.LogFileFullPath != "new.asc"
    original.Start.assert_not_called()
    original.Stop.assert_not_called()


def test_deleted_replay_is_not_mutated_through_a_stale_reference() -> None:
    original = _make_replay()
    original.Start.side_effect = lambda: setattr(original, "State", 1)
    start_replay(_make_app(replays=[original]), "CAN Replay", 0, "CAN")
    original.reset_mock()
    with pytest.raises(BridgeError):
        start_replay(_make_app(), "CAN Replay", 0, "CAN")
    original.Start.assert_not_called()
