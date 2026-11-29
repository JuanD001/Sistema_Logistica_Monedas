# =============================================================================
#  CARRO DE LOGÍSTICA · ESP32-S3 (esclavo)  ·  MicroPython
#  Sistema de Logística de Monedas Inteligentes · parte del CARRO
# -----------------------------------------------------------------------------
#  El carro lleva el vaso de monedas (sujeto con imanes) por la pista, esquiva
#  los 3 obstáculos y se detiene en la meta. Se controla SOLO desde la app:
#    - Órdenes del dashboard o por VOZ (pulsos cortos, aparcar, modo autónomo)
#    - AUTÓNOMO: seguidor de línea negra; ante un obstáculo PARA y luego lo rodea
#  Envía sus datos al MAESTRO (ESP32 conectada al PC) por ESP-NOW, 10 veces/s.
#  Guárdelo en la ESP32-S3 como  main.py  (arranca solo con la batería).
#
#  CONEXIONES ESP32-S3
#    L298N   ENA 4 · IN1 5 · IN2 6 · IN3 7 · IN4 15 · ENB 16 · GND común
#    HC-SR04 VCC 5V · TRIG 17 · ECHO 18 (divisor 1 kΩ en serie / 2 kΩ a GND)
#    GY-273  VCC 3V3 · SDA 8 · SCL 9
#    TCS3200 VCC 3V3 · S0 10 · S1 11 · S2 12 · S3 13 · OUT 14 · OE a GND
#            (mira al piso: distingue la pista NEGRA de lo que no es pista)
#    Botón BOOT (GPIO 0): arranca / detiene el modo autónomo sin computador.
# =============================================================================
import json
import math
import struct
import time

import espnow
import network
from machine import I2C, PWM, Pin, time_pulse_us

# ------------------------------------------------------------------ PINES
ENA, IN1, IN2 = 4, 5, 6          # motores izquierdos
IN3, IN4, ENB = 7, 15, 16        # motores derechos
TRIG, ECHO = 17, 18
SDA, SCL = 8, 9
S0, S1, S2, S3, OUT = 10, 11, 12, 13, 14
BOTON = 0

# Si los giros salen al revés: INTERCAMBIAR_LADOS. Si un lado va hacia atrás
# cuando debería avanzar: INVERTIR_IZQ / INVERTIR_DER.
INTERCAMBIAR_LADOS = False
INVERTIR_IZQ = False
INVERTIR_DER = False
AJUSTE_IZQ = 1.0        # 0.0 a 1.0: frena un lado si el carro se desvía al avanzar
AJUSTE_DER = 1.0
# Los motores no arrancan con poca potencia (zumban y no se mueven). En las curvas
# el carro gira en su sitio y eso exige aún más fuerza: por eso se quedaba quieto.
VEL_MIN = 40            # % mínimo para que una llanta se mueva (menos -> se sube a esto)
VEL_GIRO_MIN = 65       # % mínimo al girar en su sitio (una llanta adelante y otra atrás)

# ------------------------------------------------------------- PARÁMETROS
GRUPO = 12              # MISMO número en maestro y carro (distinto al otro proyecto)
CANAL = 6               # MISMO canal en maestro y carro
DIST_OBSTACULO = 20.0   # cm: a esta distancia PARA (y luego esquiva)
DIST_FRENO = 12.0       # cm: en manual no deja avanzar más cerca que esto
KP = 1.2                # corrección de rumbo
TOL_RUMBO = 8.0
OBSTACULOS_PISTA = 3    # la pista tiene 3 obstáculos
AJUSTE_RUMBO = 0.0      # corrección final de la brújula, en grados

# --- Manual por pulsos (botones del dashboard y voz)
T_PULSO_MS = 500
T_PULSO_GIRO_MS = 250
# --- Pista NEGRA. El sensor de color solo decide: ¿estoy sobre negro o no?
#     Se calibra sin cable desde el dashboard (piso y pista negra).
UMBRAL_NEGRO = 90       # brillo (0-255) por debajo de esto = pista negra
LADO_PISTA = 1          # +1: el carro va por el borde IZQUIERDO de la pista (la pista a su derecha)
                        # -1: por el borde DERECHO. Cámbielo si se sale hacia afuera.
