<#
.SYNOPSIS
  1-Click installer & Antigravity registrar for proteus-mcp-unified.
  Reuses existing D:\SCC\proteus-gui-mcp\.venv if present (works offline!), or creates a local .venv with -CreateVenv.
#>
param(
    [switch]$RegisterAntigravity,
    [switch]$CreateVenv
)

$ErrorActionPreference = "Stop"
$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$LocalPy = Join-Path $Root ".venv\Scripts\python.exe"
$SharedPy = "D:\SCC\proteus-gui-mcp\.venv\Scripts\python.exe"
$Server  = Join-Path $Root "server.py"

Write-Host "==> Setting up proteus-mcp-unified in $Root" -ForegroundColor Cyan

if ($CreateVenv -or (-not (Test-Path $LocalPy) -and -not (Test-Path $SharedPy))) {
    Write-Host "==> Creating local Python .venv..."
    python -m venv (Join-Path $Root ".venv")
    & $LocalPy -m pip install --upgrade pip -q
    & $LocalPy -m pip install -r (Join-Path $Root "requirements.txt") -q
    $VenvPy = $LocalPy
} elseif (Test-Path $LocalPy) {
    $VenvPy = $LocalPy
} else {
    Write-Host "==> Reusing verified Python environment: $SharedPy" -ForegroundColor Yellow
    $VenvPy = $SharedPy
}

Write-Host "==> Checking Proteus 8 & Arduino CLI discovery..."
& $VenvPy (Join-Path $Root "cli.py") info

if ($RegisterAntigravity) {
    $cfgPath = Join-Path $env:USERPROFILE ".gemini\config\mcp_config.json"
    New-Item -ItemType Directory -Force -Path (Split-Path $cfgPath) | Out-Null
    if (Test-Path $cfgPath) {
        $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
    } else {
        $cfg = [PSCustomObject]@{ mcpServers = [PSCustomObject]@{} }
    }
    if (-not $cfg.mcpServers) {
        $cfg | Add-Member -NotePropertyName mcpServers -NotePropertyValue ([PSCustomObject]@{}) -Force
    }
    $entry = [PSCustomObject]@{
        command = $VenvPy
        args    = @($Server)
    }
    $cfg.mcpServers | Add-Member -NotePropertyName "proteus" -NotePropertyValue $entry -Force
    $cfg | ConvertTo-Json -Depth 10 | Set-Content -Path $cfgPath -Encoding UTF8
    Write-Host "==> Registered 'proteus' MCP server in $cfgPath" -ForegroundColor Green
}

Write-Host ""
Write-Host "Configuratie JSON pentru Antigravity / OpenCode / Cursor:" -ForegroundColor Green
Write-Host @"
{
  "mcpServers": {
    "proteus": {
      "command": "$($VenvPy.Replace('\','\\'))",
      "args": ["$($Server.Replace('\','\\'))"]
    }
  }
}
"@
