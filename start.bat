@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONPATH=
set PYTHONHOME=
if exist ".venv\Scripts\python.exe" goto install
py -3.12 -c "import sys; assert sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 goto fallback
py -3.12 -m venv .venv
if errorlevel 1 goto failed
goto install
:fallback
python -c "import sys; assert sys.version_info[:2]==(3,12) and sys.maxsize>2**32" >nul 2>&1
if errorlevel 1 goto missing
python -m venv .venv
if errorlevel 1 goto failed
:install
".venv\Scripts\python.exe" -c "import sys,sysconfig;sys.exit(0 if sys.version_info[:2]==(3,12) and sysconfig.get_platform()=='win-amd64' else 1)"
if errorlevel 1 goto missing
".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip check
if errorlevel 1 goto failed
:run
echo [3/3] Starting TraceLift - http://127.0.0.1:8018
".venv\Scripts\python.exe" run.py --open
if errorlevel 1 goto failed
exit /b 0
:missing
echo Install CPython 3.12 x64.
pause
exit /b 1
:failed
echo Check Python 3.12, pip and port 8018. See README.md.
pause
exit /b 1