# Seguidor de línea con UN sensor: va por el borde de la línea. La corrección crece
# con el tiempo que lleva en el mismo lado, tanto sobre NEGRO como sobre BLANCO.
# Así, en una curva cerrada no atraviesa la línea (ese era el problema en las curvas).
FRAC_SUAVE = 0.55       # corrección suave: la llanta interior va a este % de la otra
FRAC_GIRO = 0.10        # corrección fuerte
T_SUAVE_MS = 150        # hasta aquí corrige suave
T_FUERTE_MS = 400       # hasta aquí corrige fuerte; después gira en su sitio
VEL_CURVA = 0.85        # en corrección fuerte o giro en su sitio va a este % de la velocidad
N_FUERA = 1             # lecturas seguidas fuera de la línea para considerar que salió
T_PIVOTE_MS = T_FUERTE_MS
T_PERDIDO_MS = 1500     # fuera más de esto: se perdió -> RETROCEDE hasta volver a la pista
MAX_MEMORIA = 100       # pasos de 50 ms que recuerda desde que salió de la pista (5 s)
T_PASAR_MS = 150        # al ver negro retrocediendo, sigue un poquito para quedar sobre la pista
BARRIDO = ((1, 200), (-1, 400), (1, 600), (-1, 800), (1, 1100), (-1, 1400))
# --- Obstáculo en la línea: PARA, espera y lo rodea con una maniobra por tiempo
#     (no usa la brújula). Cada paso: (vel_izq, vel_der, ms), velocidades en % fijos
#     (no dependen de la barra de velocidad, para que la maniobra mida siempre lo mismo).
#     Pensado para un carro de ~35 cm/s al 100 %: si se queda corto, alargue los ms.
T_PARAR_MS = 1000       # se queda quieto este tiempo frente al obstáculo
LADO_ESQUIVE = 1        # +1 lo rodea por la derecha, -1 por la izquierda
EVASION = ((50, -50, 350),     # 1) gira ~45° para apartarse de la línea
           (45, 45, 1600),     # 2) avanza en diagonal ~25 cm (se aparta de la línea)
           (-50, 50, 350),     # 3) gira ~45° de vuelta: queda paralelo a la línea
           (45, 45, 2200))     # 4) avanza ~35 cm al lado del obstáculo hasta pasarlo
REGRESO = (40, 80)      # 5) avanza en curva cerrada hacia la línea hasta volver a ver negro
T_REGRESO_MAX_MS = 4000 # si en este tiempo no encuentra la línea, la busca
# --- Meta: se marca desde la app o por voz ("llegamos a la meta")

# --- Aparcamiento (por voz o botón). Cada paso: (vel_izq, vel_der, ms)
#     velocidades en fracción de la velocidad configurada; negativo = atrás.
APARCAR_DERECHA = ((-0.7, -0.2, 900), (-0.2, -0.7, 900), (0.5, 0.5, 400))
APARCAR_IZQUIERDA = ((-0.2, -0.7, 900), (-0.7, -0.2, 900), (0.5, 0.5, 400))
DIST_APARCAR_FRENTE = 12.0   # "aparca de frente": avanza despacio hasta esta distancia
VEL_APARCAR = 0.45

# ------------------------------------------------------------- PROTOCOLO
# (igual en el maestro)
FMT_TELEMETRIA = "<BBBBBBBBbbBHfffIBB"   # 31 bytes
FMT_COMANDO = "<BBBhhH"                  # 9 bytes: tipo, grupo, acción, valor, valor2, secuencia
BROADCAST = b"\xff" * 6
MANUAL, AUTONOMO = 0, 1
(DETENIDO, MANUAL_ADELANTE, MANUAL_ATRAS, MANUAL_GIRO, BLOQUEADO,
 SEGUIR_PISTA, EVADIR_GIRO, EVADIR_AVANCE, RETORNO, SIN_ENLACE,
 APARCANDO, EN_META, CALIBRANDO, BUSCAR_PISTA, PARADO_OBSTACULO) = range(15)
(C_DESCONOCIDO, C_NEGRO, C_BLANCO, C_ROJO, C_AMARILLO, C_VERDE, C_AZUL) = range(7)
NOMBRES_COLOR = {"negro": C_NEGRO, "blanco": C_BLANCO, "rojo": C_ROJO,
                 "amarillo": C_AMARILLO, "verde": C_VERDE, "azul": C_AZUL}
(A_DETENER, A_ADELANTE, A_ATRAS, A_IZQUIERDA, A_DERECHA, A_RUMBO, A_VELOCIDAD,
 A_AUTONOMO, A_MANUAL, A_CAL_BLANCO, A_LATIDO, A_CAL_BRUJULA, A_FIJAR_RUMBO,
 A_APARCAR, A_REINICIAR_RUTA, A_MARCAR_META, A_CAL_NEGRO) = range(17)
# acciones manuales internas
(M_NADA, M_ADELANTE, M_ATRAS, M_GIRO_IZQ, M_GIRO_DER, M_GIRANDO) = range(6)

