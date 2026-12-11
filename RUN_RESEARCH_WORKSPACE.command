#!/bin/bash
set -e
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3.11 or newer is required. Install it from https://www.python.org/downloads/"
  read -r -p "Press Return to close..."
  exit 1
fi
PY_MINOR=$(python3 -c 'import sys; print(sys.version_info >= (3,11))')
if [ "$PY_MINOR" != "True" ]; then
  echo "Python 3.11 or newer is required. Found: $(python3 --version)"
  read -r -p "Press Return to close..."
  exit 1
fi
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
if ! python -c "import streamlit, requests, pandas, sycophancy_search" >/dev/null 2>&1; then
  python -m pip install --upgrade pip || exit 1
  python -m pip install -e ".[app]" -r requirements.txt || exit 1
fi
if [ ! -f .env ]; then cp .env.example .env; echo "Created .env.example copy. Add model credentials there to enable AI workflows."; fi
python -m streamlit run app.py
