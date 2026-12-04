@echo off
chcp 65001 > nul
set PYTHONUTF8=1
cd /d "%~dp0"
uv run --extra cli python -m mi_fitness.studio_setup
if errorlevel 1 pause
