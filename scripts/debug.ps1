<#
.SYNOPSIS
    Run the ControlDesk MCP server in debug mode with verbose logging.

.DESCRIPTION
    Installs dependencies if needed, then launches the server with
    DEBUG-level logging so you can trace MCP messages and COM calls
    in the terminal. Useful for local development; not for production.

    The server uses the stdio transport, the only one it supports: it
    waits for MCP messages on stdin. To send requests, use the MCP
    Inspector (./scripts/inspect.ps1) or F5 in VS Code instead.

.EXAMPLE
    ./scripts/debug.ps1
#>
param()

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot\..

function Ensure-UvEnvironment {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "ERROR: uv is not available on PATH." -ForegroundColor Red
        Write-Host "Install uv: https://docs.astral.sh/uv/getting-started/installation/" -ForegroundColor Red
        exit 1
    }

    Write-Host "Ensuring uv project environment..." -ForegroundColor Yellow
    uv sync --extra dev
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: uv sync failed." -ForegroundColor Red
        exit 1
    }
}

Write-Host "=== ControlDesk MCP Server - Debug Mode ===" -ForegroundColor Cyan
Write-Host ""

# -- Environment checks -------------------------------------------------------
Ensure-UvEnvironment
$pythonVersion = uv run python --version 2>&1
Write-Host "Python : $pythonVersion"

# -- Debug environment variables ----------------------------------------------
$env:PYTHONPATH = (Get-Location).Path
$env:LOG_LEVEL = "DEBUG"

Write-Host ""
Write-Host "PYTHONPATH : $env:PYTHONPATH"
Write-Host "LOG_LEVEL  : $env:LOG_LEVEL"
Write-Host "Transport  : stdio"
Write-Host ""
Write-Host "Starting server - press Ctrl+C to stop." -ForegroundColor Green
Write-Host ""

# -- Launch -------------------------------------------------------------------
uv run python -m controldesk_mcp
