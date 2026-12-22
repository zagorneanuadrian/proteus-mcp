@echo off
cd /d "%~dp0"
echo ============================================
echo   MCP Proteus - 1-Click Setup Antigravity
echo ============================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -RegisterAntigravity
echo.
pause
