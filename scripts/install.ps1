# Windows bootstrap: venv, package, browser engine.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$python = if ($env:PYTHON) { $env:PYTHON } else { "py" }
if (-not (Get-Command $python -ErrorAction SilentlyContinue)) {
    Write-Error "Python launcher not found. Install Python 3.9+ first."
}

& $python -m venv .venv
& .\.venv\Scripts\Activate.ps1

python -m pip install -U pip
python -m pip install -e ".[render,media]"
python -m playwright install chromium

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "tip: winget install Gyan.FFmpeg  (needed for HLS/DASH video)"
}

Write-Host ""
Write-Host "ready. activate with: .\.venv\Scripts\Activate.ps1"
Write-Host "try: sitegrab --help"
