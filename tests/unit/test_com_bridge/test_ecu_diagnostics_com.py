"""Tests for ControlDesk ECU Diagnostics COM wrappers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from controldesk_mcp.com_bridge.domains.ecu_diagnostics_com import add_odx_files_from_directory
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
    assert result["warnings"] == []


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
    assert "may remain False" in result["warnings"][0]
