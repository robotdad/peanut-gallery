@echo off
cd /d "%~dp0"
echo Open Peanut Gallery at http://127.0.0.1:8787 in your browser. Press Ctrl+C here to stop.
"..\outtake\.venv\Scripts\python.exe" -X utf8 server.py --workstation --codex-ideas --warm-library
if errorlevel 1 pause
