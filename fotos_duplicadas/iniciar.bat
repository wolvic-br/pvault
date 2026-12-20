@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python nao encontrado. Instale em https://www.python.org/downloads/
  pause
  exit /b 1
)
echo Verificando bibliotecas necessarias...
py -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Nao foi possivel instalar as bibliotecas. Verifique a internet.
  pause
  exit /b 1
)
py fotos_duplicadas.py
if errorlevel 1 pause
