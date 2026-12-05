param()

# Runs the layer-boundary rules in tests/unit/test_layer_boundaries.py:
#  - server, tool, resource and prompt code does not import COM-bridge internals;
#  - only controldesk_mcp/server/server.py uses MCP SDK internals.
# The same test runs with the offline suite on every platform.

$ErrorActionPreference = 'Stop'

& uv run pytest tests/unit/test_layer_boundaries.py -q -p no:cacheprovider
if ($LASTEXITCODE -ne 0) {
    Write-Host 'LAYER VIOLATION - see the test output above for the file, line and rule.' -ForegroundColor Red
    exit 1
}

Write-Host 'Layer check passed.' -ForegroundColor Green
