@echo off
setlocal
REM ============================================================
REM  Stock Analysis Hub - LAN launcher
REM  Starts the backend on all network interfaces so a phone on
REM  the same Wi-Fi can open it at http://<this-PC-IP>:8000
REM ============================================================

set PORT=8000
set "APPDIR=%~dp0"
set "PY=%APPDIR%..\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

cd /d "%APPDIR%"

REM --- Find this PC's Wi-Fi/LAN IPv4 (adapter that has a default gateway)
set "LANIP="
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1).IPv4Address.IPAddress"`) do set "LANIP=%%i"

REM --- Allow inbound TCP on the port (Private networks only). Needs admin once.
netsh advfirewall firewall show rule name="Stock Hub %PORT%" >nul 2>&1
if errorlevel 1 (
    netsh advfirewall firewall add rule name="Stock Hub %PORT%" dir=in action=allow protocol=TCP localport=%PORT% profile=private >nul 2>&1
    if errorlevel 1 (
        echo [!] Could not add a firewall rule ^(not running as admin^).
        echo     If the phone can't connect, right-click this file ^> "Run as administrator" once.
        echo.
    ) else (
        echo Firewall rule "Stock Hub %PORT%" added for Private networks.
    )
)

echo ============================================
echo   Stock Analysis Hub - LAN mode
echo ============================================
echo   On this PC : http://localhost:%PORT%
if defined LANIP (
    echo   On phone   : http://%LANIP%:%PORT%
) else (
    echo   On phone   : http://^<this-PC-IP^>:%PORT%   ^(run ipconfig to find it^)
)
echo.
echo   Phone must be on the same Wi-Fi, and Windows must treat
echo   that Wi-Fi as a "Private" network.
echo   Press Ctrl+C to stop the server.
echo ============================================
echo.

start "" http://localhost:%PORT%
"%PY%" -m uvicorn backend.main:app --host 0.0.0.0 --port %PORT%

endlocal
