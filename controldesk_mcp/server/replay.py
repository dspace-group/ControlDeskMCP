"""Side-effect-safe replay of recorded tool calls.

Invocation logs store only keyed input hashes, so they cannot be replayed.
This helper replays an explicitly supplied, ordered list of tool calls through
the MCP client path of an in-process server. A call is executed only when it
cannot mutate state: the tool publishes ``readOnlyHint: true``, or the call
requests ``params.dry_run: true`` (unknown fields are rejected before dispatch,
so tools without previews cannot run). Every other call is skipped and
reported, never executed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from mcp import Client

from controldesk_mcp.server.server import MCPServer

ReplayStatus = Literal["executed", "skipped_side_effect", "skipped_unknown_tool", "skipped_invalid_record"]


@dataclass(frozen=True)
class ReplayCall:
    """One recorded tool call."""

    tool: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReplayOutcome:
    """Result of replaying one recorded call, in record order."""

    index: int
    tool: str
    status: ReplayStatus
    is_error: bool | None = None
    structured_content: Any = None
    text: str | None = None


def _is_dry_run(arguments: Mapping[str, Any]) -> bool:
    params = arguments.get("params")
    return isinstance(params, Mapping) and params.get("dry_run") is True


async def replay_calls(
    server: MCPServer,
    calls: Iterable[ReplayCall],
    *,
    mode: str = "auto",
) -> list[ReplayOutcome]:
    """Replay ``calls`` in order, executing only side-effect-free calls.

    Annotations are hints, so only use servers whose read-only annotations are
    verified (this repository's tool surface tests them) and backends that are
    safe to query, such as mocks.
    """
    if not isinstance(server, MCPServer):
        raise TypeError("replay_calls requires an in-process MCPServer")

    outcomes: list[ReplayOutcome] = []
    async with Client(server, mode=mode) as client:
        read_only = {
            tool.name: bool(tool.annotations and tool.annotations.read_only_hint)
            for tool in (await client.list_tools()).tools
        }
        for index, call in enumerate(calls):
            if not isinstance(call, ReplayCall) or not isinstance(call.arguments, Mapping):
                outcomes.append(ReplayOutcome(index, str(getattr(call, "tool", "")), "skipped_invalid_record"))
                continue
            if call.tool not in read_only:
                outcomes.append(ReplayOutcome(index, call.tool, "skipped_unknown_tool"))
                continue
            if not (read_only[call.tool] or _is_dry_run(call.arguments)):
                outcomes.append(ReplayOutcome(index, call.tool, "skipped_side_effect"))
                continue
            result = await client.call_tool(call.tool, dict(call.arguments))
            text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
            outcomes.append(
                ReplayOutcome(index, call.tool, "executed", bool(result.is_error), result.structured_content, text)
            )
    return outcomes
