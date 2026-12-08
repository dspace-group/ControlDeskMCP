"""python -m benchmark runs offline and measures what tools/list would send."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("click", reason="benchmark extra not installed")
pytest.importorskip("tabulate", reason="benchmark extra not installed")

from click.testing import CliRunner  # noqa: E402

from benchmark.cli import cli  # noqa: E402
from controldesk_mcp.config.toolsets import parse_toolsets  # noqa: E402
from controldesk_mcp.server.app import mcp  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_toolsets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "toolsets", mcp.toolsets)


@pytest.mark.parametrize("toolsets", ["core", "all"])
def test_analyze_reports_the_listed_tools(toolsets: str, tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    result = CliRunner().invoke(
        cli,
        ["--tokenizer", "heuristic", "--toolsets", toolsets, "analyze", "--format", "json", "--output", str(report)],
    )

    assert result.exit_code == 0, result.output
    data = json.loads(report.read_text(encoding="utf-8"))
    mcp.toolsets = parse_toolsets(toolsets)
    assert data["total_tools"] == len(mcp.listed_tools())
    assert data["total_tools"] > 0


def test_unknown_toolset_is_reported() -> None:
    result = CliRunner().invoke(cli, ["--tokenizer", "heuristic", "--toolsets", "can", "domains"])
    assert result.exit_code != 0
