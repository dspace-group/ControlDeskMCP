import difflib
import inspect
import json
import types
import typing
from enum import Enum
from functools import wraps
from typing import Any, Callable, Iterable

import anyio
import anyio.lowlevel
from mcp.server import MCPServer as _MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.mcpserver.tools.base import Tool
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata
from mcp.server.request_state import RequestStateBoundary
from mcp.server.subscriptions import ListenHandler
from mcp.shared.exceptions import MCPError
from mcp.shared.subscriptions import ToolsListChanged
from mcp_types import (
    INVALID_PARAMS,
    CallToolResult,
    InputRequiredResult,
    SubscriptionsListenRequestParams,
    SubscriptionsListenResult,
)
from pydantic import BaseModel, ValidationError, create_model
from pydantic_core import to_json

from controldesk_mcp.config.toolsets import ALL_TOOLSETS, TOOLSET_LICENCES, prompt_toolset, toolset_of
from controldesk_mcp.config.toolsets import SETTING_NAME as TOOLSETS_SETTING
from controldesk_mcp.models.base import ToolInputValidationError
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo
from controldesk_mcp.server.observability import record_tool_error

_PARAMS = "params"
_PARAMS_HINT = (
    'This tool takes its arguments inside a "params" object (a JSON object, not a string), for example '
    "{example}. Correct the named parameters using the tool's input schema."
)
_PARAMS_SHAPE_ERRORS = frozenset({"missing", "model_type", "model_attributes_type", "dict_type"})

_CORRECT_PARAMETERS_HINT = "Correct the named parameters using the tool's input schema before retrying."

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


def _params_example(schema: dict[str, Any]) -> str:
    """Return a ``{"params": ...}`` example that uses the tool's own first action, if it has one."""
    definitions = schema.get("$defs", {})
    params = (schema.get("properties") or {}).get(_PARAMS)
    for variant in _schema_variants([params] if isinstance(params, dict) else [], definitions):
        action = (variant.get("properties") or {}).get("action")
        if not isinstance(action, dict):
            continue
        for option in _schema_variants([action], definitions):
            values = option.get("enum")
            if isinstance(values, list) and values and isinstance(values[0], str):
                return json.dumps({_PARAMS: {"action": values[0]}})
            if isinstance(option.get("const"), str):
                return json.dumps({_PARAMS: {"action": option["const"]}})
    return '{"params": {...}}'


def _validation_error_envelope(error: ValidationError, schema: dict[str, Any]) -> ErrorEnvelope:
    details = []
    params_only = set(schema.get("properties") or {}) == {_PARAMS}
    params_misplaced = False
    for item in error.errors(include_input=False, include_url=False):
        loc = tuple(item["loc"])
        if params_only and (
            (item["type"] in _PARAMS_SHAPE_ERRORS and loc == (_PARAMS,))
            or (item["type"] == "extra_forbidden" and len(loc) == 1)
        ):
            # Arguments were sent flat or as a string instead of inside a "params" object.
            params_misplaced = True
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
        recovery_hint=(
            _PARAMS_HINT.format(example=_params_example(schema)) if params_misplaced else _CORRECT_PARAMETERS_HINT
        ),
    )


def _normalize_arguments(arguments: dict[str, Any], schema: dict[str, Any], *, read_only: bool) -> dict[str, Any]:
    """Accept the two argument shapes models commonly send instead of the published one.

    Only for read-only tools: a tool that changes ControlDesk state runs only
    when called in the published shape. For those, the validation error
    explains the ``params`` object instead.

    For read-only tools whose only argument is ``params``:

    - flat arguments (``{"action": "get_state"}``) are wrapped as ``{"params": {...}}``;
    - ``params`` sent as a JSON string is decoded when it holds a JSON object.

    Anything else is returned unchanged, so strict validation still reports it.
    Arguments that already contain ``params`` are never re-wrapped, so a field
    placed beside ``params`` (e.g. a misplaced ``dry_run``) is still rejected.
    """
    properties = schema.get("properties")
    if not read_only or not isinstance(properties, dict) or set(properties) != {_PARAMS}:
        return arguments
    if _PARAMS not in arguments:
        return {_PARAMS: dict(arguments)} if arguments else arguments
    value = arguments[_PARAMS]
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            return arguments
        if isinstance(decoded, dict):
            return {**arguments, _PARAMS: decoded}
    return arguments


