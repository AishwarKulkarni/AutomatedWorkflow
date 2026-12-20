@echo off
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\activate.bat" (
    echo Notch virtual environment not found at venv\Scripts\activate.bat
    pause
    exit /b 1
)
call "venv\Scripts\activate.bat"
python src\main.py
if errorlevel 1 (
    echo Notch exited with an error.
    pause
)