# ================================================================ MOTORES
pwm_izq = PWM(Pin(ENA), freq=1000, duty_u16=0)
pwm_der = PWM(Pin(ENB), freq=1000, duty_u16=0)
in1, in2, in3, in4 = Pin(IN1, Pin.OUT), Pin(IN2, Pin.OUT), Pin(IN3, Pin.OUT), Pin(IN4, Pin.OUT)
vel_izq = vel_der = 0


def limitar(v, a, b):
    return a if v < a else b if v > b else v


def un_motor(pwm, a, b, vel):
    vel = int(limitar(vel, -100, 100))
    a.value(1 if vel > 0 else 0)
    b.value(1 if vel < 0 else 0)
    pwm.duty_u16(abs(vel) * 655)


def compensar(izq, der):
    """Evita potencias con las que el motor no arranca."""
    minimo = VEL_GIRO_MIN if izq * der < 0 else VEL_MIN
    salida = []
    for v in (izq, der):
        a = abs(v)
        if a == 0:
            salida.append(0)
        elif a < minimo * 0.35:              # casi cero: esa llanta se queda quieta
            salida.append(0)
        elif a < minimo:
            salida.append(minimo if v > 0 else -minimo)
        else:
            salida.append(v)
    return salida[0], salida[1]


def motores(izq, der):
    global vel_izq, vel_der
    izq, der = compensar(izq, der)
    vel_izq, vel_der = int(izq), int(der)
    if INTERCAMBIAR_LADOS:
        izq, der = der, izq
    un_motor(pwm_izq, in1, in2, izq * AJUSTE_IZQ * (-1 if INVERTIR_IZQ else 1))
    un_motor(pwm_der, in3, in4, der * AJUSTE_DER * (-1 if INVERTIR_DER else 1))


motores(0, 0)

# ============================================================ ULTRASONIDO
trig = Pin(TRIG, Pin.OUT, value=0)
echo = Pin(ECHO, Pin.IN)
ultimas_dist = [400.0, 400.0, 400.0]


def leer_distancia():
    trig.value(0)
    time.sleep_us(2)
    trig.value(1)
    time.sleep_us(10)
    trig.value(0)
    t = time_pulse_us(echo, 1, 25000)
    d = 400.0 if t < 0 else t * 0.0343 / 2
    if d < 2.0:                          # lectura imposible: se descarta
        d = 400.0
    ultimas_dist.pop(0)
    ultimas_dist.append(d)
    return sorted(ultimas_dist)[1]       # mediana de las 3 últimas


# ================================================================ BRÚJULA
i2c = I2C(0, sda=Pin(SDA), scl=Pin(SCL), freq=100000)
dir_brujula = 0


def iniciar_brujula():
    global dir_brujula
    try:
        _iniciar_brujula()
    except OSError as e:                        # cable flojo: sigue sin brújula, no se cae
        dir_brujula = 0
        print("Brujula con error:", e)


def _iniciar_brujula():
    global dir_brujula
    encontrados = i2c.scan()
    if 0x1E in encontrados:                     # HMC5883L
        dir_brujula = 0x1E
        for reg, val in ((0x00, 0x70), (0x01, 0x20), (0x02, 0x00)):
            i2c.writeto_mem(0x1E, reg, bytes([val]))
    elif 0x0D in encontrados:                   # QMC5883L
        dir_brujula = 0x0D
        i2c.writeto_mem(0x0D, 0x0B, b"\x01")
        i2c.writeto_mem(0x0D, 0x09, b"\x1D")
    elif 0x2C in encontrados:                   # QMC5883P
        dir_brujula = 0x2C
        for reg, val in ((0x29, 0x06), (0x0B, 0x08), (0x0A, 0xCD)):
            i2c.writeto_mem(0x2C, reg, bytes([val]))
    print("Brujula:", hex(dir_brujula) if dir_brujula else "NO encontrada")


cal = {"ox": 0.0, "oy": 0.0, "sx": 1.0, "sy": 1.0, "inv": False, "norte": 0.0}
try:
    with open("brujula.json") as f:
        cal.update(json.load(f))
    print("Brujula calibrada (brujula.json)")
except (OSError, ValueError):
    print("Brujula SIN calibrar: use 'Calibrar brujula' en el dashboard")


def leer_xy():
    try:
        if dir_brujula == 0x1E:
            x, _, y = struct.unpack(">hhh", i2c.readfrom_mem(0x1E, 0x03, 6))
        elif dir_brujula in (0x0D, 0x2C):
            reg = 0x00 if dir_brujula == 0x0D else 0x01
            x, y, _ = struct.unpack("<hhh", i2c.readfrom_mem(dir_brujula, reg, 6))
        else:
            return None
    except OSError:
        return None
    return x, y


