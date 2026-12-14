# One-command installer for Windows (PowerShell).
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 -Docker
param([switch]$Docker)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Fail($message) { Write-Host "Error: $message" -ForegroundColor Red; exit 1 }

if ($Docker) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail "Docker is not installed. Run this script without -Docker instead." }
    if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env - fill in your Telegram credentials, then run this again."; exit 1 }
    docker compose build
    Write-Host "Logging in to Telegram inside the container (one time)..."
    docker compose run --rm -it gateway python -m tgbridge login
    docker compose up -d
    Write-Host "Running. Open http://127.0.0.1:8788"
    exit 0
}

$python = $null
foreach ($candidate in @('py', 'python')) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        $version = & $candidate -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]'3.10') { $python = $candidate; break }
    }
}
if (-not $python) { Fail "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH'." }

Write-Host "Using $python ($(& $python --version))"
if (-not (Test-Path .venv)) { & $python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
& .\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
Write-Host "Dependencies installed."

if (-not (Test-Path .env)) {
    Write-Host ""
    Write-Host "Next: your Telegram api_id and api_hash. They are written to .env on this"
    Write-Host "computer only and are never sent anywhere else."
    & .\.venv\Scripts\python.exe -m tgbridge setup
} else {
    Write-Host ".env already exists - keeping it. To change it, delete it and run this again."
}

Write-Host ""
Write-Host "Done. Start it with:   .\run.ps1"
Write-Host "Then open:             http://127.0.0.1:8788"
