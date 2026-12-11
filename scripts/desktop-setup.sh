#!/usr/bin/env bash
# WSL only: desktop control drives the Windows desktop through a small Windows Python venv with pyautogui.
# Needs Python 3 on Windows (py launcher). Creates %LOCALAPPDATA%\agent-factory\desktop-venv.
set -euo pipefail
cd /
venv="$(cmd.exe /c 'echo %LOCALAPPDATA%' | tr -d '\r')\\agent-factory\\desktop-venv"
py.exe -3 -m venv "$venv"
"$(wslpath -u "$venv")/Scripts/python.exe" -m pip install -q pyautogui==0.9.54 pillow  # pillow: pyautogui screenshots
echo "Desktop control ready: $venv"
