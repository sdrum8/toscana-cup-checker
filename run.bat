@echo off
rem Avvia il checker CUP dalla cartella del progetto (usa il venv se presente).
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" main.py %*
