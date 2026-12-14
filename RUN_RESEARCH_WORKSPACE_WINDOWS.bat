@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer is required. Install from https://www.python.org/downloads/
  pause
  exit /b 1
)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)"
if errorlevel 1 (
  echo Python 3.11 or newer is required. Install from https://www.python.org/downloads/
  pause
  exit /b 1
)
if not exist .venv py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -c "import streamlit, requests, pandas, sycophancy_search" >nul 2>nul
if errorlevel 1 (
  python -m pip install --upgrade pip
  if errorlevel 1 goto :error
  python -m pip install -e ".[app]" -r requirements.txt
  if errorlevel 1 goto :error
)
if not exist .env copy .env.example .env >nul
python -m streamlit run app.py
goto :eof
:error
echo Dependency installation failed. Check your internet connection and Python installation.
pause
