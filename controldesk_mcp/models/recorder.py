"""Pydantic input models for the recorder domain.

Domain: ControlDesk Main Recorder Management (MF4 file output, signal
        selection, lifecycle control — configure/start/stop).
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from controldesk_mcp.models.base import (
    DictModelMixin,
    ToolInput,
    action_field,
    validate_absolute_path,
)

# ── Enums ────────────────────────────────────────────────────────────────────


class RecordingState(str, Enum):
    """Main recorder operational state (dSPACE.ToolAutomation.ControlDeskNG.RecordingState)."""

    Idling = "Idling"
    WaitingForTrigger = "WaitingForTrigger"
    Running = "Running"


# ── Input models ─────────────────────────────────────────────────────────────


class RecorderMainConfigureInput(ToolInput):
    """Input for recorder_main_configure."""

    base_filename: str = Field(
        description=("Output file name without directory (e.g., 'Recording.mf4'). Must end in '.mf4'."),
        examples=["Recording.mf4", "TestRun.mf4"],
    )
    automatic_naming_enabled: bool = Field(
        default=False,
        description=(
            "Set to True to enable sequential naming (e.g., Recording_010.mf4, Recording_011.mf4). Defaults to False."
        ),
        examples=[False, True],
    )
    automatic_naming_start_index: int = Field(
        default=1,
        description=("Starting counter for sequential naming (e.g., 10 → starts at 010). Defaults to 1."),
        examples=[1, 10],
    )
    automatic_naming_minimum_digits: int = Field(
        default=3,
        description=("Minimum number of digits in the sequential counter (e.g., 3 → '010', '011'). Defaults to 3."),
        examples=[3, 4],
    )
    add_to_experiment_enabled: bool = Field(
        default=False,
        description=(
            "Set to True to automatically add completed MF4 files to the active experiment. Defaults to False."
        ),
        examples=[False, True],
    )
    open_in_data_pool_enabled: bool = Field(
        default=False,
        description=(
            "Set to True to auto-open completed files in the Measurement Data Pool window. Defaults to False."
        ),
        examples=[False, True],
    )
    write_to_file_enabled: bool = Field(
        default=True,
        description=("Set to False for event-based (non-file) recording (advanced use). Defaults to True."),
        examples=[True, False],
    )
    automatic_signal_configuration_enabled: bool = Field(
        default=True,
        description=(
            "If True the recorder automatically adds/removes signals to match the "
            "current measurement signal list. Defaults to True."
        ),
        examples=[True, False],
    )
    description: str = Field(
        default="",
        description=("Optional description stored inside the MF4 recording file. Defaults to empty string."),
        examples=["", "Test run on bench A"],
    )


class RecorderMainAddSignalInput(ToolInput):
    """Input for recorder_main_add_signal."""

    connection_path: str = Field(
        description=(
            "Connection path of the signal to add "
            "(e.g., 'XCP(5ms)://control_out'). "
            "Must exist in the measurement configuration."
        ),
        examples=["XCP(5ms)://control_out", "XCP(100ms)://rpm"],
    )


class RecorderMainRemoveSignalInput(ToolInput):
    """Input for recorder_main_remove_signal."""

    connection_path: str = Field(
        description=(
            "Connection path of the signal to remove "
            "(e.g., 'XCP(5ms)://control_out'). "
            "Must match exactly as shown in recorder_main_list_signals."
        ),
        examples=["XCP(5ms)://control_out"],
    )


class RecorderMainListSignalsInput(ToolInput):
    """Input for recorder_main_list_signals."""

    limit: int = Field(
        default=200,
        ge=1,
        le=1000,
        description="Maximum number of records to return per call.",
    )
    offset: int = Field(
        default=0,
        ge=0,
        description="Zero-based offset for pagination.",
    )


class RecorderMainStartInput(ToolInput):
    """Input for recorder_main_start."""

    with_trigger: bool = Field(
        default=False,
        description=(
            "Set to True to evaluate the main recorder's start and stop conditions, including "
            "trigger rules and the time-limit stop condition. With False, recording starts "
            "immediately and runs until controldesk_recorder_main_stop. Defaults to False."
        ),
        examples=[False, True],
    )
    overwrite_existing: bool = Field(
        default=False,
        description=(
            "Set to True to replace an existing measurement file with the same name. With False, "
            "ControlDesk refuses to start when the target file exists. ControlDesk never appends "
            "to an existing file. Defaults to False."
        ),
        examples=[False, True],
    )
    dry_run: bool = Field(
        default=False,
        description=(
            "When True, checks whether the recorder is already running and returns a "
            "preview without starting it. Use this to preview a start before committing it."
        ),
    )


class RecorderMainStopInput(ToolInput):
    """Input for recorder_main_stop."""

    dry_run: bool = Field(
        default=False,
        description=(
            "When True, checks whether the recorder is currently running and returns a "
            "preview without stopping it. Use this to preview a stop before committing it."
        ),
    )


class RecorderMainGetStateInput(ToolInput):
    """Input for recorder_main_get_state (no parameters required)."""


class RecorderMainInvokeTriggerInput(ToolInput):
    """Input for recorder_main_invoke_trigger (no parameters required)."""


class RecorderMainExportInput(ToolInput):
    """Input for recorder_main_export."""

    full_path: str = Field(
        description=(
            "Absolute file path for the exported recorder configuration file "
            "(e.g., 'C:\\\\Recordings\\\\recorder_config.mf4r'). "
            "Directory must exist and be writable."
        ),
        examples=["C:\\Recordings\\recorder_config.mf4r"],
    )
    overwrite_existing: bool = Field(
        default=False,
        description="If True overwrite an existing file at full_path. Defaults to False.",
        examples=[False, True],
    )

    @field_validator("full_path")
    @classmethod
    def _validate_full_path(cls, v: str) -> str:
        return validate_absolute_path("full_path", v)


class RecorderMainImportSignalsInput(ToolInput):
    """Input for recorder_main_import_signals."""

    full_path: str = Field(
        description=(
            "Absolute file path of a previously exported recorder configuration file "
            "from which signal definitions will be imported."
        ),
        examples=["C:\\Recordings\\recorder_config.mf4r"],
    )

    @field_validator("full_path")
    @classmethod
    def _validate_full_path(cls, v: str) -> str:
        return validate_absolute_path("full_path", v)


# ── Result models (Category B — COM bridge returns raw dicts) ─────────────────


class RecorderConfig(DictModelMixin, BaseModel):
    """Main recorder settings that recorder_main_manage(action='configure') writes."""

    model_config = {"extra": "allow"}
    base_filename: str = Field(description="Output file name (IXaMainRecorder.BaseFileName).")
    automatic_naming_enabled: bool
    automatic_naming_start_index: int = Field(description="Next counter value used for automatic naming.")
    automatic_naming_minimum_digits: int
    add_to_experiment_enabled: bool
    open_in_data_pool_enabled: bool
    write_to_file_enabled: bool
    automatic_signal_configuration_enabled: bool
    description: str


class RecorderMainGetConfigResult(RecorderConfig):
    timestamp_utc: str


class RecorderMainConfigureResult(RecorderConfig):
    configured: bool
    previous: RecorderConfig = Field(
        description="Settings read before this configure; pass them to configure again to restore."
    )
    timestamp_utc: str


class RecorderMainAddSignalResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    added: bool
    connection_path: str
    timestamp_utc: str


class RecorderMainRemoveSignalResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    removed: bool
    connection_path: str
    timestamp_utc: str


class RecorderMainListSignalsResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    total_count: int
    signals: list[dict] = []


class RecorderMainStartResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    started: bool
    base_filename: str | None = Field(description="Configured base filename, or null if unavailable after start.")
    with_trigger: bool
    state: str | None = Field(description="Recorder state observed after start, or null if unavailable.")
    warnings: list[str] = Field(default_factory=list, description="Warnings about unavailable post-start metadata.")
    timestamp_utc: str


class RecorderMainStopResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    stopped: bool
    output_files: list[str] | None = Field(
        default=None,
        description=(
            "Files recorded since the recorder started, attributed when the recorder was observed "
            "Running before the stop; null when attribution is unavailable."
        ),
    )
    last_recorded_files: list[str] | None = Field(
        default=None,
        description="Most recently recorded files after the stop; they may predate this operation.",
    )
    elapsed_time_s: float | None = Field(
        default=None,
        description="Recording duration in seconds reported by ControlDesk; null when unavailable or not acquired.",
    )
    warnings: list[str] = Field(default_factory=list, description="Warnings about file attribution or metadata.")
    timestamp_utc: str


class RecorderMainGetStateResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    state: str
    is_running: bool = Field(
        description="True while recording is running; false while idle or waiting for the start trigger."
    )
    last_recorded_files: list[str] = Field(
        default_factory=list,
        description="Files from the most recent recording, not the configured output filename.",
    )
    elapsed_time_s: float | None = Field(
        default=None,
        description=(
            "Seconds since the current or most recent recording started; null when no acquisition "
            "has occurred or the value is unavailable."
        ),
    )
    warnings: list[str] = Field(default_factory=list, description="Warnings about unreadable metadata.")
    timestamp_utc: str


class RecorderMainInvokeTriggerResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    triggered: bool
    state: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    timestamp_utc: str


class RecorderMainExportResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    exported: bool
    full_path: str
    timestamp_utc: str


class RecorderMainImportSignalsResult(DictModelMixin, BaseModel):
    model_config = {"extra": "allow"}
    imported: bool
    full_path: str
    timestamp_utc: str


# ── Action enums ──────────────────────────────────────────────────────────────


class RecorderQueryAction(str, Enum):
    """Actions for recorder_query read-only tool."""

    get_state = "get_state"
    get_config = "get_config"
    get_condition = "get_condition"


class RecorderMainManageAction(str, Enum):
    """Actions for recorder_main_manage consolidated tool (mutating only)."""

    configure = "configure"
    invoke_trigger = "invoke_trigger"


class RecorderSignalManageAction(str, Enum):
    """Actions for recorder_signal_manage consolidated tool."""

    add_signal = "add_signal"
    remove_signal = "remove_signal"
    list_signals = "list_signals"


class RecorderConfigManageAction(str, Enum):
    """Actions for recorder_config_manage consolidated tool."""

    export = "export"
    import_signals = "import_signals"


# ── Consolidated input models ─────────────────────────────────────────────────


class RecorderQueryInput(ToolInput):
    """Input for recorder_query (read-only actions)."""

    action: RecorderQueryAction = Field(
        default=RecorderQueryAction.get_state,
        description="Query to perform: 'get_state', 'get_config' or 'get_condition'.",
        examples=["get_state", "get_config", "get_condition"],
    )


class RecorderMainManageInput(ToolInput):
    """Input for recorder_main_manage (mutating actions only)."""

    action: RecorderMainManageAction = Field(
        description="Mutation to perform: 'configure' or 'invoke_trigger'.",
        examples=["configure"],
    )

    # configure fields
    base_filename: Optional[str] = action_field(
        RecorderMainConfigureInput, "base_filename", "action='configure' (required)"
    )
    automatic_naming_enabled: bool = action_field(
        RecorderMainConfigureInput, "automatic_naming_enabled", "action='configure'", default=False
    )
    automatic_naming_start_index: int = action_field(
        RecorderMainConfigureInput, "automatic_naming_start_index", "action='configure'", default=1
    )
    automatic_naming_minimum_digits: int = action_field(
        RecorderMainConfigureInput, "automatic_naming_minimum_digits", "action='configure'", default=3
    )
    add_to_experiment_enabled: bool = action_field(
        RecorderMainConfigureInput, "add_to_experiment_enabled", "action='configure'", default=False
    )
    open_in_data_pool_enabled: bool = action_field(
        RecorderMainConfigureInput, "open_in_data_pool_enabled", "action='configure'", default=False
    )
    write_to_file_enabled: bool = action_field(
        RecorderMainConfigureInput, "write_to_file_enabled", "action='configure'", default=True
    )
    automatic_signal_configuration_enabled: bool = action_field(
        RecorderMainConfigureInput, "automatic_signal_configuration_enabled", "action='configure'", default=True
    )
    description: str = action_field(RecorderMainConfigureInput, "description", "action='configure'", default="")


class RecorderSignalManageInput(ToolInput):
    """Input for recorder_signal_manage."""

    action: RecorderSignalManageAction = Field(
        description="Operation to perform: 'add_signal', 'remove_signal', or 'list_signals'.",
        examples=["list_signals", "add_signal"],
    )
    connection_path: Optional[str] = Field(
        default=None,
        description=(
            "Required for action='add_signal' and 'remove_signal'. Connection path of the signal; "
            "recording must not be active."
        ),
        examples=RecorderMainAddSignalInput.model_fields["connection_path"].examples,
    )
    offset: int = action_field(RecorderMainListSignalsInput, "offset", "action='list_signals'", default=0, ge=0)
    limit: int = action_field(
        RecorderMainListSignalsInput, "limit", "action='list_signals'", default=200, ge=1, le=1000
    )


class RecorderConfigManageInput(ToolInput):
    """Input for recorder_config_manage."""

    action: RecorderConfigManageAction = Field(
        description="Operation to perform: 'export' or 'import_signals'.",
        examples=["export"],
    )
    full_path: Optional[str] = Field(
        default=None,
        description=(
            "Required for action='export' and 'import_signals'. Absolute path of the recorder configuration "
            "file to write (export) or read (import_signals)."
        ),
        examples=RecorderMainExportInput.model_fields["full_path"].examples,
    )
    overwrite_existing: bool = action_field(
        RecorderMainExportInput, "overwrite_existing", "action='export'", default=False
    )

    @field_validator("full_path")
    @classmethod
    def _validate_full_path(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return validate_absolute_path("full_path", v)
