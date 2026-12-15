@echo off
cd /d "%~dp0"
python -c "import pywinauto" 2>nul || python -m pip install -r requirements.txt
python chrome_pdf_auto.py
pause
