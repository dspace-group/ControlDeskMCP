"""MCP tools for ControlDesk variable read/write management.

Tools implemented (domain: variable management):

  MAIN (always loaded):
    variable_find   — Find a variable by name or path; return full metadata
    variable_read   — Read a variable (scalar/curve/map/array_element/string)
    variable_write  — Write a variable (scalar/array_element/string/curve/map)

  Additional operations:
    GROUP: DISCOVERY
      variable_list              — List ops: list_all, list_array_elements, list_group_variables
    GROUP: PAGE_MANAGEMENT
      data_set_manage            — Page activation: activate_working_page, activate_reference_page
    GROUP: VARIABLE_DESCRIPTIONS
      variable_description_manage — Description ops: list, activate, remove


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.variable_service.
"""

from __future__ import annotations

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.models.variable import (
    DataSetActivateReferencePageResult,
    DataSetActivateWorkingPageResult,
    DataSetManageAction,
    DataSetManageInput,
    VariableDescriptionActivateInput,
    VariableDescriptionActivateResult,
    VariableDescriptionListInput,
    VariableDescriptionListResult,
    VariableDescriptionManageAction,
    VariableDescriptionManageInput,
    VariableDescriptionRemoveInput,
    VariableDescriptionRemoveResult,
    VariableFindInput,
    VariableFindResult,
    VariableListAction,
    VariableListAllResult,
    VariableListArrayElementsInput,
    VariableListArrayElementsResult,
    VariableListGroupVariablesInput,
    VariableListGroupVariablesResult,
    VariableListInput,
    VariableReadArrayElementInput,
    VariableReadArrayElementResult,
    VariableReadCurveInput,
    VariableReadCurveResult,
    VariableReadInput,
    VariableReadMapInput,
    VariableReadMapResult,
    VariableReadScalarInput,
    VariableReadScalarResult,
    VariableReadStringInput,
    VariableReadStringResult,
    VariableReadType,
    VariableWriteAction,
    VariableWriteArrayElementInput,
    VariableWriteArrayElementResult,
    VariableWriteCurveInput,
    VariableWriteCurveResult,
    VariableWriteDryRunResult,
    VariableWriteInput,
    VariableWriteMapInput,
    VariableWriteMapResult,
    VariableWriteScalarInput,
    VariableWriteScalarResult,
    VariableWriteStringInput,
    VariableWriteStringResult,
)
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import variable_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — variable_find ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_variable_find",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Finds one variable by name or full connection path in the active variable description and "
        "returns its type, access, limits and identifiers. Use it before controldesk_variable_read or "
        "controldesk_variable_write to confirm the variable exists and to learn its kind (scalar, curve, "
        "map, array, string), which decides the read_type or action to use. To browse many variables or "
        "groups, use controldesk_variable_list. Before calling: a variable description is active; online "
        "calibration is not needed. Multi-application SDF platforms are searched across all applications;"
        " a name that matches variables in several applications is ambiguous, so use the full connection "
        "path. found=false means no active variable description contains it."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.VARIABLE, ToolGroup.DISCOVERY),
)
async def variable_find(params: VariableFindInput) -> VariableFindResult | ErrorEnvelope:
    return await variable_service.find_variable(params)


