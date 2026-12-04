@echo off
cd /d "%~dp0"
uv run mi-fitness-studio serve --demo --port 8766 --open
if errorlevel 1 pause
