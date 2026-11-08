@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "PYTHON_EXE=%VENV_DIR%\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo Python environment is not installed.
    echo Run setup.bat once, then run start.bat again.
    pause
    exit /b 1
)

echo Starting LoRA-TagHelper...
"%PYTHON_EXE%" lora-taghelper.py
set "APP_EXIT_CODE=%ERRORLEVEL%"
if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo LoRA-TagHelper exited with code %APP_EXIT_CODE%.
    pause > nul
)
exit /b %APP_EXIT_CODE%
