import inspect
import json
from enum import Enum
from functools import wraps
from typing import Any, Callable

from mcp.server import MCPServer as _MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, InputRequiredResult
from pydantic import BaseModel, ValidationError
from pydantic_core import to_json

from controldesk_mcp.models.base import ToolInputValidationError
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo
from controldesk_mcp.server.observability import record_tool_error

_SAFE_VALIDATION_MESSAGES = frozenset(
    {
        "missing",
        "extra_forbidden",
        "model_type",
        "model_attributes_type",
        "none_required",
        "bool_type",
        "bool_parsing",
        "int_type",
        "int_parsing",
        "int_from_float",
        "int_parsing_size",
        "float_type",
        "float_parsing",
        "finite_number",
        "string_type",
        "string_sub_type",
        "string_unicode",
        "string_too_short",
        "string_too_long",
        "string_pattern_mismatch",
        "list_type",
        "tuple_type",
        "set_type",
        "dict_type",
        "enum",
        "literal_error",
        "greater_than",
        "greater_than_equal",
        "less_than",
        "less_than_equal",
        "multiple_of",
        "too_short",
        "too_long",
    }
)


def _schema_variants(schemas: list[dict[str, Any]], definitions: dict[str, Any]) -> list[dict[str, Any]]:
    variants = []
    seen: set[int] = set()
    pending = list(schemas)
    while pending:
        schema = pending.pop()
        if id(schema) in seen:
            continue
        seen.add(id(schema))
        variants.append(schema)
        reference = schema.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            target = definitions.get(reference.removeprefix("#/$defs/"))
            if isinstance(target, dict):
                pending.append(target)
        for keyword in ("anyOf", "oneOf", "allOf"):
            branches = schema.get(keyword, [])
            if isinstance(branches, list):
                pending.extend(branch for branch in branches if isinstance(branch, dict))
    return variants


def _validation_location(location: tuple[str | int, ...], error_type: str, schema: dict[str, Any]) -> str:
    definitions = schema.get("$defs", {})
    candidates = [schema]
    parts = []
    for index, part in enumerate(location):
        fields = []
        entries = []
        for candidate in _schema_variants(candidates, definitions):
            properties = candidate.get("properties", {})
            if isinstance(part, str) and isinstance(properties, dict) and part in properties:
                field = properties[part]
                if isinstance(field, dict):
                    fields.append(field)
            additional = candidate.get("additionalProperties")
            if isinstance(part, str) and candidate.get("type") == "object" and isinstance(additional, dict):
                entries.append(additional)
            items = candidate.get("items")
            if isinstance(part, int) and isinstance(items, dict):
                entries.append(items)
        if entries:
            parts.append(str(part) if isinstance(part, int) else "<entry>")
            candidates = entries
        elif fields:
            parts.append(str(part))
            candidates = fields
        elif error_type == "extra_forbidden" and index == len(location) - 1:
            parts.append(str(part))
        else:
            parts.append("<value>")
    return ".".join(parts) or "<arguments>"


def _validation_error_envelope(error: ValidationError, schema: dict[str, Any]) -> ErrorEnvelope:
    details = []
    for item in error.errors(include_input=False, include_url=False):
        location = _validation_location(item["loc"], item["type"], schema)
        cause = item.get("ctx", {}).get("error")
        if item["type"] in _SAFE_VALIDATION_MESSAGES:
            reason = item["msg"]
        elif isinstance(cause, ToolInputValidationError):
            reason = str(cause)
        else:
            reason = "Invalid value; consult the tool input schema."
        details.append(f"{location}: {reason}")
    return ErrorEnvelope(
        error_code="INVALID_ARGUMENT",
        category="INPUT_VALIDATION",
        message="Tool input validation failed.",
        detail="; ".join(details),
        retryable=False,
        recovery_hint="Correct the named parameters using the tool's input schema before retrying.",
    )


class _DomainEnvelopeError(ToolError):
    """Distinguish a domain envelope from other SDK tool failures."""


_UNKNOWN_OUTCOME_HINT = (
    "This tool may have changed ControlDesk state before the failure, so do not retry automatically; "
    "inspect the relevant state first."
)


def _may_change_state(annotations: Any) -> bool:
    if isinstance(annotations, dict):
        return not annotations.get("readOnlyHint") and not annotations.get("idempotentHint")
    return not getattr(annotations, "read_only_hint", None) and not getattr(annotations, "idempotent_hint", None)


