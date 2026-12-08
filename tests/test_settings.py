"""Tests for the settings module (Layer 1 — Transport & Protocol)."""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError


class TestSettingsDefaults:
    """Verify default values when no environment variables are set."""

    def setup_method(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        get_settings.cache_clear()

    def test_default_transport_is_stdio(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().mcp_transport == "stdio"

    def test_default_server_version_matches_runtime(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp import __version__
        from controldesk_mcp.config.settings import Settings

        monkeypatch.delenv("SERVER_VERSION", raising=False)
        assert Settings(_env_file=None).server_version == __version__

    def test_default_log_level_is_info(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().log_level == "INFO"

    def test_default_com_timeout_is_8000(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().com_timeout_ms == 8_000

    def test_default_launch_timeout_is_30000(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().com_launch_timeout_ms == 30_000

    def test_default_controldesk_version_is_empty(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().controldesk_version == ""

    def test_default_port_is_8000(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().mcp_port == 8000

    def test_default_variable_resolution_cache_ttl_is_300(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().variable_resolution_cache_ttl_seconds == 300.0

    def test_default_variable_resolution_debug_telemetry_is_false(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        assert get_settings().variable_resolution_debug_telemetry is False


class TestSettingsFromEnvironment:
    """Verify environment variable overrides."""

    def setup_method(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        get_settings.cache_clear()

    def teardown_method(self) -> None:
        from controldesk_mcp.config.settings import get_settings

        get_settings.cache_clear()
        for key in (
            "MCP_TRANSPORT",
            "LOG_LEVEL",
            "COM_TIMEOUT_MS",
            "MCP_PORT",
            "VARIABLE_RESOLUTION_CACHE_TTL_SECONDS",
            "VARIABLE_RESOLUTION_DEBUG_TELEMETRY",
        ):
            os.environ.pop(key, None)

    def test_transport_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        s = Settings(mcp_transport="streamable-http")
        assert s.mcp_transport == "streamable-http"

    def test_process_pin_requires_an_explicit_version(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        monkeypatch.setenv("CONTROLDESK_PROCESS_ID", "4128")
        with pytest.raises(ValidationError, match="CONTROLDESK_PROCESS_ID requires CONTROLDESK_VERSION"):
            Settings(_env_file=None, controldesk_version="")
        settings = Settings(_env_file=None, controldesk_version="2026-B")
        assert settings.controldesk_process_id == 4128

    def test_log_level_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        s = Settings(log_level="DEBUG")
        assert s.log_level == "DEBUG"

    def test_invalid_transport_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(mcp_transport="invalid-transport")  # type: ignore[arg-type]

    def test_invalid_log_level_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(log_level="VERBOSE")  # type: ignore[arg-type]

    def test_port_below_range_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(mcp_port=0)

    def test_port_above_range_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(mcp_port=99999)

    def test_empty_version_is_valid(self) -> None:
        """Empty version is valid; auto-detects at connection time."""
        from controldesk_mcp.config.settings import Settings

        s = Settings(controldesk_version="")
        assert s.controldesk_version == ""

    @pytest.mark.parametrize("version", ["1.2.3", "0.1.0-alpha.1", "2.0.0-rc.1+build.004"])
    def test_server_version_accepts_semver(self, version: str) -> None:
        from controldesk_mcp.config.settings import Settings

        assert Settings(server_version=version).server_version == version

    @pytest.mark.parametrize("version", ["", "latest", "1.2", "01.2.3", "1.2.3-alpha.01", "1.2.3+"])
    def test_server_version_rejects_non_semver(self, version: str) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError, match="semantic version"):
            Settings(server_version=version)

    def test_valid_version_format_accepted(self) -> None:
        from controldesk_mcp.config.settings import Settings

        s = Settings(controldesk_version="2026-A")
        assert s.controldesk_version == "2026-A"

    def test_invalid_version_format_raises(self) -> None:
        from pydantic import ValidationError

        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(controldesk_version="ControlDeskNG.Application.2026-A")

    def test_com_timeout_below_minimum_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(com_timeout_ms=100)

    def test_variable_resolution_cache_ttl_override(self) -> None:
        from controldesk_mcp.config.settings import Settings

        s = Settings(variable_resolution_cache_ttl_seconds=30.0)
        assert s.variable_resolution_cache_ttl_seconds == 30.0

    def test_variable_resolution_cache_ttl_below_minimum_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError):
            Settings(variable_resolution_cache_ttl_seconds=-1.0)

    def test_variable_resolution_debug_telemetry_override(self) -> None:
        from controldesk_mcp.config.settings import Settings

        s = Settings(variable_resolution_debug_telemetry=True)
        assert s.variable_resolution_debug_telemetry is True

    @pytest.mark.parametrize("name", ["MCP_DEBUG", "COM_RECONNECT_ATTEMPTS", "TOOL_TTL_ENABLED", "TOOL_TTL_SECONDS"])
    def test_retired_settings_are_ignored(self, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings removed in this release still start the server when left in a client config."""
        from controldesk_mcp.config.settings import Settings

        monkeypatch.setenv(name, "true")
        s = Settings()
        assert not hasattr(s, name.lower())


class TestToolSurfaceSettings:
    """CONTROLDESK_TOOLSETS and CONTROLDESK_READ_ONLY."""

    def test_default_toolsets_is_core(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        monkeypatch.delenv("CONTROLDESK_TOOLSETS", raising=False)  # tests/conftest.py sets "all"
        assert Settings(_env_file=None).controldesk_toolsets == "core"

    def test_toolsets_from_environment_are_normalised(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        monkeypatch.setenv("CONTROLDESK_TOOLSETS", "Diagnostics, bus")
        assert Settings(_env_file=None).controldesk_toolsets == "core,bus,diagnostics"

    def test_all_toolsets(self) -> None:
        from controldesk_mcp.config.settings import Settings

        assert Settings(controldesk_toolsets="all").controldesk_toolsets == "core,ecu,bus,diagnostics"

    def test_unknown_toolset_raises(self) -> None:
        from controldesk_mcp.config.settings import Settings

        with pytest.raises(ValidationError, match="Unknown toolset"):
            Settings(controldesk_toolsets="core,can")

    def test_read_only_defaults_to_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        monkeypatch.delenv("CONTROLDESK_READ_ONLY", raising=False)
        assert Settings(_env_file=None).controldesk_read_only is False

    def test_read_only_from_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from controldesk_mcp.config.settings import Settings

        monkeypatch.setenv("CONTROLDESK_READ_ONLY", "true")
        assert Settings(_env_file=None).controldesk_read_only is True


class TestEnvFiles:
    """Per-user .env in %APPDATA% plus an overriding .env in the working directory."""

    def test_user_file_comes_first_when_appdata_is_set(self, monkeypatch, tmp_path) -> None:
        from controldesk_mcp.config.settings import env_files

        monkeypatch.setenv("APPDATA", str(tmp_path))
        assert env_files() == (tmp_path / "ControlDeskMCP" / ".env", Path(".env"))

    def test_only_working_directory_file_without_appdata(self, monkeypatch) -> None:
        from controldesk_mcp.config.settings import env_files

        monkeypatch.delenv("APPDATA", raising=False)
        assert env_files() == (Path(".env"),)

    def test_working_directory_file_overrides_user_file(self, monkeypatch, tmp_path) -> None:
        from controldesk_mcp.config.settings import Settings, env_files

        for key in ("LOG_LEVEL", "CONTROLDESK_VERSION"):
            monkeypatch.delenv(key, raising=False)
        appdata = tmp_path / "appdata"
        user_dir = appdata / "ControlDeskMCP"
        user_dir.mkdir(parents=True)
        (user_dir / ".env").write_text("LOG_LEVEL=DEBUG\nCONTROLDESK_VERSION=2025-B\n", encoding="utf-8")
        workdir = tmp_path / "work"
        workdir.mkdir()
        (workdir / ".env").write_text("CONTROLDESK_VERSION=2026-A\n", encoding="utf-8")
        monkeypatch.setenv("APPDATA", str(appdata))
        monkeypatch.chdir(workdir)

        settings = Settings(_env_file=env_files())

        assert settings.log_level == "DEBUG"
        assert settings.controldesk_version == "2026-A"

    def test_environment_variable_overrides_files(self, monkeypatch, tmp_path) -> None:
        from controldesk_mcp.config.settings import Settings, env_files

        user_dir = tmp_path / "ControlDeskMCP"
        user_dir.mkdir()
        (user_dir / ".env").write_text("LOG_LEVEL=DEBUG\n", encoding="utf-8")
        monkeypatch.setenv("APPDATA", str(tmp_path))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("LOG_LEVEL", "ERROR")

        assert Settings(_env_file=env_files()).log_level == "ERROR"