# ── Tool 2 — variable_read ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_variable_read",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Reads the value of one variable: scalar, curve, map, array element or string. Use "
        "controldesk_variable_find first if you do not know the variable's kind. read_type: 'scalar' — "
        "Parameter or Measurement value (requires variable_name); 'curve' — axis and function values "
        "(requires variable_name); 'map' — X axis, Y axis and function matrix (requires variable_name); "
        "'array_element' — one element (requires element_path); 'string' — string label or identifier "
        "(requires variable_name). A Parameter read can return host mirrored-memory values, not the "
        "target's, unless the platform is connected and online calibration is started for it; the result "
        "does not say which. Measurement signals may need a running measurement."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.VARIABLE, ToolGroup.READ),
)
async def variable_read(
    params: VariableReadInput,
) -> (
    VariableReadScalarResult
    | VariableReadCurveResult
    | VariableReadMapResult
    | VariableReadArrayElementResult
    | VariableReadStringResult
    | ErrorEnvelope
):
    if params.read_type == VariableReadType.scalar:
        if params.variable_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name is required when read_type='scalar'.",
                recovery_hint=("Set variable_name to the name or connection path of the scalar variable."),
            )
        return await variable_service.read_scalar_variable(
            VariableReadScalarInput(variable_name=params.variable_name, value_format=params.value_format)
        )

    if params.read_type == VariableReadType.curve:
        if params.variable_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name is required when read_type='curve'.",
                recovery_hint=("Set variable_name to the name or connection path of the curve variable."),
            )
        return await variable_service.read_curve_variable(
            VariableReadCurveInput(variable_name=params.variable_name, value_format=params.value_format)
        )

    if params.read_type == VariableReadType.map:
        if params.variable_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name is required when read_type='map'.",
                recovery_hint=("Set variable_name to the name or connection path of the map variable."),
            )
        return await variable_service.read_map_variable(
            VariableReadMapInput(variable_name=params.variable_name, value_format=params.value_format)
        )

    if params.read_type == VariableReadType.array_element:
        if params.element_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="element_path is required when read_type='array_element'.",
                recovery_hint=(
                    "Set element_path to the fully qualified array element path, e.g. 'XCP()://ParamVector[0]'."
                ),
            )
        return await variable_service.read_array_element(
            VariableReadArrayElementInput(element_path=params.element_path, value_format=params.value_format)
        )

    # string
    if params.variable_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="variable_name is required when read_type='string'.",
            recovery_hint=("Set variable_name to the name or connection path of the string variable."),
        )
    return await variable_service.read_string_variable(VariableReadStringInput(variable_name=params.variable_name))


