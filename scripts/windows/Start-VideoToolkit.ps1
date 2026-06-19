param(
    [int]$Port = 8001,
    [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PidFile = Join-Path $ProjectRoot ".server.pid"
$LogDir = Join-Path $ProjectRoot "storage\temp"
$LogFile = Join-Path $LogDir "video_toolkit_watchdog.log"
$HealthUrl = "http://$HostAddress`:$Port/health"
$PageUrl = "http://$HostAddress`:$Port/"

function Write-WatchdogLog {
    param([string]$Message)
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -LiteralPath $LogFile -Value "[$timestamp] $Message"
}

function Test-VideoToolkitHealth {
    try {
        $response = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 10
        return ($response.status -eq "ok")
    } catch {
        return $false
    }
}

function Get-PortListeners {
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
}

if (-not (Test-Path -LiteralPath $PythonExe)) {
    Write-WatchdogLog "ERROR: Python virtual environment was not found at $PythonExe. Run install.bat first."
    exit 1
}

if (Test-VideoToolkitHealth) {
    Write-WatchdogLog "OK: service already healthy at $HealthUrl."
    exit 0
}

$listeners = @(Get-PortListeners)
if ($listeners.Count -gt 0) {
    foreach ($listener in $listeners) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
        $commandLine = if ($process) { [string]$process.CommandLine } else { "" }
        $isProjectProcess = $commandLine.Contains($ProjectRoot) -or ($commandLine.Contains("app.main:app") -and $commandLine.Contains("$Port"))

        if ($isProjectProcess) {
            Write-WatchdogLog "WARN: port $Port is held by an unhealthy project process PID $($listener.OwningProcess). Restarting it."
            Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 3
        } else {
            Write-WatchdogLog "ERROR: port $Port is busy by PID $($listener.OwningProcess), not recognized as this project. Service was not started."
            exit 2
        }
    }
}

$listenersAfterStop = @(Get-PortListeners)
if ($listenersAfterStop.Count -gt 0) {
    Write-WatchdogLog "ERROR: port $Port is still busy after restart attempt. Service was not started."
    exit 3
}

New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "storage\inputs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "storage\outputs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "storage\temp") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "outputs") | Out-Null

Write-WatchdogLog "START: launching Video Toolkit at $PageUrl."
$process = Start-Process -FilePath $PythonExe -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", $HostAddress, "--port", "$Port") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru
Set-Content -LiteralPath $PidFile -Value $process.Id -Encoding ASCII
Start-Sleep -Seconds 8

if (Test-VideoToolkitHealth) {
    Write-WatchdogLog "OK: service started successfully as PID $($process.Id) at $HealthUrl."
    exit 0
}

Write-WatchdogLog "ERROR: service launch attempted as PID $($process.Id), but health check failed."
exit 4
