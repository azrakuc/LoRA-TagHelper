@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "PYTHON_EXE=%VENV_DIR%\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo Creating the project Python environment...
    py -3 -m venv "%VENV_DIR%" > nul 2>&1
    if errorlevel 1 (
        python -m venv "%VENV_DIR%"
        if errorlevel 1 goto setup_failed
    )
)

echo Installing required packages from requirements.txt...
"%PYTHON_EXE%" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto setup_failed

echo.
echo Setup completed. Run start.bat to launch LoRA-TagHelper.
pause
exit /b 0

:setup_failed
echo.
echo Setup failed. Install Python 3.10 or newer and check your internet connection,
echo then run setup.bat again.
pause
exit /b 1
