@echo off
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PY=%~dp0.venv\Scripts\python.exe"
) else if exist "D:\SCC\proteus-gui-mcp\.venv\Scripts\python.exe" (
    set "PY=D:\SCC\proteus-gui-mcp\.venv\Scripts\python.exe"
) else (
    set "PY=python"
)
echo Running MCP Proteus self-test using %PY%...
"%PY%" "%~dp0test_unified.py"
echo.
pause
