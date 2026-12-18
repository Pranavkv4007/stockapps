@echo off
echo ============================================
echo   Stock Analysis Hub - Starting...
echo ============================================

rem Use the project venv (D:\stocks\Apps_link\.venv), never system Python:
rem the venv has the package versions the app needs (e.g. google-genai with Gemini 3 thinking_level).
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo ERROR: venv not found at %PY%
    echo Create it from the repo root:  python -m venv .venv
    pause
    exit /b 1
)

echo Installing Python dependencies into the venv...
"%PY%" -m pip install -r "%~dp0backend\requirements.txt" --quiet

echo.
echo Starting server...
cd /d "%~dp0"
start "" http://localhost:8000
"%PY%" -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
