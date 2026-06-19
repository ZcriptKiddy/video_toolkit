param(
    [int]$Port = 8001,
    [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$LogDir = Join-Path $ProjectRoot "storage\temp"
$LogFile = Join-Path $LogDir "video_toolkit_watchdog.log"
$HealthUrl = "http://$HostAddress`:$Port/health"
$StartScript = Join-Path $PSScriptRoot "Start-VideoToolkit.ps1"

function Write-WatchdogLog {
    param([string]$Message)
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -LiteralPath $LogFile -Value "[$timestamp] $Message"
}

try {
    $response = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 10
    if ($response.status -eq "ok") {
        Write-WatchdogLog "MONITOR: health check OK at $HealthUrl."
        exit 0
    }
    Write-WatchdogLog "MONITOR: unexpected health response. Calling start script."
} catch {
    Write-WatchdogLog "MONITOR: health check failed. Calling start script. Detail: $($_.Exception.Message)"
}

& $StartScript -Port $Port -HostAddress $HostAddress
exit $LASTEXITCODE
