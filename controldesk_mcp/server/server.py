from enum import Enum

from mcp.server import MCPServer as _MCPServer

from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo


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
        return super().tool(
            name=name,
            title=title,
            description=description,
            annotations=annotations,
            icons=icons,
            meta=meta,
            structured_output=structured_output,
        )

    async def list_tools(self):
        """Return the stable tool surface in deterministic name order."""
        return sorted(await super().list_tools(), key=lambda tool: tool.name)
