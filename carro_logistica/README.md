# Carro de logística

Carro autónomo que transporta el vaso de monedas clasificadas, sujeto con imanes, por una pista negra con tres obstáculos hasta la meta. Se controla de forma inalámbrica desde un dashboard en Streamlit, con botones o con el asistente de voz LIRA (Logística Inteligente de Recorrido Autónomo).

```
[ESP32-S3 en el carro] --ESP-NOW--> [ESP32 maestro] --USB--> [PC: dashboard + LIRA] --Wi-Fi--> [Celular]
 motores y sensores    <--órdenes--  puente                  <--órdenes--
 (batería, sin cable)
```

El enlace usa `GRUPO = 12` y `CANAL = 6`, de modo que puede convivir con otros carros ESP-NOW en el mismo salón.

## Contenido

| Carpeta o archivo | Se ejecuta en | Función |
|---|---|---|
| `1_CARRO_ESP32-S3/main.py` | ESP32-S3 del carro | Motores, sensores, seguidor de línea, evasión de obstáculos, aparcamiento y calibración |
| `2_MAESTRO_ESP32/main.py` | ESP32 conectado por USB al PC | Puente: reenvía las órdenes por ESP-NOW y entrega la telemetría al PC en JSON |
| `3_DASHBOARD/` | PC | Dashboard Streamlit, ruta estimada y asistente LIRA |
| `SUBIR_A_PLACAS.bat` | PC | Sube los dos `main.py` con `mpremote` |

## Conexiones del ESP32-S3

| Módulo | Pines |
|---|---|
| L298N ENA / IN1 / IN2 (motores izquierdos) | 4 / 5 / 6 |
| L298N IN3 / IN4 / ENB (motores derechos) | 7 / 15 / 16 |
| HC-SR04 TRIG / ECHO (ECHO con divisor 1 kΩ / 2 kΩ) | 17 / 18 |
| GY-273 SDA / SCL | 8 / 9 |
| TCS3200 S0 / S1 / S2 / S3 / OUT (orientado al piso) | 10 / 11 / 12 / 13 / 14 |
| Botón BOOT | 0 (inicia o detiene el modo autónomo) |

El ESP32 maestro no lleva sensores; solo se conecta por USB al PC.

## Instalación

1. Instale MicroPython en las dos placas: `ESP32_GENERIC_S3` en el carro (dirección `0`) y `ESP32_GENERIC` en el maestro (dirección `0x1000`).
2. Instale las dependencias del dashboard:
   ```
   cd 3_DASHBOARD
   python -m pip install -r requirements.txt
   ```
3. Identifique los puertos con `python -m mpremote connect list` y suba los programas. Puede hacerlo editando y ejecutando `SUBIR_A_PLACAS.bat`, o a mano:
   ```
   python -m mpremote connect COM7 fs cp 1_CARRO_ESP32-S3/main.py :main.py + reset
   python -m mpremote connect COM3 fs cp 2_MAESTRO_ESP32/main.py :main.py + reset
   ```
4. Desconecte el USB del carro y aliméntelo con la batería.
5. Inicie el dashboard y, en la barra lateral, elija el puerto del maestro:
   ```
   cd 3_DASHBOARD
   python -m streamlit run app.py
   ```
   Para usar la voz desde el celular, que exige HTTPS, ejecute `python iniciar_celular.py`. El script crea un certificado autofirmado en `cert/`, carpeta que no se sube al repositorio.

Si `mpremote` responde *could not enter raw repl*, repita el comando. Si el maestro está enviando datos sin parar, apague el carro mientras sube el programa.

## Modos de operación

| Modo | Comportamiento |
|---|---|
| Manual por pulsos | Cada orden mueve el carro 0,5 s (giro: 0,25 s) y lo detiene. No avanza si hay un objeto a menos de 12 cm. |
| Autónomo | Sigue el borde de la pista negra con el TCS3200. Ante un obstáculo a 20 cm se detiene 1 s y lo rodea con una maniobra temporizada; luego vuelve a la línea. Si pierde la pista, retrocede y la busca con un barrido. |
| Aparcamiento | De frente: avanza hasta quedar a 12 cm. En paralelo, a la derecha o a la izquierda: dos curvas en reversa y enderezamiento. |
| Meta | Se marca desde el dashboard o por voz; el carro se detiene y suma un vaso entregado. |

Si se pierde el enlace con el maestro durante 2 s, el carro se detiene.

## Asistente LIRA

Se activa tocando el círculo del dashboard; funciona en Chrome o Edge. Responde en voz alta con los datos en vivo y rechaza temas ajenos al carro.

| Ejemplos de frases | Acción |
|---|---|
| "avanza", "avanza 2 segundos", "retrocede", "izquierda", "derecha", "detente" | Movimiento |
| "aparca de frente", "aparca a la derecha", "estaciona a la izquierda" | Aparcamiento |
| "modo autónomo", "modo manual", "velocidad 50", "más rápido" | Modo y velocidad |
| "llegamos a la meta", "nuevo recorrido" | Meta y reinicio de la ruta |
| "¿cuántos obstáculos llevas?", "¿a qué distancia hay algo?", "¿cómo vas?" | Consultas con datos en vivo |

## Calibración sin cable

Desde la barra lateral del dashboard, sección *Calibrar sin cable*:

1. **Brújula:** el carro gira dos vueltas solo, sobre el piso y lejos de objetos metálicos.
2. **Fijar rumbo:** se ingresa hacia dónde mira el carro según la brújula del celular.
3. **Balance de blancos:** con el sensor de color sobre una superficie blanca.

El umbral de la pista negra se calibra enviando `calibrar_negro` al maestro con el sensor sobre la pista. Las calibraciones se guardan en el ESP32-S3 (`brujula.json`, `blanco.json`, `negro.json`).

## Ajustes principales (`1_CARRO_ESP32-S3/main.py`)

| Situación | Parámetro |
|---|---|
| Los giros salen invertidos | `INTERCAMBIAR_LADOS = True` |
| Un lado gira hacia atrás al avanzar | `INVERTIR_IZQ` o `INVERTIR_DER = True` |
| El carro se desvía al avanzar | Reducir `AJUSTE_IZQ` o `AJUSTE_DER` del lado más rápido |
| Se sale de la pista hacia afuera | Cambiar el signo de `LADO_PISTA` |
| Esquiva demasiado tarde | Aumentar `DIST_OBSTACULO` |
| La maniobra de evasión queda corta | Aumentar los tiempos de `EVASION` |
| El aparcamiento en paralelo queda corto o largo | Tiempos de `APARCAR_DERECHA` y `APARCAR_IZQUIERDA` |

## Pruebas

Pruebas del asistente, la ruta y la lectura del maestro, sin hardware:

```
cd 3_DASHBOARD
python -m pytest -q
```
