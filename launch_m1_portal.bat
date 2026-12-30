@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
python -m btc_packet_hub portal --port 8901
if errorlevel 1 pause