class _DomainEnvelopeError(ToolError):
    """Distinguish a domain envelope from other SDK tool failures."""


_UNKNOWN_OUTCOME_HINT = (
    "This tool may have changed ControlDesk state before the failure, so do not retry automatically; "
    "inspect the relevant state first."
)


def _is_read_only(annotations: Any) -> bool:
    if isinstance(annotations, dict):
        return bool(annotations.get("readOnlyHint"))
    return bool(getattr(annotations, "read_only_hint", None))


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


READ_ONLY_SETTING = "CONTROLDESK_READ_ONLY"
TOOLSET_ENABLE_TOOL = "controldesk_toolset_enable"
TOOL_NAME_PREFIX = "controldesk_"
_UNKNOWN_TOOL_MESSAGE = "Unknown tool. Refresh the tool list and select a valid name."
_REMOVED_DISCOVER_MESSAGE = (
    "Unknown tool. The per-domain '_discover' tools were removed; every tool is listed by tools/list "
    "with its full description and input schema."
)


def _suggest_tool_name(name: str, known: list[str], mutating: frozenset[str] = frozenset()) -> str | None:
    """Return the registered tool name *name* most likely meant, or None.

    Catches the two common mistakes: the name without its prefix
    (``measurement_query``) and small misspellings. A misspelling is only
    matched against read-only tools, so a typo never steers a client to a
    different tool that changes ControlDesk state.
    """
    if TOOL_NAME_PREFIX + name in known:
        return TOOL_NAME_PREFIX + name
    candidates = [tool for tool in known if tool not in mutating]
    matches = difflib.get_close_matches(name, candidates, n=1, cutoff=0.8)
    if matches:
        return matches[0]
    matches = difflib.get_close_matches(TOOL_NAME_PREFIX + name, candidates, n=1, cutoff=0.8)
    return matches[0] if matches else None


def _unknown_tool_message(name: str, known: list[str], mutating: frozenset[str] = frozenset()) -> str:
    # Never echo the requested name: it is client input and may end up in logs.
    if name.endswith("_discover"):
        return _REMOVED_DISCOVER_MESSAGE
    suggestion = _suggest_tool_name(name, known, mutating)
    if suggestion is None:
        return _UNKNOWN_TOOL_MESSAGE
    return f"Unknown tool. Did you mean '{suggestion}'? Tool names start with '{TOOL_NAME_PREFIX}'."


_SCHEMA_MAPS = frozenset({"properties", "$defs", "definitions", "patternProperties"})


def _strip_schema_titles(node: Any, *, is_map: bool = False) -> Any:
    """Remove the ``title`` keywords pydantic generates from field and model names.

    They repeat the property name ("Error Code" for ``error_code``) and cost
    about 50 KB across tools/list. Keys inside ``properties``/``$defs`` maps are
    names, not keywords, so a property called ``title`` is kept.
    """
    if isinstance(node, dict):
        if not is_map and isinstance(node.get("title"), str):
            del node["title"]
        for key, value in node.items():
            _strip_schema_titles(value, is_map=not is_map and key in _SCHEMA_MAPS)
    elif isinstance(node, list):
        for value in node:
            _strip_schema_titles(value)
    return node


