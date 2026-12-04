@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "APP_VENV=%~dp0.venv"
set "PYTHON_CMD="

where py >nul 2>&1
if not errorlevel 1 (
  for /f "delims=" %%P in ('py -3.11 -c "import sys; print(sys.executable)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
  if not defined PYTHON_CMD for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
)
if not defined PYTHON_CMD (
  for /f "delims=" %%P in ('python -c "import sys; print(sys.executable) if sys.version_info >= (3,11) and sys.version_info < (3,13) else sys.exit(1)" 2^>nul') do if not defined PYTHON_CMD set "PYTHON_CMD=%%P"
)
if not defined PYTHON_CMD (
  echo Python 3.11 or 3.12 is required.
  echo Install it from https://www.python.org/downloads/windows/
  pause
  exit /b 1
)

if not exist "%APP_VENV%\Scripts\python.exe" (
  echo Creating local virtual environment...
  "%PYTHON_CMD%" -m venv "%APP_VENV%"
  if errorlevel 1 goto :failed
)
echo Installing pinned dependencies...
"%APP_VENV%\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
"%APP_VENV%\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed
if not exist config.json copy /y config.example.json config.json >nul
echo Setup complete. Run launch.bat to start the GUI.
pause
exit /b 0

:failed
echo Setup failed. Check Python and internet access, then try again.
pause
exit /b 1
