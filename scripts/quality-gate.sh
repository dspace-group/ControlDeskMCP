#!/usr/bin/env bash
set -euo pipefail

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: uv is not available on PATH."
  echo "Install: https://docs.astral.sh/uv/getting-started/installation/"
  exit 1
fi

uv sync --extra dev
uv run ruff check controldesk_mcp tests
uv run ruff format --check controldesk_mcp tests
uv run python scripts/validate_mcp_tools.py
uv run python scripts/generate_customer_api_docs.py --check
uv run pytest tests -q -m "not integration" --cov=controldesk_mcp --cov-report=term-missing:skip-covered

echo "Quality gate passed."
