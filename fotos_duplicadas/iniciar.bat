@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem O programa usa um ambiente Python proprio (pasta .venv), separado do resto
rem do computador, para nao alterar bibliotecas de outros programas.
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto instalar
where py >nul 2>nul
if errorlevel 1 (
  echo Python nao encontrado. Instale em https://www.python.org/downloads/
  pause
  exit /b 1
)
echo Preparando o ambiente do programa (so na primeira vez)...
py -m venv "%~dp0.venv"
if errorlevel 1 (
  echo Nao foi possivel criar o ambiente Python.
  pause
  exit /b 1
)
:instalar
echo Verificando bibliotecas necessarias...
"%PY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Nao foi possivel instalar as bibliotecas. Verifique a internet.
  pause
  exit /b 1
)
"%PY%" fotos_duplicadas.py
if errorlevel 1 pause
