param(
    [ValidateSet("none", "cu118", "cu121", "cu124")]
    [string]$Cuda = "none",
    [string]$Model = "yolov8n.pt",
    [switch]$SkipPip
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    $Python = "python"
}

$Arguments = @("scripts\install_yolo.py", "--cuda", $Cuda, "--model", $Model)
if ($SkipPip) {
    $Arguments += "--skip-pip"
}

Push-Location $ProjectRoot
try {
    & $Python @Arguments
}
finally {
    Pop-Location
}
