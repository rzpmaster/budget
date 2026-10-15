#Requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 3000,
    [string]$BackendUrl,
    [switch]$Install
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendPath = Join-Path $projectRoot 'frontend'
$npmName = if ($env:OS -eq 'Windows_NT') { 'npm.cmd' } else { 'npm' }
$npmExecutable = (Get-Command $npmName -CommandType Application -ErrorAction Stop |
    Select-Object -First 1).Source
$previousBackendUrl = $env:BACKEND_URL
Push-Location -LiteralPath $frontendPath
try {
    if ($BackendUrl) { $env:BACKEND_URL = $BackendUrl.TrimEnd('/') }
    if ($Install) {
        if (Test-Path -LiteralPath 'package-lock.json') { & $npmExecutable ci }
        else { & $npmExecutable install }
        if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
    }
    if (-not (Test-Path -LiteralPath 'node_modules/next/package.json')) {
        throw 'Frontend dependencies are missing. Run scripts/start-web.ps1 -Install first.'
    }
    Write-Host "Frontend: http://127.0.0.1:${Port}"
    Write-Host 'Start the backend in another terminal with scripts/start.ps1. Press Ctrl+C to stop.'
    & $npmExecutable run dev -- --port "$Port"
    if ($LASTEXITCODE -notin @(0, 130)) { throw "Frontend exited with code $LASTEXITCODE." }
} finally {
    $env:BACKEND_URL = $previousBackendUrl
    Pop-Location
}
