"""Unit tests for controldesk_mcp.com_bridge.domains.layout_com."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from controldesk_mcp.com_bridge.domains.layout_com import layout_get_info, layout_list
from controldesk_mcp.com_bridge.errors import BridgeError, BridgePreconditionError


class _Layout:
    def __init__(self, name: str, *, active: bool) -> None:
        self.Name = name
        self.Path = f"C:\\Experiments\\Layouts\\{name}.cdl"
        self.Active = active
        self.EditingMode = 1


class _Layouts:
    def __init__(self, *layouts: _Layout) -> None:
        self._layouts = layouts
        self.Count = len(layouts)

    def Item(self, key: int | str) -> _Layout:  # noqa: N802
        if isinstance(key, int):
            return self._layouts[key]
        return next(layout for layout in self._layouts if layout.Name == key)

    def Contains(self, name: str) -> bool:  # noqa: N802
        return any(layout.Name == name for layout in self._layouts)


def _make_app(*layouts: _Layout, last_activated: _Layout) -> SimpleNamespace:
    collection = _Layouts(*layouts)
    return SimpleNamespace(
        LayoutManagement=SimpleNamespace(Layouts=collection, ActiveLayout=last_activated),
    )


def test_layout_list_uses_document_path_and_actual_active_state() -> None:
    last_activated = _Layout("LastActivated", active=False)
    actually_active = _Layout("ActuallyActive", active=True)
    app = _make_app(last_activated, actually_active, last_activated=last_activated)

    result = layout_list(app)

    assert result == [
        {
            "name": "LastActivated",
            "file_path": "C:\\Experiments\\Layouts\\LastActivated.cdl",
            "is_open": True,
            "is_active": False,
            "editing_mode": "Runtime",
        },
        {
            "name": "ActuallyActive",
            "file_path": "C:\\Experiments\\Layouts\\ActuallyActive.cdl",
            "is_open": True,
            "is_active": True,
            "editing_mode": "Runtime",
        },
    ]


def test_layout_get_info_uses_layout_document_active_property() -> None:
    last_activated = _Layout("LastActivated", active=False)
    actually_active = _Layout("ActuallyActive", active=True)
    app = _make_app(last_activated, actually_active, last_activated=last_activated)

    result = layout_get_info(app, "ActuallyActive")

    assert result == {
        "name": "ActuallyActive",
        "file_path": "C:\\Experiments\\Layouts\\ActuallyActive.cdl",
        "is_open": True,
        "is_active": True,
        "editing_mode": "Runtime",
    }


def test_layout_get_info_accepts_item_identifiers_not_recognized_by_contains() -> None:
    layout = _Layout("ActuallyActive", active=True)

    class _PathAddressableLayouts(_Layouts):
        def Item(self, key: int | str) -> _Layout:  # noqa: N802
            if key == layout.Path:
                return layout
            return super().Item(key)

        def Contains(self, name: str) -> bool:  # noqa: N802
            return False

    app = SimpleNamespace(
        LayoutManagement=SimpleNamespace(Layouts=_PathAddressableLayouts(layout)),
    )

    result = layout_get_info(app, layout.Path)

    assert result["name"] == "ActuallyActive"
    assert result["file_path"] == layout.Path


def test_layout_get_info_reports_missing_layout_after_item_and_contains_miss() -> None:
    app = _make_app(last_activated=_Layout("OpenLayout", active=True))

    with pytest.raises(BridgePreconditionError) as error:
        layout_get_info(app, "MissingLayout")

    assert error.value.error_code == "BRIDGE_LAYOUT_NOT_FOUND"


def test_layout_get_info_fails_when_active_state_cannot_be_read() -> None:
    class _UnreadableActive(_Layout):
        @property
        def Active(self) -> bool:  # noqa: N802
            raise RuntimeError("active state unavailable")

        @Active.setter
        def Active(self, value: bool) -> None:  # noqa: N802
            pass

    layout = _UnreadableActive("Layout", active=False)
    app = _make_app(layout, last_activated=layout)

    with pytest.raises(BridgeError):
        layout_get_info(app, "Layout")


def test_layout_get_info_maps_collection_errors_instead_of_reporting_not_found() -> None:
    class _UnavailableLayouts(_Layouts):
        def Contains(self, name: str) -> bool:  # noqa: N802
            raise RuntimeError("layout collection unavailable")

    app = SimpleNamespace(
        LayoutManagement=SimpleNamespace(Layouts=_UnavailableLayouts()),
    )

    with pytest.raises(BridgeError) as error:
        layout_get_info(app, "Layout")

    assert error.value.error_code != "BRIDGE_LAYOUT_NOT_FOUND"


def test_layout_get_info_preserves_item_error_when_contains_says_present() -> None:
    class _ItemFailureLayouts(_Layouts):
        def Item(self, key: int | str) -> _Layout:  # noqa: N802
            raise RuntimeError("layout item failed")

        def Contains(self, name: str) -> bool:  # noqa: N802
            return True

    app = SimpleNamespace(
        LayoutManagement=SimpleNamespace(Layouts=_ItemFailureLayouts()),
    )

    with pytest.raises(BridgeError) as error:
        layout_get_info(app, "Layout")

    assert error.value.error_code != "BRIDGE_LAYOUT_NOT_FOUND"
    assert error.value.com_method == "Item"
