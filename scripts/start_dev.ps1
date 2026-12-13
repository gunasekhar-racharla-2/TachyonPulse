<#
.SYNOPSIS
    Launch TachyonPulse FastAPI backend and React Vite frontend together for local development.

.DESCRIPTION
    Starts the single-worker FastAPI profiling server and Vite frontend dev server from the repository root,
    initializing missing .env files from .env.example if needed, and terminates both processes cleanly on exit.
#>

param(
    [string]$BindHost = "127.0.0.1",
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$BackendPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $BackendPython)) {
    throw "Backend virtualenv Python not found at '$BackendPython'. Create it first: python -m venv backend\.venv && .\backend\.venv\Scripts\pip install -r backend\requirements.txt"
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    throw "Frontend dependencies missing in '$FrontendDir\node_modules'. Run: cd frontend; npm install"
}

# Initialize .env files from .env.example non-destructively when absent.
if (-not (Test-Path (Join-Path $BackendDir ".env")) -and (Test-Path (Join-Path $BackendDir ".env.example"))) {
    Copy-Item (Join-Path $BackendDir ".env.example") (Join-Path $BackendDir ".env")
    Write-Host "Created backend\.env from backend\.env.example" -ForegroundColor Cyan
}
if (-not (Test-Path (Join-Path $FrontendDir ".env")) -and (Test-Path (Join-Path $FrontendDir ".env.example"))) {
    Copy-Item (Join-Path $FrontendDir ".env.example") (Join-Path $FrontendDir ".env")
    Write-Host "Created frontend\.env from frontend\.env.example" -ForegroundColor Cyan
}

$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", $BindHost, "--port", "$BackendPort")
if (-not $NoReload) {
    $uvicornArgs += "--reload"
}

$viteArgs = @("run", "dev", "--", "--host", $BindHost, "--port", "$FrontendPort")

$backendProc = $null
$frontendProc = $null

try {
    Write-Host "Starting TachyonPulse FastAPI backend on http://$($BindHost):$BackendPort ..." -ForegroundColor Cyan
    $backendProc = Start-Process -FilePath $BackendPython -ArgumentList $uvicornArgs -WorkingDirectory $BackendDir -PassThru -NoNewWindow

    Write-Host "Starting TachyonPulse React frontend on http://$($BindHost):$FrontendPort ..." -ForegroundColor Cyan
    $npmCmd = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    if (-not $npmCmd) {
        $npmCmd = "npm"
    }
    $frontendProc = Start-Process -FilePath $npmCmd -ArgumentList $viteArgs -WorkingDirectory $FrontendDir -PassThru -NoNewWindow

    Write-Host ""
    Write-Host "TachyonPulse Dev Stack Running:" -ForegroundColor Green
    Write-Host "  Dashboard : http://$($BindHost):$FrontendPort/"
    Write-Host "  API Docs  : http://$($BindHost):$BackendPort/docs"
    Write-Host "  Health    : http://$($BindHost):$BackendPort/api/v1/health"
    Write-Host "Press Ctrl+C to stop both processes."
    Write-Host ""

    while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
        Start-Sleep -Milliseconds 500
    }
}
finally {
    Write-Host "Shutting down TachyonPulse dev processes..." -ForegroundColor Yellow
    if ($frontendProc -and -not $frontendProc.HasExited) {
        Stop-Process -Id $frontendProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
