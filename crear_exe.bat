@echo off
setlocal
cd /d "%~dp0"
title Crear WAV_a_MP3.exe

if not exist "wav_a_mp3.py" (
    echo Pon este archivo en la misma carpeta que wav_a_mp3.py
    goto error
)

set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
    echo No se encuentra Python. Instalalo desde https://www.python.org/downloads/
    echo y marca la casilla "Add python.exe to PATH".
    goto error
)

echo Preparando el entorno...
%PY% -m venv entorno
if errorlevel 1 goto error
entorno\Scripts\python.exe -m pip install lameenc soundfile numpy pyinstaller
if errorlevel 1 goto error

echo Creando el programa...
entorno\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name WAV_a_MP3 wav_a_mp3.py
if errorlevel 1 goto error

echo.
echo Listo: dist\WAV_a_MP3.exe
explorer dist
pause
exit /b 0

:error
echo.
echo No se ha podido crear el programa. Revisa el mensaje anterior.
pause
exit /b 1
