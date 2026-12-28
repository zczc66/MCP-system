@echo off
setlocal
pushd "%~dp0" || exit /b 1
title MCP Project Console
if exist ".venv\Scripts\python.exe" goto launch
echo Preparing Python 3.12 environment...
py -3.12 -m venv .venv 2>nul && goto launch
python -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" || goto missing
python -m venv .venv || goto failed
:launch
".venv\Scripts\python.exe" -X utf8 -m scripts.start_console
if errorlevel 1 goto failed
popd
exit /b 0
:missing
echo Please install Python 3.12 for Windows and enable Add Python to PATH.
:failed
echo Startup failed. Check the message above and the deployment guide.
pause
popd
exit /b 1