def angulo_sin_norte(x, y):
    xc = (x - cal["ox"]) * cal["sx"]
    yc = (y - cal["oy"]) * cal["sy"]
    if cal["inv"]:
        yc = -yc
    return math.degrees(math.atan2(yc, xc))


def leer_rumbo(anterior):
    xy = leer_xy()
    if xy is None:
        return anterior
    return (angulo_sin_norte(*xy) - cal["norte"] + AJUSTE_RUMBO) % 360


def guardar_brujula():
    try:
        with open("brujula.json", "w") as f:
            json.dump(cal, f)
    except OSError:
        print("No se pudo guardar brujula.json")


# ================================================================== COLOR
p_s0, p_s1, p_s2, p_s3 = Pin(S0, Pin.OUT), Pin(S1, Pin.OUT), Pin(S2, Pin.OUT), Pin(S3, Pin.OUT)
p_out = Pin(OUT, Pin.IN)
p_s0.value(1)          # escala de frecuencia al 20 %
p_s1.value(0)
blanco = [1.0, 1.0, 1.0]
try:
    with open("blanco.json") as f:
        blanco = json.load(f)
except (OSError, ValueError):
    pass


def frecuencia(s2, s3):
    p_s2.value(s2)
    p_s3.value(s3)
    time.sleep_us(500)
    bajo = time_pulse_us(p_out, 0, 20000)
    alto = time_pulse_us(p_out, 1, 20000)
    return 1000000 / (bajo + alto) if bajo > 0 and alto > 0 else 0.0


def leer_rgb_hz():
    return frecuencia(0, 0), frecuencia(1, 1), frecuencia(0, 1)


def balance_blancos():
    """Sensor sobre BLANCO: guarda la referencia (también sin cable, desde el dashboard)."""
    global blanco
    motores(0, 0)
    suma = [0.0, 0.0, 0.0]
    for _ in range(8):
        for i, f in enumerate(leer_rgb_hz()):
            suma[i] += f
    blanco = [max(s / 8, 1.0) for s in suma]
    try:
        with open("blanco.json", "w") as f:
            json.dump(blanco, f)
    except OSError:
        pass
    print("Blanco (Hz):", [round(v) for v in blanco])


try:
    with open("negro.json") as f:
        UMBRAL_NEGRO = json.load(f)["umbral"]
    print("Umbral de negro calibrado:", UMBRAL_NEGRO)
except (OSError, ValueError, KeyError):
    print("Umbral de negro por defecto:", UMBRAL_NEGRO)


def leer_color():
    """Pista negra (C_NEGRO) o fuera de la pista (C_BLANCO), y el RGB medido."""
    fr, fg, fb = leer_rgb_hz()
    rgb = [int(limitar(f / w * 255, 0, 255)) for f, w in zip((fr, fg, fb), blanco)]
    return (C_NEGRO if max(rgb) < UMBRAL_NEGRO else C_BLANCO), rgb


def calibrar_negro():
    """Sensor sobre la pista negra: el umbral queda entre el negro y el piso (255)."""
    global UMBRAL_NEGRO
    motores(0, 0)
    brillo = 0
    for _ in range(8):
        brillo += max(leer_color()[1])
    brillo /= 8
    UMBRAL_NEGRO = int((brillo + 255) / 2)
    try:
        with open("negro.json", "w") as f:
            json.dump({"umbral": UMBRAL_NEGRO, "negro": brillo}, f)
    except OSError:
        pass
    print("Negro:", round(brillo), "-> umbral", UMBRAL_NEGRO)


# ================================================================ ESTADO
modo = MANUAL
estado = DETENIDO
accion = M_NADA
rumbo = 0.0
rumbo_deseado = 0.0
distancia = 400.0
color, rgb = C_DESCONOCIDO, [0, 0, 0]
velocidad = 60
evasiones = 0          # obstáculos esquivados en este recorrido
en_meta = False
cuenta_fuera = 0       # lecturas seguidas fuera de la pista negra
cuenta_negro = 0       # lecturas seguidas sobre la pista negra
paso_barrido = 0
lado_preferido = 1
t_estado = time.ticks_ms()
t_enlace = 0           # último paquete del maestro (0 = nunca)
t_fin_accion = 0       # fin del pulso manual
pasos_aparcar = ()
paso_aparcar = 0
aparcar_frente = False


def error_rumbo(actual, deseado):
    return (deseado - actual + 540) % 360 - 180


def cambiar(e):
    global estado, t_estado
    estado = e
    t_estado = time.ticks_ms()


def en_estado_ms():
    return time.ticks_diff(time.ticks_ms(), t_estado)


