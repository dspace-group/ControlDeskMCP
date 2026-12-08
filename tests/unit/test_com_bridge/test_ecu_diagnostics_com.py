"""Tests for ControlDesk ECU Diagnostics COM wrappers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, call

import pytest

from controldesk_mcp.com_bridge.domains.ecu_diagnostics_com import (
    add_odx_file,
    add_odx_files_from_directory,
    configure_logical_link,
    get_logical_link_configuration,
    list_logical_links,
    list_odx_files,
    list_vehicles,
    select_interface_channel,
    select_logical_link,
    select_vehicle,
)
from controldesk_mcp.com_bridge.errors import BridgeError


class _GeneralSettings:
    def __init__(self, value: bool, *, fail_restore: bool = False) -> None:
        self.value = value
        self.fail_restore = fail_restore
        self.write_count = 0

    @property
    def DisplayStatusInformation(self) -> bool:  # noqa: N802
        return self.value

    @DisplayStatusInformation.setter
    def DisplayStatusInformation(self, value: bool) -> None:  # noqa: N802
        self.write_count += 1
        if self.fail_restore and self.write_count == 2:
            raise RuntimeError("restore rejected")
        self.value = value


def test_link_configuration_query_preserves_getter_failure() -> None:
    class Link:
        Protocol = 2

        @property
        def PhysicalConnection(self) -> int:  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    platform = SimpleNamespace(
        Type=27, LogicalLinkSelection=SimpleNamespace(LogicalLinks=SimpleNamespace(Item=lambda _: Link()))
    )
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _: platform)))

    with pytest.raises(BridgeError) as error:
        get_logical_link_configuration(app, "Diagnostic2", "LL_DemoECU")

    assert error.value.com_interface == "IPmECUDiagnostics2LogicalLink"
    assert error.value.com_method == "PhysicalConnection"
    assert error.value.hresult == 0x80010108


def _make_app(
    settings: _GeneralSettings,
    add_files: Any,
) -> SimpleNamespace:
    files = SimpleNamespace(Count=1, AddFilesFromDirectory=add_files)
    database = SimpleNamespace(
        DatabaseFiles=files,
        Name="Diagnostics",
        OptimizeDatabaseEnabled=False,
        Update=lambda: None,
    )
    platform = SimpleNamespace(
        Type=27,
        GeneralSettings=settings,
        ActiveDiagnosticsDatabase=database,
    )
    platforms = SimpleNamespace(Item=lambda name: platform)
    return SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=platforms))


@pytest.mark.parametrize("original_value", [False, True])
def test_add_odx_directory_restores_original_dialog_setting(original_value: bool) -> None:
    settings = _GeneralSettings(original_value)

    def add_files(path: str) -> None:
        assert path == r"C:\Diagnostics\ODX"
        assert settings.DisplayStatusInformation is False

    result = add_odx_files_from_directory(
        _make_app(settings, add_files),
        "Diagnostic2",
        r"C:\Diagnostics\ODX",
    )

    assert settings.DisplayStatusInformation is original_value
    assert result["files_added"] is None
    assert result["database_file_count"] == 1
    assert any("number of files added" in warning for warning in result["warnings"])


@pytest.mark.parametrize("count_failure", ["unreadable", "negative"])
def test_add_odx_directory_reports_unavailable_total_after_success(count_failure: str) -> None:
    class Files:
        AddFilesFromDirectory = MagicMock()

        @property
        def Count(self) -> int:  # noqa: N802
            if count_failure == "unreadable":
                raise RuntimeError("count unavailable")
            return -1

    settings = _GeneralSettings(True)
    app = _make_app(settings, lambda path: None)
    database = app.ActiveExperiment.Platforms.Item("Diagnostic2").ActiveDiagnosticsDatabase
    database.DatabaseFiles = Files()

    result = add_odx_files_from_directory(app, "Diagnostic2", r"C:\Diagnostics\ODX")

    assert result["files_added"] is None
    assert result["database_file_count"] is None
    assert any("total" in warning and "could not be read" in warning for warning in result["warnings"])
    assert settings.DisplayStatusInformation is True
    Files.AddFilesFromDirectory.assert_called_once_with(r"C:\Diagnostics\ODX")


def test_add_odx_directory_restores_setting_when_import_fails() -> None:
    settings = _GeneralSettings(True)

    def fail_add(path: str) -> None:
        raise RuntimeError("import failed")

    with pytest.raises(BridgeError) as error:
        add_odx_files_from_directory(
            _make_app(settings, fail_add),
            "Diagnostic2",
            r"C:\Diagnostics\ODX",
        )

    assert settings.DisplayStatusInformation is True
    assert error.value.retryable is False
    assert "may have changed" in error.value.recovery_hint


def test_add_odx_directory_reports_failed_setting_restore_after_success() -> None:
    settings = _GeneralSettings(True, fail_restore=True)
    result = add_odx_files_from_directory(
        _make_app(settings, lambda path: None),
        "Diagnostic2",
        r"C:\Diagnostics\ODX",
    )

    assert settings.DisplayStatusInformation is False
    assert result["warnings"]
    assert any("may remain False" in warning for warning in result["warnings"])


def _selection_list_app(kind: str, item: Any) -> SimpleNamespace:
    collection = SimpleNamespace(Count=1, Item=lambda _index: item)
    if kind == "vehicle":
        platform = SimpleNamespace(
            Type=27,
            ActiveDiagnosticsDatabase=SimpleNamespace(VehicleSelection=SimpleNamespace(Vehicles=collection)),
        )
    else:
        platform = SimpleNamespace(Type=27, LogicalLinkSelection=SimpleNamespace(LogicalLinks=collection))
    return SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _name: platform)))


@pytest.mark.parametrize("kind", ["vehicle", "link"])
@pytest.mark.parametrize(("raw", "expected"), [(False, False), (True, True), (0, False), (1, True), (-1, True)])
def test_diagnostic_lists_preserve_known_selection_states(kind: str, raw: Any, expected: bool) -> None:
    item = SimpleNamespace(ShortName="Name", LongName="", Description="", DisplayName="", IsSelected=raw)
    app = _selection_list_app(kind, item)

    result = list_vehicles(app, "Diagnostic2") if kind == "vehicle" else list_logical_links(app, "Diagnostic2")

    entries = result["vehicles"] if kind == "vehicle" else result["logical_links"]
    assert entries[0]["is_selected"] is expected


@pytest.mark.parametrize("kind", ["vehicle", "link"])
@pytest.mark.parametrize("raw", [None, "False", 2])
def test_diagnostic_lists_reject_unknown_selection_values(kind: str, raw: Any) -> None:
    item = SimpleNamespace(ShortName="Name", LongName="", Description="", DisplayName="", IsSelected=raw)
    app = _selection_list_app(kind, item)

    with pytest.raises(BridgeError) as error:
        if kind == "vehicle":
            list_vehicles(app, "Diagnostic2")
        else:
            list_logical_links(app, "Diagnostic2")

    assert error.value.error_code == "DIAG_SELECTION_STATE_UNKNOWN"
    assert error.value.com_method == "IsSelected"


@pytest.mark.parametrize("kind", ["vehicle", "link"])
def test_diagnostic_lists_surface_unreadable_selection(kind: str) -> None:
    class Item:
        ShortName = "Name"
        LongName = ""
        Description = ""
        DisplayName = ""

        @property
        def IsSelected(self) -> bool:  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    app = _selection_list_app(kind, Item())
    with pytest.raises(BridgeError) as error:
        if kind == "vehicle":
            list_vehicles(app, "Diagnostic2")
        else:
            list_logical_links(app, "Diagnostic2")

    assert error.value.hresult == 0x80010108
    assert error.value.com_method == "IsSelected"


class _LogicalLink:
    def __init__(self, fail_on: str = "") -> None:
        self.fail_on = fail_on
        self.calls: list[tuple[str, int | None]] = []

    def Select(self) -> None:  # noqa: N802
        self.calls.append(("Select", None))
        if self.fail_on == "Select":
            raise RuntimeError(-2147417848, "COM disconnected")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("Protocol", "PhysicalConnection"):
            self.calls.append((name, value))
            if self.fail_on == name:
                raise RuntimeError(-2147417848, "COM disconnected")
        else:
            super().__setattr__(name, value)


def _link_app(link: _LogicalLink, *, fail_update: bool = False) -> SimpleNamespace:
    def update() -> None:
        link.calls.append(("Update", None))
        if fail_update:
            raise RuntimeError(-2147417848, "COM disconnected")

    selection = SimpleNamespace(LogicalLinks=SimpleNamespace(Item=lambda name: link), Update=update)
    platform = SimpleNamespace(Type=27, ConnectionState=1, LogicalLinkSelection=selection)
    return SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))


@pytest.mark.parametrize(
    ("protocol", "physical_connection", "expected_protocol", "expected_connection"),
    [
        ("ISO_14229_UDS", "CAN", 2, 1),
        ("ISO_14230", "K_Line", 1, 2),
        ("KWP2000", "Ethernet", 1, 4),
    ],
)
def test_configure_link_writes_documented_enum_values(
    protocol: str,
    physical_connection: str,
    expected_protocol: int,
    expected_connection: int,
) -> None:
    link = _LogicalLink()
    result = configure_logical_link(_link_app(link), "Diagnostic2", "Link", protocol, physical_connection)

    assert result["protocol"] == protocol
    assert link.calls == [
        ("Select", None),
        ("Protocol", expected_protocol),
        ("PhysicalConnection", expected_connection),
        ("Update", None),
    ]


@pytest.mark.parametrize("physical_connection", ["LIN", "FlexRay", "DoIP"])
def test_configure_link_rejects_unsupported_connection_before_mutation(physical_connection: str) -> None:
    with pytest.raises(BridgeError) as caught:
        configure_logical_link(None, "Diagnostic2", "Link", "ISO_14229_UDS", physical_connection)

    assert caught.value.error_code == "BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION"


def test_configure_link_preserves_pre_mutation_com_error() -> None:
    class Platform:
        @property
        def Type(self) -> int:  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: Platform())))
    with pytest.raises(BridgeError) as caught:
        configure_logical_link(app, "Diagnostic2", "Link", "ISO_14229_UDS", "CAN")

    assert caught.value.error_code == "COM_DISCONNECTED"
    assert caught.value.com_method == "Type"


@pytest.mark.parametrize("failed_step", ["Select", "Protocol", "PhysicalConnection", "Update"])
def test_configure_link_stops_after_unconfirmed_mutation(failed_step: str) -> None:
    link = _LogicalLink(fail_on=failed_step)
    with pytest.raises(BridgeError) as caught:
        configure_logical_link(
            _link_app(link, fail_update=failed_step == "Update"),
            "Diagnostic2",
            "Link",
            "ISO_14229_UDS",
            "CAN",
        )

    assert caught.value.error_code == "DIAG_LINK_CONFIGURATION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert caught.value.com_method == failed_step
    assert "may have changed" in caught.value.recovery_hint
    assert link.calls[-1][0] == failed_step
    assert sum(step == "Protocol" for step, _ in link.calls) <= 1


@pytest.mark.parametrize(
    ("state", "error_code"),
    [(0, "BRIDGE_DIAG_PLATFORM_CONNECTED"), (99, "PLATFORM_STATE_UNKNOWN"), (None, "PLATFORM_STATE_UNKNOWN")],
)
def test_configure_link_requires_a_known_disconnected_platform(state: Any, error_code: str) -> None:
    link = _LogicalLink()
    app = _link_app(link)
    app.ActiveExperiment.Platforms.Item("Diagnostic2").ConnectionState = state

    with pytest.raises(BridgeError) as caught:
        configure_logical_link(app, "Diagnostic2", "Link", "ISO_14229_UDS", "CAN")

    assert caught.value.error_code == error_code
    assert link.calls == []


def test_configure_link_invokes_dynamic_dispatch_methods_not_properties() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    link_ole = MagicMock()
    link_ids = {"Select": 1, "Protocol": 2, "PhysicalConnection": 3}
    link_ole.GetIDsOfNames.side_effect = lambda _lcid, name: link_ids[name]
    link_ole.Invoke.return_value = None
    link = dynamic.CDispatch(link_ole, build.DispatchItem())

    selection_ole = MagicMock()
    selection_ole.GetIDsOfNames.return_value = 4
    selection_ole.Invoke.return_value = None
    selection = dynamic.CDispatch(selection_ole, build.DispatchItem())
    selection.__dict__["LogicalLinks"] = SimpleNamespace(Item=lambda name: link)
    platform = SimpleNamespace(Type=27, ConnectionState=1, LogicalLinkSelection=selection)
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))

    configure_logical_link(app, "Diagnostic2", "Link", "ISO_14229_UDS", "CAN")

    assert link_ole.Invoke.call_args_list == [
        call(1, 0, pythoncom.DISPATCH_METHOD, 1),
        call(2, 0, pythoncom.DISPATCH_PROPERTYPUT, 0, 2),
        call(3, 0, pythoncom.DISPATCH_PROPERTYPUT, 0, 1),
    ]
    selection_ole.Invoke.assert_called_once_with(4, 0, pythoncom.DISPATCH_METHOD, 1)


def test_configure_link_reports_method_resolution_failure_before_mutation() -> None:
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.side_effect = RuntimeError(-2147417848, "COM disconnected")
    link = dynamic.CDispatch(ole, build.DispatchItem())
    selection = SimpleNamespace(LogicalLinks=SimpleNamespace(Item=lambda name: link), Update=MagicMock())
    platform = SimpleNamespace(Type=27, ConnectionState=1, LogicalLinkSelection=selection)
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))

    with pytest.raises(BridgeError) as caught:
        configure_logical_link(app, "Diagnostic2", "Link", "ISO_14229_UDS", "CAN")

    assert caught.value.error_code == "COM_DISCONNECTED"
    assert caught.value.com_method == "Select"
    ole.Invoke.assert_not_called()
    selection.Update.assert_not_called()


def _dynamic_method_object() -> tuple[Any, MagicMock]:
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    ole.Invoke.return_value = None
    return dynamic.CDispatch(ole, build.DispatchItem()), ole


def _diagnostic_app(platform: Any) -> SimpleNamespace:
    return SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda _name: platform)))


def test_select_vehicle_invokes_dynamic_select_and_database_update_as_methods() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    vehicle, vehicle_ole = _dynamic_method_object()
    db, db_ole = _dynamic_method_object()
    db.__dict__["VehicleSelection"] = SimpleNamespace(Vehicles=SimpleNamespace(Item=lambda _name: vehicle))
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=db)

    select_vehicle(_diagnostic_app(platform), "Diagnostic2", "Vehicle")

    assert [c.args[2] for c in vehicle_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert [c.args[2] for c in db_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_select_link_invokes_dynamic_select_and_update_as_methods() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    link, link_ole = _dynamic_method_object()
    selection, selection_ole = _dynamic_method_object()
    selection.__dict__["LogicalLinks"] = SimpleNamespace(Item=lambda _name: link)
    platform = SimpleNamespace(Type=27, ConnectionState=1, LogicalLinkSelection=selection)

    select_logical_link(_diagnostic_app(platform), "Diagnostic2", "Link")

    assert [c.args[2] for c in link_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert [c.args[2] for c in selection_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_select_interface_invokes_dynamic_select_and_update_as_methods() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    channel, channel_ole = _dynamic_method_object()
    interface = SimpleNamespace(Channels=SimpleNamespace(Item=lambda _index: channel))
    vendor = SimpleNamespace(AvailableInterfaces=SimpleNamespace(Item=lambda _name: interface))
    link = SimpleNamespace(InterfaceSelection=SimpleNamespace(Vendors=SimpleNamespace(Item=lambda _name: vendor)))
    selection, selection_ole = _dynamic_method_object()
    selection.__dict__["LogicalLinks"] = SimpleNamespace(Item=lambda _name: link)
    selection.__dict__["CreateVariableDescriptionForSelectedLogicalLinks"] = True
    platform = SimpleNamespace(Type=27, LogicalLinkSelection=selection)

    select_interface_channel(_diagnostic_app(platform), "Diagnostic2", "Link", "Vendor", "Interface", 0)

    assert [c.args[2] for c in channel_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert [c.args[2] for c in selection_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert selection.CreateVariableDescriptionForSelectedLogicalLinks is False


@pytest.mark.parametrize("directory", [False, True])
def test_odx_import_invokes_dynamic_database_update_as_method(directory: bool) -> None:
    pythoncom = pytest.importorskip("pythoncom")
    files = SimpleNamespace(Count=1, Add=MagicMock(), AddFilesFromDirectory=MagicMock())
    db, db_ole = _dynamic_method_object()
    db.__dict__.update(DatabaseFiles=files, Name="Diagnostics", OptimizeDatabaseEnabled=False)
    settings = _GeneralSettings(True)
    platform = SimpleNamespace(Type=27, GeneralSettings=settings, ActiveDiagnosticsDatabase=db)
    app = _diagnostic_app(platform)

    if directory:
        add_odx_files_from_directory(app, "Diagnostic2", r"C:\Diagnostics")
        files.AddFilesFromDirectory.assert_called_once_with(r"C:\Diagnostics")
        assert settings.DisplayStatusInformation is True
    else:
        add_odx_file(app, "Diagnostic2", r"C:\Diagnostics\demo.odx")
        files.Add.assert_called_once_with(r"C:\Diagnostics\demo.odx")

    assert [c.args[2] for c in db_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


@pytest.mark.parametrize(
    ("state", "error_code"),
    [(0, "BRIDGE_DIAG_PLATFORM_CONNECTED"), (99, "PLATFORM_STATE_UNKNOWN"), (None, "PLATFORM_STATE_UNKNOWN")],
)
def test_select_link_requires_a_known_disconnected_platform(state: Any, error_code: str) -> None:
    link = _LogicalLink()
    app = _link_app(link)
    app.ActiveExperiment.Platforms.Item("Diagnostic2").ConnectionState = state

    with pytest.raises(BridgeError) as caught:
        select_logical_link(app, "Diagnostic2", "Link")

    assert caught.value.error_code == error_code
    assert link.calls == []


@pytest.mark.parametrize("failed_step", ["Select", "Update"])
def test_select_vehicle_does_not_retry_an_unconfirmed_mutation(failed_step: str) -> None:
    calls: list[str] = []

    def invoke(step: str) -> None:
        calls.append(step)
        if step == failed_step:
            raise RuntimeError(-2147417848, "COM disconnected")

    vehicle = SimpleNamespace(Select=lambda: invoke("Select"))
    db = SimpleNamespace(
        VehicleSelection=SimpleNamespace(Vehicles=SimpleNamespace(Item=lambda _name: vehicle)),
        Update=lambda: invoke("Update"),
    )
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=db)

    with pytest.raises(BridgeError) as caught:
        select_vehicle(_diagnostic_app(platform), "Diagnostic2", "Vehicle")

    assert caught.value.error_code == "DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert caught.value.com_method == failed_step
    assert calls == (["Select"] if failed_step == "Select" else ["Select", "Update"])


@pytest.mark.parametrize("failed_step", ["Select", "Update"])
def test_select_link_does_not_retry_an_unconfirmed_mutation(failed_step: str) -> None:
    link = _LogicalLink(fail_on=failed_step)

    with pytest.raises(BridgeError) as caught:
        select_logical_link(_link_app(link, fail_update=failed_step == "Update"), "Diagnostic2", "Link")

    assert caught.value.error_code == "DIAG_LINK_SELECTION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert caught.value.com_method == failed_step
    assert [step for step, _ in link.calls] == (["Select"] if failed_step == "Select" else ["Select", "Update"])


@pytest.mark.parametrize("failed_step", ["Add", "Update"])
def test_add_odx_file_does_not_retry_an_unconfirmed_mutation(failed_step: str) -> None:
    calls: list[str] = []

    def invoke(step: str) -> None:
        calls.append(step)
        if step == failed_step:
            raise RuntimeError(-2147417848, "COM disconnected")

    files = SimpleNamespace(Add=lambda _path: invoke("Add"))
    db = SimpleNamespace(DatabaseFiles=files, Update=lambda: invoke("Update"))
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=db)

    with pytest.raises(BridgeError) as caught:
        add_odx_file(_diagnostic_app(platform), "Diagnostic2", r"C:\Diagnostics\demo.odx")

    assert caught.value.error_code == "DIAG_ODX_FILE_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert caught.value.com_method == failed_step
    assert calls == (["Add"] if failed_step == "Add" else ["Add", "Update"])


@pytest.mark.parametrize("failed_step", ["Select", "CreateVariableDescriptionForSelectedLogicalLinks", "Update"])
def test_select_interface_does_not_retry_an_unconfirmed_mutation(failed_step: str) -> None:
    calls: list[str] = []

    def invoke(step: str) -> None:
        calls.append(step)
        if step == failed_step:
            raise RuntimeError(-2147417848, "COM disconnected")

    class Selection:
        @property
        def CreateVariableDescriptionForSelectedLogicalLinks(self) -> bool:  # noqa: N802
            return True

        @CreateVariableDescriptionForSelectedLogicalLinks.setter
        def CreateVariableDescriptionForSelectedLogicalLinks(self, value: bool) -> None:  # noqa: N802
            assert value is False
            invoke("CreateVariableDescriptionForSelectedLogicalLinks")

        def Update(self) -> None:  # noqa: N802
            invoke("Update")

    channel = SimpleNamespace(Select=lambda: invoke("Select"))
    interface = SimpleNamespace(Channels=SimpleNamespace(Item=lambda _index: channel))
    vendor = SimpleNamespace(AvailableInterfaces=SimpleNamespace(Item=lambda _name: interface))
    link = SimpleNamespace(InterfaceSelection=SimpleNamespace(Vendors=SimpleNamespace(Item=lambda _name: vendor)))
    selection = Selection()
    selection.LogicalLinks = SimpleNamespace(Item=lambda _name: link)
    platform = SimpleNamespace(Type=27, LogicalLinkSelection=selection)

    with pytest.raises(BridgeError) as caught:
        select_interface_channel(_diagnostic_app(platform), "Diagnostic2", "Link", "Vendor", "Interface", 0)

    assert caught.value.error_code == "DIAG_INTERFACE_SELECTION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert caught.value.com_method == failed_step
    assert calls[-1] == failed_step
    assert calls.count(failed_step) == 1
    if failed_step != "Update":
        assert "Update" not in calls


def test_select_vehicle_resolves_update_before_attempting_selection() -> None:
    vehicle = SimpleNamespace(Select=MagicMock())
    db, db_ole = _dynamic_method_object()
    db.__dict__["VehicleSelection"] = SimpleNamespace(Vehicles=SimpleNamespace(Item=lambda _name: vehicle))
    db_ole.GetIDsOfNames.side_effect = RuntimeError(-2147417848, "COM disconnected")
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=db)

    with pytest.raises(BridgeError) as caught:
        select_vehicle(_diagnostic_app(platform), "Diagnostic2", "Vehicle")

    assert caught.value.error_code == "COM_DISCONNECTED"
    assert caught.value.com_method == "Update"
    vehicle.Select.assert_not_called()
    db_ole.Invoke.assert_not_called()


def test_odx_directory_restores_dialog_setting_if_update_resolution_fails() -> None:
    files = SimpleNamespace(Count=0, AddFilesFromDirectory=MagicMock())
    db, db_ole = _dynamic_method_object()
    db.__dict__["DatabaseFiles"] = files
    db_ole.GetIDsOfNames.side_effect = RuntimeError(-2147417848, "COM disconnected")
    settings = _GeneralSettings(True)
    platform = SimpleNamespace(Type=27, GeneralSettings=settings, ActiveDiagnosticsDatabase=db)

    with pytest.raises(BridgeError) as caught:
        add_odx_files_from_directory(_diagnostic_app(platform), "Diagnostic2", r"C:\Diagnostics")

    assert caught.value.error_code == "COM_DISCONNECTED"
    assert caught.value.com_method == "Update"
    assert settings.DisplayStatusInformation is True
    files.AddFilesFromDirectory.assert_not_called()
    db_ole.Invoke.assert_not_called()


def test_select_interface_resolves_update_before_attempting_selection() -> None:
    channel = SimpleNamespace(Select=MagicMock())
    interface = SimpleNamespace(Channels=SimpleNamespace(Item=lambda _index: channel))
    vendor = SimpleNamespace(AvailableInterfaces=SimpleNamespace(Item=lambda _name: interface))
    link = SimpleNamespace(InterfaceSelection=SimpleNamespace(Vendors=SimpleNamespace(Item=lambda _name: vendor)))
    selection, selection_ole = _dynamic_method_object()
    selection.__dict__["LogicalLinks"] = SimpleNamespace(Item=lambda _name: link)
    selection_ole.GetIDsOfNames.side_effect = RuntimeError(-2147417848, "COM disconnected")
    platform = SimpleNamespace(Type=27, LogicalLinkSelection=selection)

    with pytest.raises(BridgeError) as caught:
        select_interface_channel(_diagnostic_app(platform), "Diagnostic2", "Link", "Vendor", "Interface", 0)

    assert caught.value.error_code == "COM_DISCONNECTED"
    assert caught.value.com_method == "Update"
    channel.Select.assert_not_called()
    selection_ole.Invoke.assert_not_called()


def test_list_odx_files_returns_recorded_source_paths() -> None:
    paths = [r"C:\original\Demo.odx", r"C:\original\Job.class"]
    items = [SimpleNamespace(SourcePath=paths[0]), paths[1]]
    files = SimpleNamespace(Count=2, Item=lambda index: items[index])
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=SimpleNamespace(DatabaseFiles=files))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))

    result = list_odx_files(app, "Diagnostic2")

    assert result["files"] == paths
    assert result["count"] == 2


def test_list_odx_files_reports_unreadable_source_path() -> None:
    class File:
        @property
        def SourcePath(self) -> str:  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    files = SimpleNamespace(Count=1, Item=lambda index: File())
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=SimpleNamespace(DatabaseFiles=files))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))

    with pytest.raises(BridgeError) as caught:
        list_odx_files(app, "Diagnostic2")

    assert caught.value.com_method == "SourcePath"


@pytest.mark.parametrize("path", [None, ""])
def test_list_odx_files_rejects_missing_source_path(path: Any) -> None:
    files = SimpleNamespace(Count=1, Item=lambda index: SimpleNamespace(SourcePath=path))
    platform = SimpleNamespace(Type=27, ActiveDiagnosticsDatabase=SimpleNamespace(DatabaseFiles=files))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Item=lambda name: platform)))

    with pytest.raises(BridgeError) as caught:
        list_odx_files(app, "Diagnostic2")

    assert caught.value.error_code == "DIAG_DATABASE_FILE_SOURCE_PATH_INVALID"
    assert caught.value.com_method == "SourcePath"
