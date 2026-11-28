import inspect
import json
from enum import Enum
from functools import wraps
from typing import Any, Callable

from mcp.server import MCPServer as _MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo


def _raise_error_envelope(result: Any) -> Any:
    if isinstance(result, ErrorEnvelope):
        message = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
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
            return fn

        return register_with_error_handling

    async def list_tools(self):
        """Return the stable tool surface in deterministic name order."""
        return sorted(await super().list_tools(), key=lambda tool: tool.name)
