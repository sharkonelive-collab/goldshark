@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python "GoldShark_Unified_Agent_V1.16.py" --check-ai
) else (
  py -3 "GoldShark_Unified_Agent_V1.16.py" --check-ai
)
pause
