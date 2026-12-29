param(
    [string]$Data = "replays/web-data",
    [int]$Port = 8000,
    [string]$Proxy,
    [switch]$Dev
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $env:GLADAITOR_ADMIN_PASSWORD -or $env:GLADAITOR_ADMIN_PASSWORD.Length -lt 12) {
    throw "Set GLADAITOR_ADMIN_PASSWORD to at least 12 characters before starting."
}
if (-not $env:GLADAITOR_HOST_TOKEN -or $env:GLADAITOR_HOST_TOKEN.Length -lt 32) {
    throw "Set GLADAITOR_HOST_TOKEN to at least 32 characters before starting."
}
if ($Dev -and $Proxy) { throw "Use either -Dev or -Proxy, not both." }
Push-Location $root
try {
    Push-Location web
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Web build failed." }
    } finally { Pop-Location }
    $serverArgs = @($Data, "--web", "web/dist", "--port", "$Port")
    if ($Dev) { $serverArgs += "--dev" }
    if ($Proxy) { $serverArgs += @("--proxy", $Proxy) }
    $python = Join-Path $root ".venv/Scripts/python.exe"
    if (Test-Path -LiteralPath $python) {
        & $python -m gladaitor_server @serverArgs
    } elseif (Get-Command uv -ErrorAction SilentlyContinue) {
        & uv run --frozen gladaitor-server @serverArgs
    } else {
        throw "Install uv or set up the project .venv before starting."
    }
    exit $LASTEXITCODE
} finally { Pop-Location }
