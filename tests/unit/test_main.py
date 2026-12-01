from argparse import Namespace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from controldesk_mcp import main as main_module


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_local_http_hosts_are_accepted(host: str) -> None:
    main_module._validate_local_http_host(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "controldesk-host"])
def test_nonlocal_http_hosts_are_rejected(host: str) -> None:
    with pytest.raises(SystemExit, match="restricted to localhost"):
        main_module._validate_local_http_host(host)


def test_http_startup_enables_transport_security(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main_module,
        "_parse_args",
        lambda: Namespace(version=False, list_tools=False, list_resources=False, list_prompts=False),
    )
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: SimpleNamespace(mcp_transport="streamable-http", mcp_host="127.0.0.1", mcp_port=8000),
    )
    run = Mock()
    monkeypatch.setattr(main_module.mcp, "run", run)

    main_module.main()

    run.assert_called_once()
    security = run.call_args.kwargs["transport_security"]
    assert security.enable_dns_rebinding_protection is True


def test_nonlocal_http_bind_does_not_start_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main_module,
        "_parse_args",
        lambda: Namespace(version=False, list_tools=False, list_resources=False, list_prompts=False),
    )
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: SimpleNamespace(mcp_transport="streamable-http", mcp_host="0.0.0.0", mcp_port=8000),
    )
    run = Mock()
    monkeypatch.setattr(main_module.mcp, "run", run)

    with pytest.raises(SystemExit, match="restricted to localhost"):
        main_module.main()

    run.assert_not_called()