def _drop_error_envelope_from_output(tool: Tool) -> None:
    """Publish only the success types in the tool's output schema.

    A returned ErrorEnvelope never becomes structured content: the server turns
    it into an ``isError`` result with the envelope as text. Listing it in
    ``outputSchema`` was therefore wrong, and it repeated the same ~2 KB error
    schema in every tool. The ``{"result": ...}`` wrapper the SDK uses is kept,
    so successful structured content keeps its shape.
    """
    metadata = tool.fn_metadata
    if metadata.output_model is None or not metadata.wrap_output:
        return
    annotation = metadata.output_model.model_fields["result"].annotation
    if typing.get_origin(annotation) not in (typing.Union, types.UnionType):
        return
    members = typing.get_args(annotation)
    success = tuple(member for member in members if member is not ErrorEnvelope)
    if len(success) == len(members) or not success:
        return
    result_type = success[0] if len(success) == 1 else typing.Union[success]  # noqa: UP007
    output_model = create_model(metadata.output_model.__name__, result=(result_type, ...))
    rebuilt = FuncMetadata(arg_model=metadata.arg_model, output_model=output_model, wrap_output=True)
    metadata.output_model = rebuilt.output_model
    metadata.output_schema = rebuilt.output_schema


class MCPToolCategory(Enum):
    MAIN = "main"
    ADD_ON = "add_on"
    SEARCH = "search"
    NONE = "none"


def _prompt_error_message(exc: BaseException) -> str:
    """Name the invalid prompt arguments; the SDK's message says only that rendering failed."""
    cause: BaseException | None = exc
    while cause is not None and not isinstance(cause, ValidationError):
        cause = cause.__cause__
    if cause is None:
        return str(exc)
    problems = "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in cause.errors())
    return f"{exc} — invalid argument {problems}"


