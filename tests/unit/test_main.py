from argparse import Namespace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from controldesk_mcp import main as main_module


def _no_inspection_args() -> Namespace:
    return Namespace(version=False, list_tools=False, list_resources=False, list_prompts=False)


def test_http_transport_is_refused_with_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(main_module, "_parse_args", _no_inspection_args)
    monkeypatch.setattr(main_module, "get_settings", lambda: SimpleNamespace(mcp_transport="streamable-http"))
    run = Mock()
    monkeypatch.setattr(main_module.mcp, "run", run)

    with pytest.raises(SystemExit) as exc:
        main_module.main()

    assert exc.value.code == main_module.EXIT_UNSUPPORTED_CONFIG
    assert "not supported yet" in capsys.readouterr().err
    run.assert_not_called()


def test_stdio_transport_starts_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "_parse_args", _no_inspection_args)
    monkeypatch.setattr(main_module, "get_settings", lambda: SimpleNamespace(mcp_transport="stdio"))
    run = Mock()
    monkeypatch.setattr(main_module.mcp, "run", run)

    main_module.main()

    run.assert_called_once_with(transport="stdio")
