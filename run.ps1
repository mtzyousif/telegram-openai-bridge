# Start the gateway from a source checkout on Windows.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONPATH = Join-Path $PSScriptRoot 'src'
if (Test-Path .\.venv\Scripts\python.exe) {
    & .\.venv\Scripts\python.exe -m tgbridge serve @args
} else {
    & python -m tgbridge serve @args
}