# ── Tool 3 — variable_write ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_variable_write",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Writes a new value to one variable: scalar, array element, string, curve or map. Use "
        "controldesk_variable_find first to check that it is writable and its kind. Actions: 'scalar' "
        "(requires variable_name, value); 'array_element' (requires element_path, value); 'string' "
        "(requires variable_name, value); 'curve' (requires variable_name, function_values; axis_values "
        "optional); 'map' (requires variable_name, function_values as a 2-D list; axis values optional). "
        "To reach the target, the platform must be connected and online calibration started for it; "
        "otherwise only ControlDesk's host mirrored memory changes. written=true means the setter "
        "returned; it does not independently confirm delivery to the target. On two-page devices activate"
        " the working page first (controldesk_variable_data_set_manage). Initialization-only variables "
        "need the real-time application stopped (VARIABLE_APPLICATION_STATE_UNKNOWN when that cannot be "
        "verified). VARIABLE_WRITE_OUTCOME_UNKNOWN means values may have changed: inspect them before "
        "retrying. dry_run=true returns a diff of scalar values without writing."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.VARIABLE, ToolGroup.WRITE),
)
async def variable_write(
    params: VariableWriteInput,
) -> (
    VariableWriteDryRunResult
    | VariableWriteScalarResult
    | VariableWriteArrayElementResult
    | VariableWriteStringResult
    | VariableWriteCurveResult
    | VariableWriteMapResult
    | ErrorEnvelope
):
    # ── Dry-run: read current value and return diff without writing ────────────
    if params.dry_run:
        action = params.action
        if action == VariableWriteAction.array_element:
            name, name_field = params.element_path, "element_path"
        else:
            name, name_field = params.variable_name, "variable_name"
        if action in (VariableWriteAction.curve, VariableWriteAction.map):
            proposed, value_field = params.function_values, "function_values"
        else:
            proposed, value_field = params.value, "value"
        if name is None or proposed is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message=f"{name_field} and {value_field} are required for action='{action.value}' with dry_run=True.",
                recovery_hint=f"Set {name_field} and the proposed {value_field}.",
            )
        if action == VariableWriteAction.string:
            proposed = str(proposed)
        return await variable_service.dry_run_write(
            action=action.value,
            variable_name=name,
            proposed_value=proposed,
            value_format=params.value_format.value,
        )

    action = params.action

    if action == VariableWriteAction.scalar:
        if params.variable_name is None or params.value is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name and value are required for action='scalar'.",
                recovery_hint="Set variable_name and value for the scalar parameter to write.",
            )
        return await variable_service.write_scalar_variable(
            VariableWriteScalarInput(
                variable_name=params.variable_name,
                value=params.value,
                value_format=params.value_format,
            )
        )

    if action == VariableWriteAction.array_element:
        if params.element_path is None or params.value is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="element_path and value are required for action='array_element'.",
                recovery_hint="Set element_path (e.g. 'XCP()://ParamVector[0]') and value.",
            )
        return await variable_service.write_array_element(
            VariableWriteArrayElementInput(
                element_path=params.element_path,
                value=params.value,
                value_format=params.value_format,
            )
        )

    if action == VariableWriteAction.string:
        if params.variable_name is None or params.value is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name and value are required for action='string'.",
                recovery_hint="Set variable_name and value (as string) for the string variable.",
            )
        return await variable_service.write_string_variable(
            VariableWriteStringInput(variable_name=params.variable_name, value=str(params.value))
        )

    if action == VariableWriteAction.curve:
        if params.variable_name is None or params.function_values is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name and function_values are required for action='curve'.",
                recovery_hint=("Set variable_name and function_values (list of floats) for the curve."),
            )
        return await variable_service.write_curve_variable(
            VariableWriteCurveInput(
                variable_name=params.variable_name,
                function_values=params.function_values,
                axis_values=params.axis_values,
                value_format=params.value_format,
            )
        )

    # map
    if params.variable_name is None or params.function_values is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="variable_name and function_values are required for action='map'.",
            recovery_hint=("Set variable_name and function_values (2-D list of floats) for the map."),
        )
    return await variable_service.write_map_variable(
        VariableWriteMapInput(
            variable_name=params.variable_name,
            function_values=params.function_values,
            x_axis_values=params.x_axis_values,
            y_axis_values=params.y_axis_values,
            value_format=params.value_format,
        )
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: DISCOVERY ──────────────────────────────────────────────────────────
# ── Tool 4 — variable_list ────────────────────────────────────────────────────


def _paginate_by_type(result: VariableListAllResult, offset: int, limit: int) -> VariableListAllResult:
    """Paginate the flattened variable list while keeping the by_type grouping per page."""
    flat = [(var_type, entry) for var_type, entries in result.by_type.items() for entry in entries]
    page = paginate(flat, offset, limit)
    by_type: dict[str, list] = {}
    for var_type, entry in page["items"]:
        by_type.setdefault(var_type, []).append(entry)
    page["by_type"] = by_type
    del page["items"]
    return VariableListAllResult(**page)


@mcp.tool(
    name="controldesk_variable_list",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Lists variables of the active variable description: all of them, the elements of one array, or "
        "the variables of one group. To look up a single known variable, use controldesk_variable_find. "
        "Actions: 'list_all' — every variable grouped by type (Parameter, Measurement, Curve, Map and so "
        "on); 'list_array_elements' — the elements of an array (requires variable_name); "
        "'list_group_variables' — variables in a group (group_path, default the root). All actions are "
        "paginated with offset and limit. Before calling: a variable description is active; online "
        "calibration is not required."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.VARIABLE, ToolGroup.DISCOVERY),
)
async def variable_list(
    params: VariableListInput,
) -> VariableListAllResult | VariableListArrayElementsResult | VariableListGroupVariablesResult | ErrorEnvelope:
    if params.action == VariableListAction.list_all:
        result = await variable_service.list_all_variables()
        if isinstance(result, ErrorEnvelope):
            return result
        return _paginate_by_type(result, params.offset, params.limit)

    if params.action == VariableListAction.list_array_elements:
        if params.variable_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_name is required for action='list_array_elements'.",
                recovery_hint=("Set variable_name to the name or connection path of the array variable."),
            )
        result = await variable_service.list_array_elements(
            VariableListArrayElementsInput(
                variable_name=params.variable_name,
                offset=params.offset,
                limit=params.limit,
            )
        )
        if isinstance(result, ErrorEnvelope):
            return result
        return VariableListArrayElementsResult(**paginate(result.model_dump(), params.offset, params.limit, "elements"))

    # list_group_variables
    result = await variable_service.list_group_variables(
        VariableListGroupVariablesInput(
            group_path=params.group_path,
            offset=params.offset,
            limit=params.limit,
        )
    )
    if isinstance(result, ErrorEnvelope):
        return result
    return VariableListGroupVariablesResult(**paginate(result.model_dump(), params.offset, params.limit, "variables"))


