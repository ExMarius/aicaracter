@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title RoSubs - instalare
cd /d "%~dp0"

echo.
echo   ============================================
echo     RoSubs - subtitrari Genshin in romana
echo     instalare pe Windows (o singura data)
echo   ============================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set PY=py -3
) else (
    where python >nul 2>nul
    if !errorlevel!==0 (
        set PY=python
    ) else (
        echo   [!] Python nu este instalat.
        echo.
        echo   1. Deschide https://www.python.org/downloads/windows/
        echo   2. Descarca "Windows installer (64-bit)" pentru Python 3.12
        echo   3. La instalare BIFEAZA "Add python.exe to PATH"
        echo   4. Ruleaza din nou acest fisier.
        echo.
        start https://www.python.org/downloads/windows/
        pause
        exit /b 1
    )
)

%PY% -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)"
if errorlevel 1 (
    echo   [!] Ai nevoie de Python 3.10 sau mai nou.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo   [1/3] Creez mediul Python local (.venv)...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo   [!] Nu am putut crea mediul Python.
        pause
        exit /b 1
    )
) else (
    echo   [1/3] Mediul Python exista deja.
)

echo   [2/3] Instalez pachetele necesare (poate dura 2-5 minute)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo   [!] Instalarea pachetelor a esuat. Verifica internetul si reincearca.
    pause
    exit /b 1
)

echo   [3/3] Verific instalarea...
".venv\Scripts\python.exe" -c "from rapidocr import RapidOCR; import mss, requests, PIL; print('   OCR si captura de ecran: OK')"
if errorlevel 1 (
    echo   [!] Verificarea a esuat.
    pause
    exit /b 1
)

echo.
echo   Gata! Porneste jocul si apoi dublu-click pe start.bat
echo.
pause
