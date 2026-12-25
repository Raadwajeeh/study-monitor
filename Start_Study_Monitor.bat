@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo Preparing Study Monitor for first use...
    py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist "%PY%" (
    echo Python 3.11 or newer was not found: https://www.python.org/downloads/
    pause
    exit /b 1
)

"%PY%" -c "import PySide6, cv2, mediapipe, argon2, keyring" 2>nul
if errorlevel 1 (
    "%PY%" scripts\setup_environment.py
    if errorlevel 1 (
        echo.
        echo The setup did not finish. Check the internet connection and run this file again.
        pause
        exit /b 1
    )
)

if not exist "models\efficientdet_lite2.tflite" (
    echo Downloading the more accurate detection model...
    "%PY%" scripts\setup_models.py
)

"%PY%" "%~dp0main.py"
if errorlevel 1 (
    echo.
    echo Study Monitor exited with an error.
    pause
)
