"""Valores que se pueden ajustar sin tocar la lógica."""

PUERTO_MAESTRO = "COM3"          # ESP32 normal conectada por USB (el carro va sin cable)
BAUDIOS = 115200

NOMBRE = "LIRA"                  # Logística Inteligente de Recorrido Autónomo
                                 # (la lira también fue una moneda)
ALIAS_VOZ = ["lira", "lyra", "lila", "lida", "lirá", "ira", "lira,"]

OBSTACULOS_PISTA = 3             # la pista tiene 3 obstáculos
VEL_MAX_CM_S = 35.0              # velocidad aproximada del carro al 100 % (para dibujar la ruta)
COLOR_META = "verde"             # el mismo color que COLOR_META en el main.py del carro

COLOR_HEX = {"negro": "#222222", "blanco": "#f4f4f4", "rojo": "#e53935", "amarillo": "#fdd835",
             "verde": "#43a047", "azul": "#1e88e5", "desconocido": "#9e9e9e"}

ESTADOS_LEGIBLES = {
    "DETENIDO": "detenido",
    "MANUAL_ADELANTE": "avanzando (manual)",
    "MANUAL_ATRAS": "retrocediendo (manual)",
    "MANUAL_GIRO": "girando (manual)",
    "BLOQUEADO": "frenado por un obstáculo cercano",
    "SEGUIR_RUMBO": "siguiendo el rumbo (autónomo)",
    "EVADIR_GIRO": "girando para esquivar un obstáculo",
    "EVADIR_AVANCE": "pasando al lado del obstáculo",
    "RETORNO": "volviendo al rumbo después de esquivar",
    "SIN_ENLACE": "detenido porque perdió el enlace con el maestro",
    "APARCANDO": "aparcando",
    "EN_META": "en la meta",
    "CALIBRANDO": "calibrando la brújula",
}
