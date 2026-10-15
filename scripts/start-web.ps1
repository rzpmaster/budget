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
. (Join-Path $PSScriptRoot 'service-process.ps1')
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
    Write-Host 'Start the backend in another terminal with scripts/start-api.ps1. Press Ctrl+C to stop.'
    $nodeExecutable = (Get-Command node -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $nextCli = Join-Path $frontendPath 'node_modules/next/dist/bin/next'
    Start-ProjectService -Name web -Executable $nodeExecutable -Arguments @(('"' + $nextCli + '"'), 'dev', '--hostname', '127.0.0.1', '--port', "$Port") -WorkingDirectory $frontendPath
} finally {
    $env:BACKEND_URL = $previousBackendUrl
    Pop-Location
}
