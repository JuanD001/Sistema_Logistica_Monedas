# =============================================================================
#  MAESTRO · ESP32 normal conectada por USB al computador  ·  MicroPython
#  Sistema de Logística de Monedas Inteligentes · parte del CARRO
# -----------------------------------------------------------------------------
#  - Recibe los datos del carro (ESP32-S3) por ESP-NOW y los imprime por USB,
#    una línea JSON por lectura. El dashboard los lee.
#  - Lee las órdenes que llegan por USB (una por línea) y las reenvía al carro:
#      adelante | atras | izquierda | derecha | detener | rumbo 90 | velocidad 60
#      modo_autonomo | modo_manual | aparcar 1 (der) / -1 (izq) / 0 (frente)
#      reiniciar_ruta | marcar_meta | calibrar_blanco | calibrar_negro
#      calibrar_brujula | fijar_rumbo 31
#  Guárdelo en la ESP32 como  main.py.  No lleva cables a sensores: solo el USB.
#  Puede probarlo en la consola de Thonny o mpremote escribiendo: adelante (Enter)
# =============================================================================
import json
import select
import struct
import sys
import time

import espnow
import network
from machine import Pin

GRUPO = 12     # MISMO número que en el carro
CANAL = 6      # MISMO canal que en el carro
led = Pin(2, Pin.OUT)   # LED azul: parpadea con cada dato del carro

# ------------------------------------------------------------- PROTOCOLO
FMT_TELEMETRIA = "<BBBBBBBBbbBHfffIBB"
FMT_COMANDO = "<BBBhhH"
BROADCAST = b"\xff" * 6
ESTADOS = ("DETENIDO", "MANUAL_ADELANTE", "MANUAL_ATRAS", "MANUAL_GIRO", "BLOQUEADO",
           "SEGUIR_PISTA", "EVADIR_GIRO", "EVADIR_AVANCE", "RETORNO", "SIN_ENLACE",
           "APARCANDO", "EN_META", "CALIBRANDO", "BUSCAR_PISTA", "PARADO_OBSTACULO")
COLORES = ("desconocido", "negro", "blanco", "rojo", "amarillo", "verde", "azul")
ACCIONES = {"detener": 0, "adelante": 1, "atras": 2, "izquierda": 3, "derecha": 4, "rumbo": 5,
            "velocidad": 6, "modo_autonomo": 7, "modo_manual": 8, "calibrar_blanco": 9,
            "calibrar_brujula": 11, "fijar_rumbo": 12, "aparcar": 13, "reiniciar_ruta": 14,
            "marcar_meta": 15, "calibrar_negro": 16}
A_LATIDO = 10

# ---------------------------------------------------------------- ESP-NOW
sta = network.WLAN(network.STA_IF)
sta.active(True)
try:
    sta.disconnect()
except OSError:
    pass
sta.config(channel=CANAL)
enlace = espnow.ESPNow()
enlace.active(True)
enlace.add_peer(BROADCAST)
secuencia = 0


def enviar(accion, valor=0, valor2=0, repetir=True):
    global secuencia
    secuencia = (secuencia + 1) & 0xFFFF
    datos = struct.pack(FMT_COMANDO, 2, GRUPO, accion, int(valor), int(valor2), secuencia)
    for _ in range(3 if repetir else 1):        # 3 envíos: si uno se pierde, llega otro
        try:
            enlace.send(BROADCAST, datos, False)
        except OSError:
            pass
        if repetir:
            time.sleep_ms(8)


def rssi_de(mac):
    try:
        return enlace.peers_table[mac][0]
    except (KeyError, AttributeError):
        return 0


def a_json(mac, msg):
    (tipo, grupo, modo, estado, color, r, g, b, vi, vd, vel, evas,
     rumbo, deseado, dist, ms, banderas, total_obs) = struct.unpack(FMT_TELEMETRIA, msg)
    if tipo != 1 or grupo != GRUPO:
        return None
    return json.dumps({
        "conectado": True, "fuente": "maestro",
        "modo": "autonomo" if modo == 1 else "manual",
        "estado": ESTADOS[estado] if estado < len(ESTADOS) else "?",
        "rumbo_actual": round(rumbo, 1), "rumbo_deseado": round(deseado, 1),
        "error_rumbo": round((deseado - rumbo + 540) % 360 - 180, 1),
        "distancia_cm": round(dist, 1), "obstaculo": dist < 25,
        "color": COLORES[color] if color < len(COLORES) else "desconocido",
        "rgb": [r, g, b], "velocidad": vel, "vel_izq": vi, "vel_der": vd,
        "evasiones": evas, "obstaculos_pista": total_obs, "meta": bool(banderas & 1),
        "tiempo_s": round(ms / 1000, 1), "rssi": rssi_de(mac),
    })


# -------------------------------------------------------------------- USB
lector = select.poll()
lector.register(sys.stdin, select.POLLIN)
linea = ""


def procesar_linea(texto):
    partes = texto.strip().lower().split()
    if not partes:
        return
    accion = ACCIONES.get(partes[0])
    if accion is None:
        print("# comando desconocido:", partes[0])
        return
    valores = [0, 0]
    for i, p in enumerate(partes[1:3]):
        try:
            valores[i] = int(float(p))
        except ValueError:
            pass
    enviar(accion, valores[0], valores[1])
    print("# enviado:", texto.strip())


def revisar_usb():
    global linea
    while lector.poll(0):
        c = sys.stdin.read(1)
        if c in ("\n", "\r"):
            procesar_linea(linea)
            linea = ""
        elif len(linea) < 60:
            linea += c


# --------------------------------------------------------------- PROGRAMA
print("# Maestro de logistica listo. MAC:", ":".join("%02X" % b for b in sta.config("mac")))
t_dato = t_aviso = t_latido = time.ticks_ms()
while True:
    # 1) datos del carro -> USB
    while True:
        mac, msg = enlace.recv(0)
        if msg is None:
            break
        if len(msg) == struct.calcsize(FMT_TELEMETRIA):
            texto = a_json(mac, msg)
            if texto:
                print(texto)
                t_dato = time.ticks_ms()
                led.value(not led.value())
    ahora = time.ticks_ms()
    if time.ticks_diff(ahora, t_dato) > 1500 and time.ticks_diff(ahora, t_aviso) > 500:
        t_aviso = ahora
        print('{"conectado": false, "fuente": "maestro"}')
        led.value(0)

    # 2) órdenes del computador -> carro
    revisar_usb()

    # 3) latido: el carro sabe que el maestro sigue conectado
    if time.ticks_diff(ahora, t_latido) >= 500:
        t_latido = ahora
        enviar(A_LATIDO, 0, 0, repetir=False)
    time.sleep_ms(5)