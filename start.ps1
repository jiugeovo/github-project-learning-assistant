param(
    [switch]$Offline,
    [switch]$OpenBrowser,
    [ValidateRange(1024,65535)][int]$Port = 8000
)
$ErrorActionPreference = 'Stop'
$projectPath = $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Run .\setup.ps1 to install dependencies and build the frontend.'
}
if (-not (Test-Path -LiteralPath (Join-Path $projectPath 'frontend\dist\index.html'))) {
    throw 'Build the frontend first: cd frontend, npm ci, npm run build.'
}
$previousMode = [Environment]::GetEnvironmentVariable('APP_MODE','Process')
$previousWebPort = [Environment]::GetEnvironmentVariable('JIANWEI_WEB_PORT','Process')
$browserJob = $null
try {
    $env:APP_MODE = if ($Offline) { 'offline' } else { 'live' }
    $env:JIANWEI_WEB_PORT = [string]$Port
    $address = "http://127.0.0.1:$Port"
    $existing = $null
    try { $existing = Invoke-RestMethod "$address/api/health" -TimeoutSec 2 } catch { }
    if ($existing.status -eq 'ok' -and $existing.mode -eq $env:APP_MODE) {
        Write-Host "Already running at $address ."
        if ($OpenBrowser) { Start-Process $address }
        return
    }
    if ($existing) { throw "A different service or mode is using port $Port. Choose another port with -Port." }
    if ($OpenBrowser) {
        $browserJob = Start-Job -ArgumentList $address -ScriptBlock {
            param($address)
            for ($attempt = 0; $attempt -lt 60; $attempt++) {
                try {
                    $health = Invoke-RestMethod "$address/api/health" -TimeoutSec 1
                    if ($health.status -eq 'ok') { Start-Process $address; return }
                } catch { }
                Start-Sleep -Milliseconds 500
            }
        }
    }
    Write-Host "Open http://127.0.0.1:$Port . Press Ctrl+C to stop."
    & $pythonPath -m uvicorn app.main:app --app-dir (Join-Path $projectPath 'backend') --host 127.0.0.1 --port $Port --no-access-log
    if ($LASTEXITCODE -ne 0) { throw "Server stopped with exit code $LASTEXITCODE. Check the port and .env settings." }
} finally {
    if ($browserJob) {
        Stop-Job $browserJob -ErrorAction SilentlyContinue
        Remove-Job $browserJob -Force -ErrorAction SilentlyContinue
    }
    [Environment]::SetEnvironmentVariable('APP_MODE', $previousMode, 'Process')
    [Environment]::SetEnvironmentVariable('JIANWEI_WEB_PORT', $previousWebPort, 'Process')
}
