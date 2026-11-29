@echo off
cd /d "%~dp0"
echo Instalando el dashboard (solo la primera vez)...
python -m pip install -r requirements.txt
echo.
echo Listo. Ahora abra EJECUTAR_EN_PC.bat
pause
