#Requires -Version 5.1
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtimePath = Join-Path $projectRoot '.runtime'
$stopped = 0

function Stop-ServiceTree {
    param([int]$ServiceId, [string]$StartedAt, [string]$Executable)
    $service = Get-Process -Id $ServiceId -ErrorAction SilentlyContinue
    if (-not $service) { return }
    # PID reuse must never turn a stale state file into an unrelated process kill.
    if ($service.StartTime.ToUniversalTime().Ticks.ToString() -ne $StartedAt -or $service.Path -ne $Executable) {
        Write-Warning "Skipped changed process $ServiceId."
        return
    }
    & taskkill.exe /PID $ServiceId /T /F
    if ($LASTEXITCODE -ne 0) { throw "Could not stop service process $ServiceId." }
    $script:stopped++
}

if (Test-Path -LiteralPath $runtimePath) {
    foreach ($file in Get-ChildItem -LiteralPath $runtimePath -Filter '*.json' -File) {
        $state = Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
        if ($state.name -notin @('api', 'web')) { continue }
        Stop-ServiceTree -ServiceId $state.processId -StartedAt $state.startedAt -Executable $state.executable
        Remove-Item -LiteralPath $file.FullName -Force -ErrorAction SilentlyContinue
    }
}

# Compatibility with services launched before process tracking was added.
# Match this checkout's executable/Next CLI path; never kill by port or process name alone.
$pythonPath = Join-Path $projectRoot 'backend\.venv\Scripts\python.exe'
$nextPath = Join-Path $projectRoot 'frontend\node_modules\next\dist\bin\next'
foreach ($candidate in Get-CimInstance Win32_Process) {
    if (-not $candidate.CommandLine) { continue }
    $command = $candidate.CommandLine.Replace('/', '\')
    $isApi = $candidate.ExecutablePath -eq $pythonPath -and $command -match '(?i)\s-m\s+uvicorn\s+app\.main:app(?:\s|$)'
    $isWeb = $candidate.Name -eq 'node.exe' -and $command.IndexOf($nextPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and $command -match '(?i)\sdev(?:\s|$)'
    if ($isApi -or $isWeb) {
        $service = Get-Process -Id $candidate.ProcessId -ErrorAction SilentlyContinue
        if ($service) {
            Stop-ServiceTree -ServiceId $service.Id -StartedAt $service.StartTime.ToUniversalTime().Ticks.ToString() -Executable $service.Path
        }
    }
}
Write-Host "Stopped $stopped project service process tree(s)."
