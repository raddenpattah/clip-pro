@echo off
rem Klik dua kali file ini untuk membuka tampilan Clip-Pro (mode project).
cd /d %~dp0
set PYTHONUTF8=1
if exist venv\Scripts\activate.bat call venv\Scripts\activate.bat
python project_app.py
pause
