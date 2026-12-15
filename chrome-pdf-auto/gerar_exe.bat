@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --onefile --name ChromePDFAuto chrome_pdf_auto.py
echo.
echo Pronto: dist\ChromePDFAuto.exe
pause
