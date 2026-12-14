@echo off
chcp 65001 >nul
title RoSubs - subtitrari Genshin (EN -> RO)
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo   Ruleaza mai intai install.bat (o singura data).
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m ro_subs.app
