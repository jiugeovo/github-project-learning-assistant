param(
    [switch]$Offline,
    [ValidateRange(1024,65535)][int]$Port = 8000
)
$ErrorActionPreference = 'Stop'
$projectPath = $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Run: py -3.12 -m venv .venv; then install backend/requirements.txt.'
}
if (-not (Test-Path -LiteralPath (Join-Path $projectPath 'frontend\dist\index.html'))) {
    throw 'Build the frontend first: cd frontend, npm ci, npm run build.'
}
$previousMode = [Environment]::GetEnvironmentVariable('APP_MODE','Process')
try {
    $env:APP_MODE = if ($Offline) { 'offline' } else { 'live' }
    & $pythonPath -m uvicorn app.main:app --app-dir (Join-Path $projectPath 'backend') --host 127.0.0.1 --port $Port
} finally {
    [Environment]::SetEnvironmentVariable('APP_MODE', $previousMode, 'Process')
}
