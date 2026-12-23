@echo off
title RHG Work - testim
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (echo Python nuk eshte i instaluar ose nuk eshte ne PATH. & pause & exit /b 1)
python -c "import zoneinfo; zoneinfo.ZoneInfo('Europe/Tirane')" 2>nul || python -m pip install --quiet tzdata
start "" cmd /c "timeout /t 3 >nul & start http://localhost:8768/"
python server.py --demo
pause
