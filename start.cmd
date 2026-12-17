@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python 3.11 or newer is needed: https://www.python.org/downloads/
  pause
  exit /b 1
)
echo First start: installing the libraries, about a minute...
%PY% -m venv .venv
if errorlevel 1 goto failed
:install
if not exist ".venv\ready" (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 goto failed
  echo ok> ".venv\ready"
)
echo The site opens in the browser. Close this window to stop it.
set FLOW_OPEN=1
".venv\Scripts\python.exe" -X utf8 app.py
:failed
echo.
echo The site has stopped. If this was not you, the reason is above.
pause