def seguir(objetivo, vel):
    err = error_rumbo(rumbo, objetivo)
    base = vel if abs(err) < 45 else vel * 0.35
    motores(limitar(base + KP * err, -100, 100), limitar(base - KP * err, -100, 100))


def girar_hacia(err, g):
    if err > 0:
        motores(g, -g)
    else:
        motores(-g, g)


def frenar_si_cerca(izq, der):
    """No deja avanzar contra un obstáculo (sí deja retroceder y girar)."""
    if izq > 0 and der > 0 and distancia < DIST_FRENO:
        return 0, 0, True
    return izq, der, False


# ------------------------------------------------------------ MANUAL
def control_manual():
    global accion, estado
    ahora = time.ticks_ms()
    if accion != M_NADA and t_enlace and time.ticks_diff(ahora, t_enlace) > 2000:
        accion = M_NADA                            # sin maestro: parar por seguridad
        motores(0, 0)
        estado = SIN_ENLACE
        return
    if accion in (M_ADELANTE, M_ATRAS, M_GIRO_IZQ, M_GIRO_DER) and time.ticks_diff(ahora, t_fin_accion) >= 0:
        accion = M_NADA                            # terminó el pulso
    if accion == M_ADELANTE:
        izq, der, bloqueado = frenar_si_cerca(velocidad, velocidad)
        motores(izq, der)
        estado = BLOQUEADO if bloqueado else MANUAL_ADELANTE
        if bloqueado:
            accion = M_NADA
        return
    if accion == M_ATRAS:
        motores(-velocidad, -velocidad)
        estado = MANUAL_ATRAS
        return
    if accion in (M_GIRO_IZQ, M_GIRO_DER):
        g = max(35, min(velocidad, 70))
        motores(g, -g) if accion == M_GIRO_DER else motores(-g, g)
        estado = MANUAL_GIRO
        return
    if accion == M_GIRANDO:                        # orden "rumbo N"
        err = error_rumbo(rumbo, rumbo_deseado)
        if abs(err) < TOL_RUMBO / 2:
            accion = M_NADA
        else:
            girar_hacia(err, max(30, int(min(velocidad, 70) * min(1.0, abs(err) / 40))))
            estado = MANUAL_GIRO
            return
    motores(0, 0)
    if estado not in (BLOQUEADO, SIN_ENLACE, EN_META):
        estado = DETENIDO


# ------------------------------------------------------------ APARCAR
def iniciar_aparcar(lado):
    """lado: 1 = derecha (en paralelo), -1 = izquierda, 0 = de frente hasta la pared."""
    global modo, pasos_aparcar, paso_aparcar, aparcar_frente, accion
    modo = MANUAL
    accion = M_NADA
    aparcar_frente = lado == 0
    pasos_aparcar = APARCAR_DERECHA if lado > 0 else APARCAR_IZQUIERDA
    paso_aparcar = 0
    cambiar(APARCANDO)


def control_aparcar():
    global paso_aparcar, estado
    v = velocidad
    if aparcar_frente:
        if distancia <= DIST_APARCAR_FRENTE or en_estado_ms() > 8000:
            motores(0, 0)
            estado = DETENIDO
            print("Aparcado de frente a", round(distancia), "cm")
        else:
            motores(v * VEL_APARCAR, v * VEL_APARCAR)
        return
    if paso_aparcar >= len(pasos_aparcar):
        motores(0, 0)
        estado = DETENIDO
        print("Aparcado")
        return
    fi, fd, ms = pasos_aparcar[paso_aparcar]
    if en_estado_ms() < ms:
        motores(v * fi, v * fd)
        return
    paso_aparcar += 1
    cambiar(APARCANDO)


# ------------------------------------------------------------ AUTÓNOMO
paso_evasion = 0


def iniciar_evasion():
    """Vio un obstáculo en la línea: primero se detiene."""
    global evasiones, paso_evasion
    evasiones += 1
    paso_evasion = 0
    motores(0, 0)
    print("Obstaculo", evasiones, "de", OBSTACULOS_PISTA, ": me detengo")
    cambiar(PARADO_OBSTACULO)


def seguir_borde():
    """Seguidor de línea por el borde. Devuelve False si lleva mucho fuera de la línea."""
    v = velocidad
    fuera = cuenta_fuera >= N_FUERA
    t = (cuenta_fuera if fuera else cuenta_negro) * 50     # tiempo en el mismo lado
    if fuera and t >= T_PERDIDO_MS:
        return False
    if t < T_SUAVE_MS:
        rapido, lento = v, v * FRAC_SUAVE
    elif t < T_FUERTE_MS:
        rapido, lento = v * VEL_CURVA, v * VEL_CURVA * FRAC_GIRO
    else:                                          # curva cerrada: gira en su sitio
        g = v * VEL_CURVA
        rapido, lento = g, -g
    # sobre negro gira hacia el blanco; sobre blanco gira hacia la línea
    hacia_linea = fuera
    derecha = (lado_borde > 0) == hacia_linea      # la línea está a la derecha si lado_borde > 0
    izq, der = (rapido, lento) if derecha else (lento, rapido)
    motores(izq, der)
    return True


