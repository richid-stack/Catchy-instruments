@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 serve.py
  goto :end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python serve.py
  goto :end
)
echo Python 3 was not found on this computer.
echo You do not need it: open index.html in Chrome or Edge and click "Open pack folder".
:end
pause
