@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo Starting LoRA-TagHelper...
python lora-taghelper.py
if errorlevel 1 (
    echo.
    echo エラーが発生しました。キーを押して終了してください。
    pause > nul
)
