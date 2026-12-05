"""Error text names tools by their registered, prefixed names.

Recovery hints and error messages are what a model reads after a failed
call. A tool named without its ``controldesk_`` prefix, or a function that
is not a tool (``connect()``), sends it to a name it cannot call.

Scope: error text outside ``tools/`` and ``prompts/`` — tool descriptions
and prompts are covered separately.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import controldesk_mcp
import controldesk_mcp.server.registry  # noqa: F401  (registers all tools)
from controldesk_mcp.server.app import mcp

PACKAGE = Path(controldesk_mcp.__file__).parent
# Parameter names that look like tool names.
NOT_TOOLS = {"controldesk_version", "controldesk_version_target"}
ERROR_KEYWORDS = {"message", "recovery_hint", "detail"}


def _error_strings(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            targets = [k.value for k in node.keywords if k.arg == "recovery_hint"]
            if fn.endswith("Error") or fn in {"ErrorEnvelope", "build_envelope"}:
                targets += node.args[:1] + [k.value for k in node.keywords if k.arg in ERROR_KEYWORDS]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        yield sub
        elif isinstance(node, ast.Tuple):  # HRESULT map entries
            for sub in node.elts:
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and " " in sub.value:
                    yield sub


def _problems() -> list[str]:
    names = {tool.name for tool in mcp._tool_manager.list_tools()}
    short = {name.removeprefix("controldesk_") for name in names}
    problems = []
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith(("tools/", "prompts/")):
            continue
        for constant in _error_strings(ast.parse(path.read_text(encoding="utf-8"))):
            text, where = constant.value, f"{relative}:{constant.lineno}"
            for ref in re.findall(r"\bcontroldesk_[a-z0-9_]+", text):
                if not ref.startswith("controldesk_mcp") and ref not in names | NOT_TOOLS:
                    problems.append(f"{where}: unknown tool {ref}")
            for ref in re.findall(r"(?<![a-z_])([a-z]+(?:_[a-z0-9]+)+)\b", text):
                if ref in short and not re.search(rf"controldesk_{ref}\b", text):
                    problems.append(f"{where}: {ref} without controldesk_ prefix")
            if re.search(r"\b(connect|startup)\(\)", text):
                problems.append(f"{where}: names a function that is not a tool")
    return problems


def test_error_text_names_registered_tools() -> None:
    problems = _problems()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("module", ["com_bridge/connection.py"])
def test_not_connected_error_names_the_connect_tool(module: str) -> None:
    from controldesk_mcp.com_bridge.connection import ComConnection
    from controldesk_mcp.com_bridge.errors import BridgeConnectionError

    with pytest.raises(BridgeConnectionError) as exc:
        ComConnection().get_app()

    assert "connect()" not in str(exc.value)
    assert "controldesk_app_start_or_attach" in exc.value.recovery_hint
