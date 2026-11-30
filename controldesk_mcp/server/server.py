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
from pydantic import ValidationError

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo
from controldesk_mcp.server.observability import record_tool_error


def _raise_error_envelope(result: Any) -> Any:
    if isinstance(result, ErrorEnvelope):
        message = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
        record_tool_error(result.error_code)
        raise ToolError(message)
    return result


def _wrap_error_envelope(fn: Callable[..., Any]) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(fn):

        @wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            return _raise_error_envelope(await fn(*args, **kwargs))

        return async_wrapper

    @wraps(fn)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        return _raise_error_envelope(fn(*args, **kwargs))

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
        if self._tool_input_schema(name) is None:
            raise MCPError(code=INVALID_PARAMS, message="Unknown tool. Refresh the tool list and select a valid name.")
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc, UnexpectedToolError):
                record_tool_error("INTERNAL_ERROR")
            elif isinstance(exc.__cause__, ValidationError):
                record_tool_error("INVALID_ARGUMENT")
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
            register(_wrap_error_envelope(fn))
            tool = self._tool_manager.get_tool(name or fn.__name__)
            if tool is None:
                raise RuntimeError("Registered tool could not be found.")
            arguments_model = tool.fn_metadata.arg_model
            # The SDK's outer argument model otherwise silently ignores extra fields.
            arguments_model.model_config = {**arguments_model.model_config, "extra": "forbid"}
            arguments_model.model_rebuild(force=True)
            tool.parameters = arguments_model.model_json_schema(by_alias=True)
            return fn

        return register_with_error_handling

    async def list_tools(self):
        """Return the stable tool surface in deterministic name order."""
        return sorted(await super().list_tools(), key=lambda tool: tool.name)
