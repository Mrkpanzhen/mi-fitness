@echo off
cd /d "%~dp0"
uv run mi-fitness-studio serve --open
if errorlevel 1 pause
