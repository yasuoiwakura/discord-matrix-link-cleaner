@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

if /I "%~1"=="debug" (
    set "LOG_LEVEL=DEBUG"
    echo [run] Debug logging enabled via LOG_LEVEL=DEBUG
)

if not exist "%VENV_PY%" goto :create_venv
goto :check_dependencies

:create_venv
echo [setup] Creating virtual environment in .venv ...
if exist "%VENV_DIR%" rmdir /s /q "%VENV_DIR%"
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -m venv "%VENV_DIR%"
    if not errorlevel 1 goto :check_dependencies
    echo [setup] Python 3.12 launcher not available, trying python ...
    if exist "%VENV_DIR%" rmdir /s /q "%VENV_DIR%"
)
where python >nul 2>nul
if errorlevel 1 goto :no_python
python -m venv "%VENV_DIR%"
if errorlevel 1 goto :venv_failed
goto :check_dependencies

:check_dependencies
if not exist "%VENV_PY%" goto :venv_failed
"%VENV_PY%" -c "import discord, nio, dotenv" >nul 2>&1
if not errorlevel 1 goto :check_env
echo [setup] Installing runtime dependencies ...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%~dp0requirements.lock"
if errorlevel 1 goto :deps_failed
goto :check_env

:check_env
if exist "%~dp0.env" goto :run
if not exist "%~dp0.env.example" (
    echo [error] .env is missing and .env.example was not found.
    pause
    exit /b 1
)
copy /Y "%~dp0.env.example" "%~dp0.env" >nul
echo [setup] Created .env from .env.example.
echo [setup] Edit .env and set DISCORD_TOKEN before starting again.
pause
exit /b 1

:run
set "PYTHONPATH=%~dp0src"
set "PYTHONUNBUFFERED=1"
echo [run] Starting youtube-cleaner from %~dp0
"%VENV_PY%" -m linkcleaner
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [error] youtube-cleaner exited with code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%

:no_python
echo [error] Python 3.12 was not found.
echo Install Python 3.12 and try again.
pause
exit /b 1

:venv_failed
echo [error] Could not create the virtual environment.
pause
exit /b 1

:deps_failed
echo [error] Could not install dependencies from requirements.lock.
pause
exit /b 1
