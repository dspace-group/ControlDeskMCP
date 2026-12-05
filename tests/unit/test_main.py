from argparse import Namespace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from controldesk_mcp import main as main_module
from controldesk_mcp.config.settings import get_settings
from controldesk_mcp.server import app as app_module


def _no_inspection_args() -> Namespace:
    return Namespace(version=False, list_tools=False, list_resources=False, list_prompts=False)


def test_http_transport_is_refused_with_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(main_module, "_parse_args", _no_inspection_args)
    monkeypatch.setattr(main_module, "get_settings", lambda: SimpleNamespace(mcp_transport="streamable-http"))
    run = Mock()
    monkeypatch.setattr(app_module.mcp, "run", run)

    with pytest.raises(SystemExit) as exc:
        main_module.main()

    assert exc.value.code == main_module.EXIT_UNSUPPORTED_CONFIG
    assert "not supported yet" in capsys.readouterr().err
    run.assert_not_called()


def test_stdio_transport_starts_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "_parse_args", _no_inspection_args)
    monkeypatch.setattr(main_module, "get_settings", lambda: SimpleNamespace(mcp_transport="stdio"))
    run = Mock()
    monkeypatch.setattr(app_module.mcp, "run", run)

    main_module.main()

    run.assert_called_once_with(transport="stdio")


@pytest.mark.parametrize(
    "args", [_no_inspection_args(), Namespace(version=True, list_tools=False, list_resources=False, list_prompts=False)]
)
def test_invalid_settings_stop_with_one_line_each_and_exit_code_2(
    args: Namespace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(main_module, "_parse_args", lambda: args)
    monkeypatch.setenv("CONTROLDESK_TOOLSETS", "core,can")
    monkeypatch.setenv("COM_TIMEOUT_MS", "soon")
    get_settings.cache_clear()
    run = Mock()
    monkeypatch.setattr(app_module.mcp, "run", run)
    try:
        with pytest.raises(SystemExit) as exc:
            main_module.main()
    finally:
        get_settings.cache_clear()

    err = capsys.readouterr().err
    assert exc.value.code == main_module.EXIT_UNSUPPORTED_CONFIG
    assert "Traceback" not in err
    assert "controldesk-mcp: invalid setting CONTROLDESK_TOOLSETS: Unknown toolset 'can'" in err
    assert "controldesk-mcp: invalid setting COM_TIMEOUT_MS: Input should be a valid integer" in err
    assert "Value error" not in err
    run.assert_not_called()


def test_version_prints_the_package_version(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from controldesk_mcp import __version__

    monkeypatch.setattr(
        main_module,
        "_parse_args",
        lambda: Namespace(version=True, list_tools=False, list_resources=False, list_prompts=False),
    )
    with pytest.raises(SystemExit) as exc:
        main_module.main()

    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"controldesk-mcp {__version__}"