retrocediendo = False
t_vio_negro = 0
lado_borde = LADO_PISTA   # lado por el que sigue el borde (se corrige solo si se pierde)
memoria = []           # movimientos (izq, der) desde que salió de la pista negra


def recordar_movimiento():
    """Cada 50 ms: guarda lo que hicieron los motores mientras está fuera de la pista."""
    if cuenta_negro > 0:
        del memoria[:]                             # está en la pista: no hay nada que deshacer
    elif modo == AUTONOMO and estado == SEGUIR_PISTA:
        memoria.append((vel_izq, vel_der))
        if len(memoria) > MAX_MEMORIA:
            memoria.pop(0)


def iniciar_busqueda(retroceder=True):
    """Se perdió: RETROCEDE repitiendo al revés lo que hizo desde que salió de la pista,
    así vuelve por el mismo camino; si aun así no la ve, gira a un lado y al otro."""
    global paso_barrido, retrocediendo, t_vio_negro
    paso_barrido = 0
    retrocediendo = retroceder and len(memoria) > 0
    t_vio_negro = 0
    motores(0, 0)
    print("Perdido: retrocedo por donde vine" if retrocediendo else "Perdido: busco la pista")
    cambiar(BUSCAR_PISTA)


def buscar_pista():
    global paso_barrido, lado_preferido, retrocediendo, t_vio_negro, lado_borde
    if retrocediendo:                              # 1) volver por el mismo camino, al revés
        if cuenta_negro >= 1 and not t_vio_negro:
            t_vio_negro = time.ticks_ms()
        listo = t_vio_negro and (time.ticks_diff(time.ticks_ms(), t_vio_negro) >= T_PASAR_MS
                                 or not memoria)    # ya deshizo todo el camino y está en la pista
        if listo:
            motores(0, 0)
            retrocediendo = False
            del memoria[:]
            lado_borde = -lado_borde               # al girar hacia ese lado no estaba la pista:
            print("De vuelta en la pista")         # ahora la busca por el otro lado
            cambiar(SEGUIR_PISTA)                  # sigue el camino desde ahí
            return
        if memoria:
            izq, der = memoria.pop()
            motores(-izq, -der)
            return
        retrocediendo = False                      # deshizo todo y no apareció: buscar girando
        cambiar(BUSCAR_PISTA)
        return
    # 2) gira a un lado y al otro, cada vez más, hasta ver negro
    lado, ms = BARRIDO[paso_barrido % len(BARRIDO)]
    if cuenta_negro >= 2:
        lado_preferido = lado * lado_preferido     # la próxima vez busca primero por ahí
        cambiar(SEGUIR_PISTA)
        return
    g = max(35, int(velocidad * 0.6))
    lado *= lado_preferido
    if en_estado_ms() < ms:
        motores(g * lado, -g * lado)
        return
    paso_barrido += 1
    if paso_barrido % len(BARRIDO) == 0:           # vuelta completa sin pista: avanza un poco
        motores(g, g)
        time.sleep_ms(250)
    cambiar(BUSCAR_PISTA)


