"""Error handling components for the COM bridge.

Groups all error-related concerns in one place:
  hresult         — HRESULT → exception classifier
  preconditions   — domain-state checks before COM calls
"""

from __future__ import annotations

from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.error_handling.preconditions import (
    check_64bit_process,
    check_calibration_started,
    check_experiment_active,
    check_measurement_not_active,
    check_platform_connected,
)

__all__ = [
    "map_com_error",
    "check_64bit_process",
    "check_calibration_started",
    "check_experiment_active",
    "check_measurement_not_active",
    "check_platform_connected",
]
