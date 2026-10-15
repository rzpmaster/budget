# Shared process tracking for the local Windows development services.
function Start-ProjectService {
    param([string]$Name, [string]$Executable, [string[]]$Arguments, [string]$WorkingDirectory)
    $runtimePath = Join-Path (Split-Path -Parent $PSScriptRoot) '.runtime'
    New-Item -ItemType Directory -Path $runtimePath -Force | Out-Null
    $service = Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory -NoNewWindow -PassThru
    $statePath = Join-Path $runtimePath "$Name-$($service.Id).json"
    try {
        @{ name = $Name; processId = $service.Id; startedAt = $service.StartTime.ToUniversalTime().Ticks.ToString(); executable = $service.Path } |
            ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
        $service.WaitForExit()
        # A separate stop script may have terminated the process tree.
        if ($service.ExitCode -notin @(0, 1, 130, -1073741510)) {
            Write-Warning "$Name exited with code $($service.ExitCode)."
        }
    } finally {
        if (-not $service.HasExited) {
            & taskkill.exe /PID $service.Id /T /F | Out-Null
        }
        Remove-Item -LiteralPath $statePath -Force -ErrorAction SilentlyContinue
        $service.Dispose()
    }
}
