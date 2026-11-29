@echo off
rem Sube los programas a las placas. Cierre antes el dashboard y Thonny.
rem Cambie los puertos si en su PC son otros (python -m mpremote connect list).
set CARRO=COM7
set MAESTRO=COM3
cd /d "%~dp0"
echo === CARRO (ESP32-S3) en %CARRO% ===
python -m mpremote connect %CARRO% fs cp 1_CARRO_ESP32-S3\main.py :main.py + reset
echo === MAESTRO (ESP32) en %MAESTRO% ===
python -m mpremote connect %MAESTRO% fs cp 2_MAESTRO_ESP32\main.py :main.py + reset
echo Listo. Desconecte el USB del carro y enciendalo con la bateria.
pause
