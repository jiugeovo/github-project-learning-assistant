param(
    [string]$Vsce = 'vsce',
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$manifest = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'package.json') | ConvertFrom-Json
if (-not $OutputPath) {
    $OutputPath = Join-Path $root "data/releases/jianwei-vscode-$($manifest.version).vsix"
}
$destination = [IO.Path]::GetFullPath($OutputPath)
$staging = Join-Path $root "data/build/vscode-$($manifest.version)-$([guid]::NewGuid().ToString('N'))"
$appDir = Join-Path $staging 'backend/app'
New-Item -ItemType Directory -Path $appDir, (Split-Path -Parent $destination) -Force | Out-Null

Push-Location (Join-Path $root 'frontend')
try {
    & npm run build -- --base ./ --outDir (Join-Path $staging 'web')
    if ($LASTEXITCODE -ne 0) { throw '前端构建失败。' }
} finally {
    Pop-Location
}

foreach ($file in @('package.json', 'extension.js', 'backend.js', 'workbench.svg', 'README.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $staging
}
foreach ($file in @('serve_editor.py', 'requirements.lock')) {
    Copy-Item -LiteralPath (Join-Path $root "backend/$file") -Destination (Join-Path $staging 'backend')
}
if (Test-Path -LiteralPath (Join-Path $root 'LICENSE')) {
    Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination $staging
}
Get-ChildItem -LiteralPath (Join-Path $root 'backend/app') -File -Filter '*.py' |
    Copy-Item -Destination $appDir

Push-Location $staging
try {
    & $Vsce package --no-dependencies --allow-missing-repository --skip-license --out $destination
    if ($LASTEXITCODE -ne 0) { throw 'VSIX 打包失败。' }
} finally {
    Pop-Location
}