def control_autonomo():
    global paso_evasion, lado_borde, evasiones
    v = velocidad
    if estado == BUSCAR_PISTA:
        buscar_pista()
        return
    if estado == SEGUIR_PISTA:
        if distancia < DIST_OBSTACULO:
            iniciar_evasion()
            return
        if not seguir_borde():
            iniciar_busqueda()
        return
    if estado == PARADO_OBSTACULO:                 # 1) quieto frente al obstáculo
        motores(0, 0)
        if en_estado_ms() < T_PARAR_MS:
            return
        if distancia >= DIST_OBSTACULO * 1.5:      # lo quitaron: sigue por la línea
            evasiones -= 1
            cambiar(SEGUIR_PISTA)
            return
        cambiar(EVADIR_GIRO)
        return
    if estado in (EVADIR_GIRO, EVADIR_AVANCE):     # 2) lo rodea, paso a paso
        fi, fd, ms = EVASION[paso_evasion]
        if fi > 0 and fd > 0 and distancia < DIST_FRENO:
            paso_evasion = 0                       # todavía lo tiene enfrente: girar más
            cambiar(EVADIR_GIRO)
            return
        if en_estado_ms() < ms:
            izq, der = (fi, fd) if LADO_ESQUIVE > 0 else (fd, fi)
            motores(izq, der)
            return
        paso_evasion += 1
        if paso_evasion < len(EVASION):
            fi2, fd2, _ = EVASION[paso_evasion]
            cambiar(EVADIR_AVANCE if fi2 > 0 and fd2 > 0 else EVADIR_GIRO)
            return
        cambiar(RETORNO)
        return
    # 3) RETORNO: curva hacia la línea hasta volver a ver negro
    if distancia < DIST_OBSTACULO:
        iniciar_evasion()
        return
    if cuenta_negro >= 1:
        lado_borde = -LADO_ESQUIVE                 # llega desde el lado del esquive:
        cambiar(SEGUIR_PISTA)                      # la línea le queda al otro lado
        return
    if en_estado_ms() > T_REGRESO_MAX_MS:
        iniciar_busqueda(retroceder=False)
        return
    fi, fd = REGRESO
    izq, der = (fi, fd) if LADO_ESQUIVE > 0 else (fd, fi)
    motores(izq, der)


def llegar_meta():
    global modo, en_meta, accion
    en_meta = True
    modo = MANUAL
    accion = M_NADA
    motores(0, 0)
    cambiar(EN_META)
    print("META alcanzada · obstaculos esquivados:", evasiones)


def iniciar_autonomo(desde_aqui):
    global modo, rumbo_deseado, en_meta, lado_borde
    lado_borde = LADO_PISTA
    modo = AUTONOMO
    en_meta = False
    rumbo_deseado = rumbo
    cambiar(SEGUIR_PISTA)
    print("Modo AUTONOMO: siguiendo la pista negra")


def iniciar_manual():
    global modo, accion
    modo = MANUAL
    accion = M_NADA
    motores(0, 0)
    cambiar(DETENIDO)


def reiniciar_ruta():
    global evasiones, en_meta
    evasiones = 0
    en_meta = False
    if estado == EN_META:
        cambiar(DETENIDO)


# --- calibración inalámbrica de la brújula: gira solo 2 vueltas
cal_muestras = []
cal_giro = 0.0
cal_prev = None


def iniciar_cal_brujula():
    global cal_muestras, cal_giro, cal_prev, modo, accion
    modo = MANUAL
    accion = M_NADA
    cal_muestras = []
    cal_giro = 0.0
    cal_prev = None
    cambiar(CALIBRANDO)


def paso_cal_brujula():
    global cal_giro, cal_prev, estado
    xy = leer_xy()
    if xy is not None:
        cal_muestras.append(xy)
        a = math.degrees(math.atan2(xy[1], xy[0]))
        if cal_prev is not None:
            cal_giro += abs((a - cal_prev + 540) % 360 - 180)
        cal_prev = a
    motores(45, -45)
    if cal_giro < 760 and en_estado_ms() < 25000:
        return
    motores(0, 0)
    estado = DETENIDO
    if len(cal_muestras) < 40:
        return
    xs = [m[0] for m in cal_muestras]
    ys = [m[1] for m in cal_muestras]
    rx, ry = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if rx < 1 or ry < 1:
        return
    cal["ox"], cal["oy"] = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    r = (rx + ry) / 2
    cal["sx"], cal["sy"] = r / rx, r / ry
    cal["inv"] = False
    giro = 0.0
    prev = angulo_sin_norte(*cal_muestras[0])
    for x, y in cal_muestras[1:]:
        a = angulo_sin_norte(x, y)
        giro += (a - prev + 540) % 360 - 180
        prev = a
    cal["inv"] = giro < 0
    guardar_brujula()
    print("Brujula calibrada; ahora 'Fijar rumbo' en el dashboard")


def fijar_rumbo(real):
    xy = leer_xy()
    if xy is None:
        return
    cal["norte"] = angulo_sin_norte(*xy) + AJUSTE_RUMBO - real
    guardar_brujula()


# ------------------------------------------------------------ ÓRDENES
def pulso(a, ms):
    global accion, t_fin_accion, modo
    modo = MANUAL
    accion = a
    t_fin_accion = time.ticks_add(time.ticks_ms(), ms)
    if estado in (EN_META, BLOQUEADO, SIN_ENLACE, APARCANDO):
        cambiar(DETENIDO)


