#!/bin/bash
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv || exit 1
fi
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[app,test]" -r requirements.txt
python control_center/console.py menu
