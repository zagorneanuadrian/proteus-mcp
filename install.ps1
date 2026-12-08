<#
.SYNOPSIS
  One-click Windows installer for proteus-mcp.
  Creates a local .venv, installs Python dependencies, verifies Proteus 8 & Arduino CLI detection,
  and optionally registers the server in Antigravity (~/.gemini/config/mcp_config.json).
#>
param(
    [switch]$RegisterAntigravity
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $Root ".venv"
$VenvPy  = Join-Path $VenvDir "Scripts\python.exe"
$Server  = Join-Path $Root "server.py"

Write-Host "==> Setting up proteus-mcp in $Root" -ForegroundColor Cyan

if (-not (Test-Path $VenvPy)) {
    Write-Host "==> Creating Python virtual environment..."
    python -m venv $VenvDir
}

Write-Host "==> Installing dependencies..."
& $VenvPy -m pip install --upgrade pip -q
& $VenvPy -m pip install -r (Join-Path $Root "requirements.txt") -q

Write-Host "==> Checking Proteus 8 & Arduino CLI discovery..."
& $VenvPy -c "import sys; sys.path.insert(0, r'$Root'); import env; print('Proteus:', env.find_proteus_home()); print('Arduino CLI:', env.find_arduino_cli())"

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
Write-Host "Done! MCP client JSON configuration:" -ForegroundColor Green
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
