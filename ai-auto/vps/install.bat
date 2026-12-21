@echo off
cd /d "%~dp0"
py -3 -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
if not exist config.json copy config.example.json config.json
echo Edit config.json before starting.
pause