class MCPServer(_MCPServer):
    """MCPServer with strict argument validation, error envelopes and opt-in output schemas.

    Args:
        output_schemas: Publish each tool's ``outputSchema`` and return
            ``structuredContent``. Off by default: every tool already returns
            its result as JSON text, which is what a model reads, and the
            schemas add about 120 KB to ``tools/list``. Can be changed later
            through the ``output_schemas`` attribute.
        toolsets: Toolsets to list and run (see ``config.toolsets``). Every
            toolset by default; the application passes ``CONTROLDESK_TOOLSETS``.
            Other tools are hidden from ``tools/list`` and refused with
            ``TOOLSET_DISABLED``; prompts for other toolsets are hidden from
            ``prompts/list`` and refused by ``prompts/get``.
        read_only: List and run only tools annotated read-only; others are
            refused with ``READ_ONLY_MODE``. The application passes
            ``CONTROLDESK_READ_ONLY``.

    Toolsets can also be enabled during a session with
    ``controldesk_toolset_enable``, but only for a client that will see the
    result: one with an open ``subscriptions/listen`` stream for tool-list
    changes (protocol 2026-07-28). Clients on earlier protocol versions never
    say whether they re-read the tool list, so for them the tool is not
    listed and toolsets come from ``CONTROLDESK_TOOLSETS`` only.
    """

    def __init__(
        self,
        *args: Any,
        output_schemas: bool = False,
        toolsets: Iterable[str] = ALL_TOOLSETS,
        read_only: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.output_schemas = output_schemas
        self.toolsets = frozenset(toolsets)
        self.read_only = read_only
        self._tool_list_listeners = 0
        if kwargs.get("subscriptions") is not False:
            self._listen_handler = ListenHandler(self._subscriptions)
            self._lowlevel_server.add_request_handler(
                "subscriptions/listen", SubscriptionsListenRequestParams, self._listen
            )

    async def _listen(self, ctx: Any, params: SubscriptionsListenRequestParams) -> SubscriptionsListenResult:
        """Serve ``subscriptions/listen``, counting streams that receive tool-list changes."""
        if not params.notifications.tools_list_changed:
            return await self._listen_handler(ctx, params)
        self._tool_list_listeners += 1
        try:
            if self._tool_list_listeners > 1:
                return await self._listen_handler(ctx, params)
            # The enable tool is listed from now on. The client may have read the tool
            # list before subscribing, so tell it once its stream is registered.
            result: SubscriptionsListenResult | None = None

            async def serve() -> None:
                nonlocal result
                result = await self._listen_handler(ctx, params)

            async with anyio.create_task_group() as task_group:
                task_group.start_soon(serve)
                await anyio.lowlevel.checkpoint()
                await self._subscriptions.publish(ToolsListChanged())
            assert result is not None
            return result
        finally:
            self._tool_list_listeners -= 1

    @property
    def can_enable_toolsets(self) -> bool:
        """True while a client receives tool-list changes, so toolsets enabled now will reach it."""
        return self._tool_list_listeners > 0

    def enable_toolsets(self, names: Iterable[str]) -> list[str]:
        """Enable *names* for this server and return the names of tools that are now listed."""
        before = {tool.name for tool in self.listed_tools()}
        self.toolsets = self.toolsets | frozenset(names)
        return sorted(tool.name for tool in self.listed_tools() if tool.name not in before)

    def _refusal(self, name: str, meta: dict[str, Any] | None, annotations: Any) -> ErrorEnvelope | None:
        """Return why a tool is not offered in this configuration, or None if it is."""
        if name == TOOLSET_ENABLE_TOOL and not self.can_enable_toolsets:
            return ErrorEnvelope(
                error_code="TOOLSET_ENABLE_UNAVAILABLE",
                category="PRECONDITION",
                message="This client does not receive tool-list changes, so tools enabled now would not appear.",
                retryable=False,
                recovery_hint=(
                    f"Tell the user to add the toolset to {TOOLSETS_SETTING} in the server's environment "
                    "and restart the server."
                ),
            )
        toolset = toolset_of(meta)
        if toolset not in self.toolsets:
            licence = TOOLSET_LICENCES[toolset]
            if self.can_enable_toolsets:
                hint = (
                    f"If the user has a {licence} licence, call {TOOLSET_ENABLE_TOOL} with "
                    f'{{"params": {{"toolsets": ["{toolset}"]}}}}, then retry. Otherwise tell the user this '
                    f"needs the '{toolset}' toolset and a {licence} licence."
                )
            else:
                hint = (
                    f"Tell the user this needs the '{toolset}' toolset: add it to {TOOLSETS_SETTING} in the "
                    f"server's environment and restart the server. It requires a {licence} licence."
                )
            return ErrorEnvelope(
                error_code="TOOLSET_DISABLED",
                category="PRECONDITION",
                message=f"This tool is in the '{toolset}' toolset ({licence}), which is not enabled on this server.",
                retryable=False,
                recovery_hint=hint,
            )
        if self.read_only and not _is_read_only(annotations):
            return ErrorEnvelope(
                error_code="READ_ONLY_MODE",
                category="PRECONDITION",
                message="The server runs in read-only mode, and this tool can change ControlDesk state.",
                retryable=False,
                recovery_hint=(
                    f"Tell the user the change was not made. They can make it in ControlDesk, or set "
                    f"{READ_ONLY_SETTING}=false and restart the server."
                ),
            )
        return None

    # ── SDK adapter ───────────────────────────────────────────────────────────
    # This module is the only one allowed to use SDK internals
    # (tests/unit/test_layer_boundaries.py). Other modules use these methods.

    def is_registered_tool(self, name: str) -> bool:
        """True if *name* is a registered tool, whether or not this configuration lists it."""
        return self._tool_manager.get_tool(name) is not None

    def add_outer_middleware(self, middleware: Any) -> None:
        """Insert *middleware* just outside the SDK's request-state boundary, inside OpenTelemetry.

        There it sees every request, including ones the boundary rejects. The
        boundary is found by type, so a change in the SDK's chain fails at
        startup instead of moving the middleware silently.
        """
        for index, existing in enumerate(self.middleware):
            if isinstance(existing, RequestStateBoundary):
                self.middleware.insert(index, middleware)
                return
        raise RuntimeError("The SDK's request-state boundary is not in the middleware chain; check the mcp version.")

    def listed_tools(self) -> list[Tool]:
        """Return the registered tools this configuration offers (toolsets, read-only mode)."""
        return [tool for tool in self._tool_manager.list_tools() if self._is_listed(tool)]

    def _is_listed(self, tool: Any) -> bool:
        return self._refusal(tool.name, tool.meta, tool.annotations) is None

    def listed_prompts(self) -> list[Any]:
        """Return the registered prompts whose toolset is enabled."""
        return [
            prompt for prompt in self._prompt_manager.list_prompts() if prompt_toolset(prompt.name) in self.toolsets
        ]

    async def list_prompts(self):
        """Return the prompts of enabled toolsets, in deterministic name order."""
        listed = {prompt.name for prompt in self.listed_prompts()}
        prompts = [prompt for prompt in await super().list_prompts() if prompt.name in listed]
        prompts.sort(key=lambda prompt: prompt.name)
        return prompts

    async def get_prompt(self, name: str, arguments: dict[str, Any] | None = None, context: Any = None):
        """Render a prompt, refusing one whose toolset is not enabled.

        Errors are invalid-params errors with their message: an unknown name, a
        disabled toolset or an argument that does not validate. Raised as
        ValueError they would reach 2026-07-28 clients as "Internal server error".
        """
        if self._prompt_manager.get_prompt(name) is None:
            raise MCPError(INVALID_PARAMS, f"Unknown prompt: {name}")
        toolset = prompt_toolset(name)
        if toolset not in self.toolsets:
            raise MCPError(
                INVALID_PARAMS,
                f"Prompt '{name}' uses the '{toolset}' toolset ({TOOLSET_LICENCES[toolset]}), which is not "
                f"enabled on this server. Add it to {TOOLSETS_SETTING} and restart the server.",
            )
        try:
            return await super().get_prompt(name, arguments, context)
        except ValueError as exc:
            raise MCPError(INVALID_PARAMS, _prompt_error_message(exc)) from exc

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            registered_tools = self._tool_manager.list_tools()
            known = [registered.name for registered in registered_tools]
            mutating = frozenset(
                registered.name for registered in registered_tools if not _is_read_only(registered.annotations)
            )
            raise MCPError(code=INVALID_PARAMS, message=_unknown_tool_message(name, known, mutating))
        refusal = self._refusal(tool.name, tool.meta, tool.annotations)
        if refusal is not None:
            record_tool_error(refusal.error_code)
            raise ToolError(refusal.model_dump_json())
        schema = tool.parameters
        arguments = _normalize_arguments(arguments, schema, read_only=_is_read_only(tool.annotations))
        try:
            # The SDK validates leniently ("false" -> False, JSON strings -> objects);
            # strict JSON-mode validation enforces the published schema first.
            tool.fn_metadata.arg_model.model_validate_json(to_json(arguments), strict=True)
        except ValidationError as exc:
            record_tool_error("INVALID_ARGUMENT")
            raise ToolError(_validation_error_envelope(exc, schema).model_dump_json()) from exc
        try:
            result = await super().call_tool(name, arguments, context)
            if not self.output_schemas and isinstance(result, CallToolResult) and result.structured_content is not None:
                result = result.model_copy(update={"structured_content": None})
            return result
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
            tool.parameters = _strip_schema_titles(arguments_model.model_json_schema(by_alias=True))
            _drop_error_envelope_from_output(tool)
            if tool.fn_metadata.output_schema is not None:
                _strip_schema_titles(tool.fn_metadata.output_schema)
            return fn

        return register_with_error_handling

    async def list_tools(self):
        """Return the tools this configuration offers, in deterministic name order."""
        tools = [tool for tool in await super().list_tools() if self._is_listed(tool)]
        tools.sort(key=lambda tool: tool.name)
        if not self.output_schemas:
            tools = [tool.model_copy(update={"output_schema": None}) for tool in tools]
        return tools