# ── GROUP: PAGE_MANAGEMENT ────────────────────────────────────────────────────
# ── Tool 5 — data_set_manage ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_variable_data_set_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Activates data sets on all active variable descriptions that expose them. "
        "Set 'action' to specify which page to activate: "
        "'activate_working_page' — activate the working data set; for devices with separate "
        "reference and working pages, select the working page before writing; "
        "'activate_reference_page' — activate the reference data set for comparison. "
        "Activation may affect multiple platforms. An active variable description and "
        "available data sets are required."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.PAGE_MANAGEMENT),
)
async def data_set_manage(
    params: DataSetManageInput,
) -> DataSetActivateWorkingPageResult | DataSetActivateReferencePageResult | ErrorEnvelope:
    if params.action == DataSetManageAction.activate_working_page:
        return await variable_service.activate_working_page()
    # activate_reference_page
    return await variable_service.activate_reference_page()


# ── GROUP: VARIABLE_DESCRIPTIONS ──────────────────────────────────────────────
# ── Tool 6 — variable_description_manage ─────────────────────────────────────


@mcp.tool(
    name="controldesk_variable_description_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Lists, activates or removes the variable descriptions (A2L, SDF and similar) loaded for a "
        "platform. To load a new file, use controldesk_platform_manage with "
        "action='add_variable_description'. Actions: 'list' — descriptions of a platform, paginated "
        "(requires platform_name); 'activate' — make one the active description (requires platform_name, "
        "variable_description_name; stop online calibration first); 'remove' — remove one (requires "
        "platform_name, variable_description_name; not the active one, and online calibration must not be"
        " running)."
    ),
    annotations=AnnotationInfo(read_only=False),
    meta=MetaInfo(ToolDomain.VARIABLE, ToolGroup.VARIABLE_DESCRIPTIONS),
)
async def variable_description_manage(
    params: VariableDescriptionManageInput,
) -> (
    VariableDescriptionListResult | VariableDescriptionActivateResult | VariableDescriptionRemoveResult | ErrorEnvelope
):
    if params.platform_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="platform_name is required for all controldesk_variable_description_manage actions.",
            recovery_hint="Set platform_name to the name of the platform (e.g., 'XCP').",
        )

    if params.action == VariableDescriptionManageAction.list:
        result = await variable_service.list_variable_descriptions(
            VariableDescriptionListInput(
                platform_name=params.platform_name,
                offset=params.offset,
                limit=params.limit,
            )
        )
        if isinstance(result, ErrorEnvelope):
            return result
        return VariableDescriptionListResult(
            **paginate(result.model_dump(), params.offset, params.limit, "variable_descriptions")
        )

    if params.variable_description_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="variable_description_name is required for activate and remove actions.",
            recovery_hint=("Set variable_description_name to the name of the variable description."),
        )

    if params.action == VariableDescriptionManageAction.activate:
        return await variable_service.activate_variable_description(
            VariableDescriptionActivateInput(
                platform_name=params.platform_name,
                variable_description_name=params.variable_description_name,
            )
        )

    # remove
    return await variable_service.remove_variable_description(
        VariableDescriptionRemoveInput(
            platform_name=params.platform_name,
            variable_description_name=params.variable_description_name,
        )
    )
