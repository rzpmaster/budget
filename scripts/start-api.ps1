#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$BindAddress = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [string]$PythonPath,
    [switch]$Install,
    [switch]$Reload
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'service-process.ps1')
$backendPath = Join-Path $projectRoot 'backend'
$venvWindows = Join-Path $backendPath '.venv/Scripts/python.exe'
$venvUnix = Join-Path $backendPath '.venv/bin/python'

if ($PythonPath) {
    $pythonExecutable = (Get-Command $PythonPath -CommandType Application -ErrorAction Stop |
        Select-Object -First 1).Source
} elseif (Test-Path -LiteralPath $venvWindows -PathType Leaf) {
    $pythonExecutable = $venvWindows
} elseif (Test-Path -LiteralPath $venvUnix -PathType Leaf) {
    $pythonExecutable = $venvUnix
} else {
    $pythonExecutable = (Get-Command python -CommandType Application -ErrorAction Stop |
        Select-Object -First 1).Source
}

Push-Location -LiteralPath $backendPath
try {
    & $pythonExecutable -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.12 or newer is required. Select it with -PythonPath.'
    }

    if ($Install) {
        if (-not (Test-Path -LiteralPath $venvWindows -PathType Leaf) -and
            -not (Test-Path -LiteralPath $venvUnix -PathType Leaf)) {
            & $pythonExecutable -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw 'Could not create backend/.venv.' }
        }
        if (Test-Path -LiteralPath $venvWindows -PathType Leaf) {
            $pythonExecutable = $venvWindows
        } else {
            $pythonExecutable = $venvUnix
        }
        & $pythonExecutable -m pip install -e .
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    }

    & $pythonExecutable -c 'import fastapi, uvicorn, sqlalchemy, pydantic_settings, cryptography, croniter, bs4'
    if ($LASTEXITCODE -ne 0) {
        throw 'Backend dependencies are missing. Run scripts/start-api.ps1 -Install first.'
    }

    $environmentPath = Join-Path $backendPath '.env'
    if (-not (Test-Path -LiteralPath $environmentPath)) {
        Copy-Item -LiteralPath (Join-Path $backendPath '.env.example') -Destination $environmentPath
    }

    & $pythonExecutable -m app.migrate
    if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed; the server was not started.' }

    Write-Host "Starting backend at http://${BindAddress}:${Port}"
    Write-Host "API documentation: http://${BindAddress}:${Port}/docs"
    Write-Host 'Press Ctrl+C to stop.'
    $serverArguments = @('-m', 'uvicorn', 'app.main:app', '--host', $BindAddress, '--port', "$Port")
    if ($Reload) { $serverArguments += '--reload' }
    Start-ProjectService -Name api -Executable $pythonExecutable -Arguments $serverArguments -WorkingDirectory $backendPath
} finally {
    Pop-Location
}
