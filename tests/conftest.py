"""Shared test fixtures for the ControlDesk MCP Server test suite."""

import os

# The server lists only the `core` toolset by default (CONTROLDESK_TOOLSETS).
# Most tests cover every tool, so the suite runs with all toolsets; tests of
# the default configuration set toolsets explicitly. Set before any test
# module imports the server, which reads settings once at import.
os.environ.setdefault("CONTROLDESK_TOOLSETS", "all")
