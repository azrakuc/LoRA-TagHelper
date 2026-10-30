@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "PYTHON_EXE=python"
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" set "PYTHON_EXE=%VIRTUAL_ENV%\Scripts\python.exe"
if not defined VIRTUAL_ENV if exist "%~dp0..\.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0..\.venv\Scripts\python.exe"

echo Starting LoRA-TagHelper...
"%PYTHON_EXE%" lora-taghelper.py
set "APP_EXIT_CODE=%ERRORLEVEL%"
if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo LoRA-TagHelper exited with code %APP_EXIT_CODE%.
    pause > nul
)
exit /b %APP_EXIT_CODE%
