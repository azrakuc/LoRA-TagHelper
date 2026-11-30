@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "PYTHON_EXE=%VENV_DIR%\Scripts\python.exe"

rem An older setup installed the full PySide6 (with WebEngine and other parts this app does not use).
rem It cannot be uninstalled safely: it shares files with PySide6-Essentials, so the environment is rebuilt (#39).
if exist "%PYTHON_EXE%" (
    "%PYTHON_EXE%" -m pip show PySide6 > nul 2>&1
    if not errorlevel 1 (
        echo The Python environment has the full PySide6, which takes much more space than needed.
        echo Rebuilding the environment. Your settings and dictionaries are not affected.
        rmdir /s /q "%VENV_DIR%"
        if exist "%VENV_DIR%" (
            echo Could not delete the .venv folder. Close LoRA-TagHelper and run setup.bat again.
            pause
            exit /b 1
        )
    )
)

if not exist "%PYTHON_EXE%" (
    echo Creating the project Python environment...
    py -3 -m venv "%VENV_DIR%" > nul 2>&1
    if errorlevel 1 (
        python -m venv "%VENV_DIR%"
        if errorlevel 1 goto setup_failed
    )
)

echo Installing required packages from requirements.txt...
rem --no-cache-dir: do not leave the downloaded packages in the pip cache (several hundred MB). #39
"%PYTHON_EXE%" -m pip install --no-cache-dir -r "%~dp0requirements.txt"
if errorlevel 1 goto setup_failed

rem Remove the Qt files this app does not use (Qt Quick/QML, Designer, developer tools; about 100 MB). #42
rem It only takes a moment after the first time. A failure here does not stop the setup.
"%PYTHON_EXE%" "%~dp0tools\trim_qt.py"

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
