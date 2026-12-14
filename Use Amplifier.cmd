@echo off
cd /d "%~dp0"
echo Use the existing Amplifier sign-in on this workstation only.
"..\outtake\.venv\Scripts\python.exe" -X utf8 server.py --workstation --use-amplifier
pause
