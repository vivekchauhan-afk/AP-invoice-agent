@echo off
REM Double-click to start the app. Always uses the Windows Python 3.10 that has the project's libraries,
REM even if another "python" (e.g. MSYS2's) comes first on the PATH.
cd /d "%~dp0"

set PY=
py -3.10 -c "import uvicorn" >nul 2>&1 && set PY=py -3.10
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not defined PY set PY=python

if not exist frontend\dist\index.html (
  echo Building the UI once...
  pushd frontend && call npm install && call npm run build && popd
)

echo Starting AP Invoice Agent...
echo   Users: http://127.0.0.1:8000/user
echo   Admin: http://127.0.0.1:8000/admin
REM open the browser a few seconds later, once the server is up
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 5; Start-Process 'http://127.0.0.1:8000/user'"
%PY% run.py
pause
