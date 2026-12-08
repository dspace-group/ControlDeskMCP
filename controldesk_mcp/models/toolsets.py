"""Models for controldesk_toolset_enable."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from controldesk_mcp.models.base import DictModelMixin, ToolInput

OptionalToolset = Literal["ecu", "bus", "diagnostics"]


class ToolsetEnableInput(ToolInput):
    """Input for controldesk_toolset_enable."""

    toolsets: list[OptionalToolset] = Field(
        min_length=1,
        description=(
            "Toolsets to enable, each needing its ControlDesk licence: 'ecu' (ECU Interface Module: calibration), "
            "'bus' (Bus Navigator: bus logging, monitor, replay), 'diagnostics' (ECU Diagnostics Module)."
        ),
        examples=[["bus"]],
    )


class ToolsetEnableResult(DictModelMixin, BaseModel):
    """Successful response from controldesk_toolset_enable."""

    enabled_toolsets: list[str] = Field(description="Every toolset now enabled on this server.")
    added_tools: list[str] = Field(description="Tools listed from now on; empty if the toolsets were already enabled.")
