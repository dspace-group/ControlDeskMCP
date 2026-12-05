<#
.SYNOPSIS
    Regenerate MCP customer API artifacts under docs/customer-api.

.DESCRIPTION
    Runs scripts/generate_customer_api_docs.py, which builds the tool,
    resource, resource-template and prompt lists in-process (every toolset,
    with output schemas). No ControlDesk or MCP Inspector is needed.
    Pass -Check to fail instead of writing when the files are out of date,
    as CI does.

.EXAMPLE
    ./scripts/update-customer-api-docs.ps1

.EXAMPLE
    ./scripts/update-customer-api-docs.ps1 -Check
#>
param(
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

$arguments = @('run', 'python', 'scripts/generate_customer_api_docs.py')
if ($Check) {
    $arguments += '--check'
}

& uv @arguments
exit $LASTEXITCODE
