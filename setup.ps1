param([switch]$SkipBrowser)
$ErrorActionPreference = 'Stop'
$projectPath = $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\python.exe'

function Assert-Success([string]$Operation) {
    if ($LASTEXITCODE -ne 0) { throw "$Operation failed (exit $LASTEXITCODE)." }
}

Push-Location $projectPath
try {
    if (-not (Test-Path -LiteralPath $pythonPath)) {
        & py -3.12 -m venv .venv
        Assert-Success 'Create Python environment'
    }
    & $pythonPath -m pip install -r backend/requirements.lock
    Assert-Success 'Install backend dependencies'
    Push-Location (Join-Path $projectPath 'frontend')
    try {
        & npm.cmd ci
        Assert-Success 'Install frontend dependencies'
        & npm.cmd run build
        Assert-Success 'Build frontend'
        if (-not $SkipBrowser -and -not (Test-Path -LiteralPath 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')) {
            & npx.cmd playwright install chromium
            Assert-Success 'Install test browser'
        }
    } finally { Pop-Location }
    $localConfig = Join-Path $projectPath '.env'
    if (-not (Test-Path -LiteralPath $localConfig)) {
        Copy-Item -LiteralPath (Join-Path $projectPath '.env.example') -Destination $localConfig
    }
    Write-Host 'Ready. Configure .env and run .\start.ps1; or run .\start.ps1 -Offline.'
} finally { Pop-Location }
