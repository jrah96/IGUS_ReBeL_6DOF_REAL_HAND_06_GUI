@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "APP_VENV=%~dp0.venv"

rem Find a supported system Python. The old launcher only tried py -3.12 and
rem py -3.11, which fails on machines that have another supported version or
rem the newer Windows Python Install Manager.
set "PYTHON_CMD="
where py >nul 2>&1
if not errorlevel 1 (
  for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable) if sys.version_info >= (3,11) else sys.exit(1)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
  if not defined PYTHON_CMD for /f "delims=" %%P in ('py -3.11 -c "import sys; print(sys.executable)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
  if not defined PYTHON_CMD (
    echo No Python 3.11/3.12 runtime is installed.
    echo The Windows Python manager can install Python 3.12 now.
    py install 3.12
    for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
  )
)
if not defined PYTHON_CMD (
  for /f "delims=" %%P in ('python -c "import sys; print(sys.executable) if sys.version_info >= (3,11) else sys.exit(1)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
)
if not defined PYTHON_CMD (
  echo No supported Python runtime was found.
  echo Install Python 3.11 or 3.12 from https://www.python.org/downloads/windows/
  echo Then run this file again.
  pause
  exit /b 1
)

if not exist "%APP_VENV%\Scripts\python.exe" (
  echo No local environment found. Run setup.bat first.
  pause
  exit /b 1
)
"%APP_VENV%\Scripts\python.exe" main.py
if errorlevel 1 pause
