@echo off
setlocal
cd /d "%~dp0"
set "MCCAD_DESKTOP=1"
set "MCCAD_OUT=%LOCALAPPDATA%\Outpace\Workspace"
set "MCCAD_STUDIO_DIR=%MCCAD_OUT%\studio"
set "PYTHONUTF8=1"
set "MCCAD_EXECUTABLE="
"Python\python.exe" -B -u -X utf8 -m mccad.mcp