def _raise_error_envelope(result: Any, may_change_state: bool) -> Any:
    if isinstance(result, ErrorEnvelope):
        if may_change_state and result.retryable:
            # The failure may have followed a state change, so retrying is not known to be safe.
            hint = f"{_UNKNOWN_OUTCOME_HINT} {result.recovery_hint}".strip()
            result = result.model_copy(update={"retryable": False, "recovery_hint": hint})
        message = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
        record_tool_error(result.error_code)
        raise _DomainEnvelopeError(message)
    return result


def _wrap_error_envelope(fn: Callable[..., Any], may_change_state: bool) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(fn):

        @wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            return _raise_error_envelope(await fn(*args, **kwargs), may_change_state)

        return async_wrapper

    @wraps(fn)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        return _raise_error_envelope(fn(*args, **kwargs), may_change_state)

    return sync_wrapper


class MCPToolCategory(Enum):
    MAIN = "main"
    ADD_ON = "add_on"
    SEARCH = "search"
    NONE = "none"


class MCPServer(_MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            raise MCPError(code=INVALID_PARAMS, message="Unknown tool. Refresh the tool list and select a valid name.")
        schema = tool.parameters
        try:
            # The SDK validates leniently ("false" -> False, JSON strings -> objects);
            # strict JSON-mode validation enforces the published schema first.
            tool.fn_metadata.arg_model.model_validate_json(to_json(arguments), strict=True)
        except ValidationError as exc:
            record_tool_error("INVALID_ARGUMENT")
            raise ToolError(_validation_error_envelope(exc, schema).model_dump_json()) from exc
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc, UnexpectedToolError):
                record_tool_error("TOOL_OUTCOME_UNKNOWN")
                error = ErrorEnvelope(
                    error_code="TOOL_OUTCOME_UNKNOWN",
                    category="SYSTEM",
                    message="Tool execution failed unexpectedly; its outcome is unknown.",
                    retryable=False,
                    recovery_hint="Inspect the relevant ControlDesk state before deciding whether to retry.",
                )
                raise ToolError(error.model_dump_json()) from None
            elif isinstance(exc.__cause__, ValidationError):
                record_tool_error("INVALID_ARGUMENT")
                error = _validation_error_envelope(exc.__cause__, schema)
                raise ToolError(error.model_dump_json()) from exc.__cause__
            elif isinstance(exc.__cause__, _DomainEnvelopeError):
                raise ToolError(str(exc.__cause__)) from None
            else:
                record_tool_error("TOOL_ERROR")
            raise

    def tool(
        self,
        name=None,
        title=None,
        description=None,
        annotations=AnnotationInfo(),
        icons=None,
        meta=None,
        structured_output=None,
        tool_category: MCPToolCategory = MCPToolCategory.NONE,
        lazy_loading: bool = False,
    ):
        """Register tools at startup; category and lazy-loading args remain source-compatible."""
        register = super().tool(
            name=name,
            title=title,
            description=description,
            annotations=annotations,
            icons=icons,
            meta=meta,
            structured_output=structured_output,
        )

        def register_with_error_handling(fn: Callable[..., Any]) -> Callable[..., Any]:
            register(_wrap_error_envelope(fn, _may_change_state(annotations)))
            tool = self._tool_manager.get_tool(name or fn.__name__)
            if tool is None:
                raise RuntimeError("Registered tool could not be found.")
            arguments_model = tool.fn_metadata.arg_model
            params_field = arguments_model.model_fields.get("params")
            params_model = params_field.annotation if params_field is not None else None
            params_optional = (
                isinstance(params_model, type)
                and issubclass(params_model, BaseModel)
                and not any(field.is_required() for field in params_model.model_fields.values())
            )
            if params_optional:
                params_field.default_factory = params_model
            if params_field is not None and not params_field.description:
                params_field.description = (
                    "Arguments for this tool, passed as one object. Fields not listed in its schema are rejected."
                    + (" May be omitted because every field is optional." if params_optional else "")
                )
            # The SDK's outer argument model otherwise silently ignores extra fields.
            arguments_model.model_config = {**arguments_model.model_config, "extra": "forbid"}
            arguments_model.model_rebuild(force=True)
            tool.parameters = arguments_model.model_json_schema(by_alias=True)
            return fn

        return register_with_error_handling

    async def list_tools(self):
        """Return the stable tool surface in deterministic name order."""
        return sorted(await super().list_tools(), key=lambda tool: tool.name)