def aplicar_comando(a, valor, valor2):
    global velocidad, rumbo_deseado, accion, en_meta
    if a == A_AUTONOMO:
        iniciar_autonomo(False)
    elif a == A_MANUAL:
        iniciar_manual()
    elif a == A_VELOCIDAD:
        velocidad = int(limitar(valor, 0, 100))
    elif a == A_RUMBO:
        rumbo_deseado = valor % 360
        if modo == MANUAL:
            accion = M_GIRANDO
    elif a == A_ADELANTE:
        pulso(M_ADELANTE, valor if valor > 0 else T_PULSO_MS)
    elif a == A_ATRAS:
        pulso(M_ATRAS, valor if valor > 0 else T_PULSO_MS)
    elif a == A_IZQUIERDA:
        pulso(M_GIRO_IZQ, valor if valor > 0 else T_PULSO_GIRO_MS)
    elif a == A_DERECHA:
        pulso(M_GIRO_DER, valor if valor > 0 else T_PULSO_GIRO_MS)
    elif a == A_DETENER:
        iniciar_manual()
    elif a == A_APARCAR:
        iniciar_aparcar(1 if valor > 0 else -1 if valor < 0 else 0)
    elif a == A_REINICIAR_RUTA:
        reiniciar_ruta()
    elif a == A_CAL_BLANCO:
        balance_blancos()
    elif a == A_MARCAR_META:                       # "llegamos a la meta" (app o voz)
        if modo == AUTONOMO:
            llegar_meta()
        else:
            en_meta = True
            motores(0, 0)
            cambiar(EN_META)
    elif a == A_CAL_NEGRO:
        calibrar_negro()
    elif a == A_CAL_BRUJULA:
        iniciar_cal_brujula()
    elif a == A_FIJAR_RUMBO:
        fijar_rumbo(valor % 360)


# ================================================================ ESP-NOW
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
ultima_secuencia = -1


def revisar_comandos():
    global t_enlace, ultima_secuencia
    while True:
        mac, msg = enlace.recv(0)
        if msg is None:
            return
        if len(msg) != struct.calcsize(FMT_COMANDO):
            continue
        tipo, grupo, a, valor, valor2, secuencia = struct.unpack(FMT_COMANDO, msg)
        if tipo != 2 or grupo != GRUPO:
            continue
        t_enlace = time.ticks_ms() or 1
        if a == A_LATIDO:
            continue
        if secuencia == ultima_secuencia:          # el maestro repite cada orden 3 veces
            continue
        ultima_secuencia = secuencia
        aplicar_comando(a, valor, valor2)


def enviar_telemetria():
    banderas = 1 if en_meta else 0
    datos = struct.pack(FMT_TELEMETRIA, 1, GRUPO, modo, estado, color, rgb[0], rgb[1], rgb[2],
                        int(limitar(vel_izq, -100, 100)), int(limitar(vel_der, -100, 100)),
                        velocidad, evasiones & 0xFFFF, rumbo, rumbo_deseado, distancia,
                        time.ticks_ms() & 0xFFFFFFFF, banderas, OBSTACULOS_PISTA)
    try:
        enlace.send(BROADCAST, datos, False)
    except OSError:
        pass


# ============================================================== PROGRAMA
boton = Pin(BOTON, Pin.IN, Pin.PULL_UP)
iniciar_brujula()
rumbo = leer_rumbo(0.0)
rumbo_deseado = rumbo
print("Carro de logistica listo. MAC:", ":".join("%02X" % b for b in sta.config("mac")))

t_control = t_envio = time.ticks_ms()
boton_antes = 1
try:
    while True:
        revisar_comandos()

        b = boton.value()                                     # BOOT: autónomo sí / no
        if boton_antes == 1 and b == 0:
            if modo == AUTONOMO:
                iniciar_manual()
            else:
                reiniciar_ruta()
                iniciar_autonomo(True)
            time.sleep_ms(250)
        boton_antes = b

        ahora = time.ticks_ms()
        if time.ticks_diff(ahora, t_control) >= 50:          # control a 20 Hz
            t_control = ahora
            rumbo = leer_rumbo(rumbo)
            distancia = leer_distancia()
            color, rgb = leer_color()
            if color == C_NEGRO:                              # sobre la pista o fuera
                cuenta_negro += 1
                cuenta_fuera = 0
            else:
                cuenta_fuera += 1
                cuenta_negro = 0
            recordar_movimiento()
            if estado == CALIBRANDO:
                paso_cal_brujula()
            elif estado == APARCANDO:
                control_aparcar()
            elif modo == AUTONOMO:
                control_autonomo()
            else:
                control_manual()
        if time.ticks_diff(ahora, t_envio) >= 100:           # telemetría a 10 Hz
            t_envio = ahora
            enviar_telemetria()
        time.sleep_ms(2)
except KeyboardInterrupt:
    motores(0, 0)
    print("Programa detenido (motores apagados)")