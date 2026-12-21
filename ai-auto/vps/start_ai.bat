@echo off
cd /d "%~dp0"
if exist STOP (
 echo Remove STOP manually to restart.
 exit /b 1
)
.venv\Scripts\python.exe agent.py
pause
