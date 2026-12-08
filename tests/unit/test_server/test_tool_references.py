"""Client-visible text must reference only registered tools and actions."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import controldesk_mcp

_PACKAGE_ROOT = Path(controldesk_mcp.__file__).parent
_DOMAINS = (
    "app|bus|calibration|ecu|experiment|instrument|layout|measurement|platform|project|proposed|recorder|tool|variable"
)
_NAME = rf"(?:controldesk_)?(?:{_DOMAINS})_[a-z0-9_]*[a-z0-9]"
_VERB_REFERENCE = re.compile(rf"\b(?:call|use|via|run|see)\s+`?({_NAME})\b(?!_)", re.IGNORECASE)
_CALL_REFERENCE = re.compile(rf"\b({_NAME})\((?:action\s*=\s*['\"]([a-z_]+)['\"])?")


_LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical"}


def _excluded_nodes(tree: ast.AST) -> set[int]:
    """Docstrings and log-message constants are not shown to MCP clients."""
    nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                nodes.add(id(first.value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_METHODS:
            nodes.update(id(child) for arg in node.args for child in ast.walk(arg))
    return nodes


def _client_visible_strings() -> list[tuple[str, int, str]]:
    strings: list[tuple[str, int, str]] = []
    for path in sorted(_PACKAGE_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        excluded = _excluded_nodes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in excluded:
                strings.append((path.relative_to(_PACKAGE_ROOT).as_posix(), node.lineno, node.value))
    return strings


def _tool_actions(registered_mcp) -> dict[str, set[str] | None]:
    tools: dict[str, set[str] | None] = {}
    for tool in registered_mcp._tool_manager.list_tools():
        actions: set[str] | None = None
        for name, definition in tool.parameters.get("$defs", {}).items():
            if name.endswith("Action") and not name.startswith("Arrange") and "enum" in definition:
                actions = (actions or set()) | set(definition["enum"])
        tools[tool.name.removeprefix("controldesk_")] = actions
    return tools


@pytest.fixture(scope="module")
def registered_mcp():
    import controldesk_mcp.server.registry  # noqa: F401 — side-effect import
    from controldesk_mcp.server.app import mcp

    return mcp


def test_client_visible_text_references_registered_tools_and_actions(registered_mcp) -> None:
    tools = _tool_actions(registered_mcp)
    stale: list[str] = []
    for location, line, text in _client_visible_strings():
        names = [(m.group(1), None) for m in _VERB_REFERENCE.finditer(text)]
        names += [(m.group(1), m.group(2)) for m in _CALL_REFERENCE.finditer(text)]
        for name, action in names:
            short = name.removeprefix("controldesk_")
            if short not in tools:
                stale.append(f"{location}:{line}: unknown tool {name!r}")
            elif action is not None and tools[short] is not None and action not in tools[short]:
                stale.append(f"{location}:{line}: unknown action {short}(action={action!r})")

    assert not stale, "\n".join(sorted(set(stale)))
