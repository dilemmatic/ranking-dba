@echo off
cd /d "%~dp0"
py scripts\build.py %*
if errorlevel 1 goto error
echo Ejecutable en dist
pause
exit /b 0
:error
echo Error de compilacion
pause
exit /b 1
