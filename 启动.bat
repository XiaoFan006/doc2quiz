@echo off
title doc2quiz
cd /d "%~dp0"

echo Starting doc2quiz...
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] venv not found. Run:
    echo   py -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

rem Leave other services untouched when the port is occupied.
set OLD_PID=
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8501" ^| findstr "LISTENING"') do set OLD_PID=%%p
if defined OLD_PID (
    echo [ERROR] Port 8501 is already in use ^(PID %OLD_PID%^).
    echo Close the existing service yourself, then start again.
    pause
    exit /b 1
)

rem Open a specific browser instead of the system default.
rem On this machine the default is Lenovo SLBrowser, which cannot open localhost.
set BROWSER=
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set BROWSER="%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set BROWSER="%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set BROWSER="%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"

echo Opening http://localhost:8501 in a few seconds.
echo If the browser does not open, visit http://localhost:8501 manually.
echo Close this window to stop the service.
echo.

rem Wait ~3s in the background so the server is ready before the browser opens
if defined BROWSER (
    start "" /b cmd /c "ping -n 4 127.0.0.1 >nul & %BROWSER% --new-window http://localhost:8501"
) else (
    start "" /b cmd /c "ping -n 4 127.0.0.1 >nul & start http://localhost:8501"
)

".venv\Scripts\python.exe" -m streamlit run app\main.py --server.port 8501

echo.
echo Service stopped. Press any key to close.
pause >nul
