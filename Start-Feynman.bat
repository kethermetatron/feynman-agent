@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "FEYNMAN_HOME=%ROOT_DIR%"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
set "ANONYMIZED_TELEMETRY=False"
set "CHROMA_TELEMETRY=False"

echo ============================================================
echo   Feynman Agent - Open-Source AI Reading Partner for Papers ^& Tutorials
echo ============================================================
echo.

REM 1. Portable Windows bundle runtime (zero system Python required)
if exist "%ROOT_DIR%\runtime\python.exe" (
    echo [OK] Using bundled portable Python runtime...
    "%ROOT_DIR%\runtime\python.exe" -m feynman_agent.launcher %*
    goto :end
)

REM 2. Existing project virtual environment
if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    echo [OK] Using project virtual environment...
    "%ROOT_DIR%\.venv\Scripts\python.exe" -m feynman_agent.launcher %*
    goto :end
)

REM 3. First-run auto-bootstrap from source checkout
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11+ was not found on PATH.
    echo Please download the Windows Portable ZIP from GitHub Releases
    echo or install Python 3.11+ / Conda first.
    pause
    exit /b 1
)

echo [Setup] First run detected. Creating local .venv and installing dependencies...
python -m venv "%ROOT_DIR%\.venv"
if errorlevel 1 (
    echo [ERROR] Failed to create virtual environment.
    pause
    exit /b 1
)

"%ROOT_DIR%\.venv\Scripts\python.exe" -m pip install -e "%ROOT_DIR%"
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Check your network and retry.
    pause
    exit /b 1
)

echo [OK] Installation complete! Launching Feynman Agent...
"%ROOT_DIR%\.venv\Scripts\python.exe" -m feynman_agent.launcher %*

:end
if errorlevel 1 (
    echo.
    echo [Notice] Feynman Agent exited with an error. Press any key to close.
    pause
)
endlocal
