# start.ps1
# ──────────────────────────────────────────────────────────────────────────────
# Starts the full microservice-discovery demo in separate terminal windows.
#
# Order:
#   1. Service Registry   (port 5000)
#   2. hello-service #1   (port 5001)  – waits 2 s for registry to be ready
#   3. hello-service #2   (port 5002)  – waits 1 s for #1 to be up
#   4. Discovery Client               – waits 1 s, then runs 8 requests
#
# Optional Service Mesh mode  (-Mesh switch):
#   Also launches the sidecar proxy on port 6000.
# ──────────────────────────────────────────────────────────────────────────────
param(
    [switch]$Mesh,
    [string]$Python = ""
)

$Root = $PSScriptRoot
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

if (-not $Python) {
    if (Test-Path $VenvPython) {
        $Python = $VenvPython
    }
    else {
        $Python = "python"
    }
}

function Open-Window {
    param([string]$Title, [string]$Cmd)
    Start-Process powershell -ArgumentList `
        "-NoExit",
        "-Command", "& { `$host.UI.RawUI.WindowTitle = '$Title'; $Cmd }"
}

Write-Host ""
Write-Host "  Microservice Discovery Demo" -ForegroundColor Cyan
Write-Host "  ============================" -ForegroundColor Cyan
Write-Host "  Demo mode: fast failover (12s TTL, 3s heartbeat)" -ForegroundColor Cyan
Write-Host ""

# 1 ── Registry ────────────────────────────────────────────────────────────────
Write-Host "  [1/4] Starting Service Registry  (port 5000) …" -ForegroundColor Yellow
Open-Window "Registry :5000" "cd '$Root'; $Python registry_server.py --heartbeat-timeout 12 --cleanup-interval 2"
Start-Sleep -Seconds 2

# 2 ── Service instance 1 ──────────────────────────────────────────────────────
Write-Host "  [2/4] Starting hello-service #1  (port 5001) …" -ForegroundColor Yellow
Open-Window "Service #1 :5001" "cd '$Root'; $Python hello_service.py --port 5001 --heartbeat-interval 3"
Start-Sleep -Seconds 1

# 3 ── Service instance 2 ──────────────────────────────────────────────────────
Write-Host "  [3/4] Starting hello-service #2  (port 5002) …" -ForegroundColor Yellow
Open-Window "Service #2 :5002" "cd '$Root'; $Python hello_service.py --port 5002 --heartbeat-interval 3"
Start-Sleep -Seconds 1

# 4 ── Optional sidecar proxy ──────────────────────────────────────────────────
if ($Mesh) {
    Write-Host "  [opt] Starting Sidecar Proxy     (port 6000) …" -ForegroundColor Magenta
    Open-Window "Sidecar :6000" "cd '$Root'; $Python sidecar_proxy.py"
    Start-Sleep -Seconds 1
}

# 5 ── Client ──────────────────────────────────────────────────────────────────
Write-Host "  [4/4] Running Discovery Client …" -ForegroundColor Green
Write-Host ""
Set-Location $Root
& $Python discovery_client.py

Write-Host ""
Write-Host "  Done.  Close the other windows to stop the services." -ForegroundColor Cyan
Write-Host ""
