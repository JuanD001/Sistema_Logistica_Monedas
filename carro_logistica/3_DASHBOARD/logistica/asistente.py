"""LIRA · asistente del Sistema de Logística de Monedas Inteligentes (sin internet ni claves).

responder(texto, estado, recorrido) -> {"texto": str, "comando": dict | None, "local": str | None}
  - "comando": orden para el carro, p. ej. {"accion": "aparcar", "valor": 1}
  - "local":   acción del dashboard, p. ej. "reiniciar_ruta"
Habla de todo el proyecto (contador, visión computacional, banda y embalaje, carro,
dashboard, simulación) y controla el carro. Cualquier otro tema lo rechaza.
"""
from __future__ import annotations

import re
import unicodedata

from . import config

RECHAZO = ("Lo siento, solo puedo hablar del Sistema de Logística de Monedas Inteligentes: el contador, "
           "la visión computacional, la banda y el embalaje, el carro y su recorrido.")

PALABRAS_TEMA = (
    "carro", "carrito", "vehiculo", "robot", "rumbo", "brujula", "norte",
    "distancia", "obstaculo", "meta", "pista", "ruta", "recorrido", "vaso", "iman",
    "control", "velocidad", "motor", "llanta", "rueda", "sensor", "color", "piso", "modo",
    "autonom", "manual", "aparca", "estaciona", "parquea", "esp32", "esp-now", "esp now", "espnow",
    "maestro", "esclavo", "proyecto", "logistica", "moneda", "bateria", "avanza", "adelante",
    "retrocede", "atras", "izquierda", "derecha", "gira", "detente", "frena", "estado", "senal",
    "conexion", "enlace", "ultrasonido", "calibr", "vasos", "entrega", "como vas", "cuanto llevas",
    "donde estas", "que haces", "ayuda", "que puedes", "comandos", "quien eres", "como te llamas",
    "hola", "gracias", "l298n", "streamlit", "dashboard", "rapido", "lento", "despacio", "acelera",
    "hacia donde", "donde vas", "grados", "orientate",
    # resto del sistema de logística
    "vision", "camara", "opencv", "imagen", "banda", "cinta", "transportadora", "brazo", "tapa",
    "embalaje", "empaque", "contador", "cuenta las", "pybullet", "urdf", "simulacion", "objetivo",
    "arquitectura", "selector", "cadena", "peso", "pesan", "valen", "valor", "denominacion", "clasific", "parcial",
    "modulo", "etapa", "diferencial", "chatbot", "asistente", "sistema", "materiales",
)
ORDENES_SUELTAS = {"para", "pare", "alto", "stop", "quieto", "sigue", "arriba", "abajo", "reversa"}

NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "veinte": 20, "treinta": 30,
           "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80,
           "noventa": 90, "cien": 100, "ciento": 100}


def normalizar(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[¿?¡!.,;:]", " ", t)).strip()


def quitar_nombre(t: str) -> str:
    for alias in sorted(config.ALIAS_VOZ, key=len, reverse=True):
        a = normalizar(alias)
        if t.startswith(a + " "):
            return t[len(a) + 1:]
        if t == a:
            return ""
    return t


def numero(t: str) -> int | None:
    m = re.search(r"-?\d+", t)
    if m:
        return int(m.group())
    total, visto = 0, False
    for p in t.split():
        if p in NUMEROS:
            total += NUMEROS[p]
            visto = True
    return total if visto else None


def punto_cardinal(g: float) -> str:
    return ("norte", "noreste", "este", "sureste", "sur", "suroeste", "oeste", "noroeste")[int(((g % 360) + 22.5) // 45) % 8]


def es_del_tema(t: str) -> bool:
    return t in ORDENES_SUELTAS or any(p in t for p in PALABRAS_TEMA)


def _cmd(accion, valor=None, valor2=None):
    return {"accion": accion, "valor": valor, "valor2": valor2}


def _r(texto, comando=None, local=None):
    return {"texto": texto, "comando": comando, "local": local}


# ------------------------------------------------------------------ órdenes
def orden(t: str, e: dict):
    """Devuelve la respuesta si el texto es una orden; si no, None."""
    if re.search(r"\b(aparca|aparcar|aparque|estaciona|estacionar|parquea|parquear|aparcamiento)", t):
        if "derecha" in t:
            return _r("Aparco en paralelo a la derecha.", _cmd("aparcar", 1))
        if "izquierda" in t:
            return _r("Aparco en paralelo a la izquierda.", _cmd("aparcar", -1))
        return _r("Aparco de frente: avanzo despacio hasta quedar cerca de la pared.", _cmd("aparcar", 0))
    if re.search(r"\b(detente|detenerse|para|parar|pare|alto|frena|frenar|stop|quieto)\b", t):
        return _r("Me detengo.", _cmd("detener"))
    if re.search(r"(marca(r)? (la )?meta|llegamos (a la )?meta|estamos en la meta|ya llegamos)", t):
        return _r("Marco la meta: me detengo y cuento un vaso entregado.", _cmd("marcar_meta"))
    if re.search(r"(reinicia|reiniciar|nuevo recorrido|otra vez|empezar de nuevo|nueva ruta)", t):
        return _r("Listo, empiezo un recorrido nuevo: obstáculos en cero y meta sin marcar.",
                  _cmd("reiniciar_ruta"), "reiniciar_ruta")
    if re.search(r"(modo autonomo|autonomo|automatico|ve solo|anda solo|maneja solo)", t):
        return _r("Paso a modo autónomo: sigo la pista negra por su borde y esquivo los obstáculos.",
                  _cmd("modo_autonomo"))
    if re.search(r"(modo manual|manual)", t):
        return _r("Paso a modo manual. Puede usar las flechas de la app o la voz.", _cmd("modo_manual"))
    if "velocidad" in t or "rapido" in t or "lento" in t or "despacio" in t:
        actual = int(e.get("velocidad") or 60)
        n = numero(t)
        if n is None and ("rapido" in t or "acelera" in t):
            n = actual + 10
        elif n is None and ("lento" in t or "despacio" in t):
            n = actual - 10
        if n is not None:
            n = max(20, min(100, n))
            return _r(f"Velocidad al {n} %.", _cmd("velocidad", n))
    if "rumbo" in t or "grados" in t or "orientate" in t:
        n = numero(t)
        if n is not None:
            n %= 360
            return _r(f"Me oriento a {n} grados, hacia el {punto_cardinal(n)}.", _cmd("rumbo", n))
    segundos = None
    m = re.search(r"(\d+|un|una|dos|tres|cuatro|cinco)\s*segundo", t)
    if m:
        segundos = numero(m.group(1)) or 1
    ms = min(5000, segundos * 1000) if segundos else None
    if re.search(r"\b(avanza|avanzar|adelante|arriba|sigue|siga|camina)\b", t):
        return _r("Avanzo." if not ms else f"Avanzo {segundos} segundos.", _cmd("adelante", ms))
    if re.search(r"\b(retrocede|retroceder|atras|reversa|abajo|devuelvete)\b", t):
        return _r("Retrocedo." if not ms else f"Retrocedo {segundos} segundos.", _cmd("atras", ms))
    if "izquierda" in t:
        return _r("Giro a la izquierda.", _cmd("izquierda", ms))
    if "derecha" in t:
        return _r("Giro a la derecha.", _cmd("derecha", ms))
    return None


# ------------------------------------------------------------------ proyecto completo
def proyecto(t: str) -> str | None:
    """Explicaciones del Sistema de Logística de Monedas Inteligentes (no usan datos en vivo)."""
    if re.search(r"(que es el proyecto|de que trata|explica(me)? (el |todo el |este )?(proyecto|sistema)|"
                 r"como funciona (el|todo el) (proyecto|sistema)|arquitectura|etapas|modulos|todo el proyecto|"
                 r"sistema de logistica)", t):
        return ("Es un Sistema de Logística de Monedas Inteligentes con la ESP32. Tiene cuatro etapas. "
                "Primero, el contador de monedas las recibe una por una. "
                "Segundo, una cámara con visión computacional identifica cada moneda y un selector la manda "
                "al vaso que le corresponde, en una cadena de vasos. "
                "Tercero, la banda transportadora lleva los vasos y dos brazos robóticos los embalan y les "
                "ponen la tapa. Cuarto, yo, el carro, recibo el vaso tapado, lo sujeto con imanes y lo llevo "
                "por la pista negra, esquivando tres obstáculos, hasta la meta. Todo se ve en un dashboard en "
                "tiempo real y se puede consultar por voz conmigo.")
    if re.search(r"(vision|camara|opencv|imagen|como (reconoce|identifica|distingue|clasifica)|"
                 r"reconocer las monedas|identificar las monedas|selector|cadena de vasos)", t):
        return ("La visión computacional es el diferencial del grupo: un selector en cadena de vasos de monedas. "
                "Una cámara mira la banda desde arriba y, con OpenCV, separa cada moneda del fondo, mide su "
                "diámetro en píxeles y revisa su color. Como cada denominación tiene un tamaño distinto, y las "
                "de quinientos y mil son bimetálicas, con eso sabe qué moneda es. Luego la ESP32 mueve el selector "
                "para que caiga en su vaso, y el sistema suma la cantidad, el valor y el peso.")
    if re.search(r"(denominacion|que monedas|cuales monedas|monedas colombianas|tipos de moneda)", t):
        return ("Se trabaja con monedas colombianas de cincuenta, cien, doscientos, quinientos y mil pesos. "
                "Se distinguen por el diámetro, que crece con el valor, y por el color: las de quinientos y "
                "mil tienen dos metales.")
    if re.search(r"(contador)", t):
        return ("El contador de monedas es la entrada del sistema: recibe las monedas una a una para que la "
                "cámara las identifique y el sistema lleve la cuenta de cuántas hay, cuánto valen y cuánto pesan.")
    if re.search(r"(banda|cinta|transportadora|brazo|tapa|embalaje|empaque)", t):
        return ("El módulo de transporte y embalaje es una banda transportadora que mueve los vasos con monedas. "
                "Dos brazos robóticos los toman: uno los acomoda y el otro les pone la tapa. Ya tapado, el vaso "
                "pasa al carro, que lo lleva hasta la meta.")
    if re.search(r"(peso|pesan|pesa |valor|valen|cuanto dinero|cuantas monedas|cantidad de monedas)", t):
        return ("El peso, la cantidad y el valor de las monedas los calcula el módulo de visión y conteo. "
                "En este dashboard del carro yo tengo los datos del recorrido: obstáculos, meta, rumbo y vasos entregados.")
    if re.search(r"(pybullet|urdf|simulacion|simulado|modelo 3d|gemelo)", t):
        return ("El sistema también se simula en PyBullet, con el modelo URDF que compartió el profesor: el "
                "contenedor de monedas, la banda, los brazos que tapan el vaso y el carro. Así se prueba el "
                "funcionamiento antes de armarlo y se compara con el montaje real.")
    if re.search(r"(objetivo|para que es|meta del proyecto|que se busca)", t):
        return ("El objetivo es diseñar e implementar con la ESP32 un sistema logístico de monedas inteligente: "
                "contar y clasificar monedas, embalarlas en vasos y llevarlos en un carro por una pista con tres "
                "obstáculos hasta la meta, todo conectado sin cables a una aplicación en Streamlit con un "
                "dashboard en tiempo real y un asistente de voz.")
    if re.search(r"(diferencial|grupo cinco|grupo 5)", t):
        return ("El diferencial del grupo cinco es el selector en cadena de vasos por visión computacional, "
                "controlado con la ESP32, y el aparcamiento del carro por voz, que es lo que hago cuando me "
                "dice: aparca a la derecha.")
    if re.search(r"(chatbot|asistente|para que sirves|que haces tu)", t):
        return (f"Soy {config.NOMBRE}, el asistente por voz del proyecto. Explico cómo funciona el sistema, "
                "leo los datos del carro en tiempo real y le doy órdenes: moverse, ir en autónomo o aparcar.")
    if re.search(r"(materiales|componentes|que usaron|hardware)", t):
        return ("En el carro: una ESP32-S3, un puente H L298N con dos motores, un ultrasonido HC-SR04, una brújula "
                "GY-273, un sensor de color TCS3200 mirando la pista, un imán para el vaso y la batería. "
                "Otra ESP32 hace de maestro conectada al computador, y la cámara se usa para la visión computacional.")
    return None


# ------------------------------------------------------------------ preguntas
def pregunta(t: str, e: dict, rec) -> str | None:
    con = e.get("conectado")
    sin = "No tengo datos del carro ahora mismo: revise que esté encendido y que el maestro esté conectado."
    if re.search(r"(quien eres|como te llamas|tu nombre|que eres)", t):
        return (f"Soy {config.NOMBRE}, Logística Inteligente de Recorrido Autónomo, el asistente por voz del "
                f"Sistema de Logística de Monedas. Explico todo el proyecto y manejo el carro que lleva el vaso hasta la meta.")
    p = proyecto(t)
    if p:
        return p
    if re.search(r"(explica(me)? (el |tu |este )?carro|como funciona el carro|para que sirve (el|este) carro|"
                 r"que hace el carro)", t):
        return ("El carro es la última etapa del sistema de logística de monedas: recibe el vaso tapado, "
                "lo sujeta con imanes y lo lleva por una pista negra con tres obstáculos hasta la meta. "
                "Una ESP32-S3 en el carro mueve los motores y lee la brújula, el ultrasonido y el sensor de color. "
                "Una ESP32 maestro, conectada al computador, le pasa las órdenes de la app por ESP-NOW. "
                "Este dashboard muestra el recorrido y yo respondo por voz.")
    if re.search(r"(maestro|esclavo|esp now|espnow|comunica)", t):
        return ("Son dos ESP32. La esclava va en el carro, con batería y sin cable: decide y se mueve sola. "
                "La maestro está conectada por USB al computador y reenvía las órdenes de la app por ESP-NOW. "
                "El carro manda sus datos diez veces por segundo; si pierde el enlace en manual, se detiene.")
    if re.search(r"(como aparca|aparcamiento por voz|como estaciona|tipos de aparca)", t):
        return ("Puedo aparcar de tres formas. Diga: aparca de frente, y avanzo despacio hasta quedar a unos doce "
                "centímetros de la pared. Diga: aparca a la derecha o a la izquierda, y hago la maniobra en paralelo, "
                "retrocediendo en dos curvas y enderezando al final.")
    if not con:
        if re.search(r"(rumbo|brujula|distancia|obstaculo|meta|estado|velocidad|color|como vas|donde)", t):
            return sin
    if re.search(r"(obstaculo)", t):
        ev = e.get("evasiones", 0)
        total = e.get("obstaculos_pista", config.OBSTACULOS_PISTA)
        cerca = f" Ahora tengo algo a {e.get('distancia_cm', 0):.0f} centímetros." if e.get("obstaculo") else ""
        return f"Llevo {ev} de {total} obstáculos esquivados en este recorrido.{cerca}"
    if "meta" in t:
        if e.get("meta"):
            return f"Sí, llegué a la meta en {rec.tiempo_s():.0f} segundos. Vasos entregados: {rec.vasos_entregados}."
        return f"Todavía no llego a la meta. Llevo {e.get('evasiones', 0)} obstáculos y {rec.tiempo_s():.0f} segundos."
    if re.search(r"(vasos|entrega)", t):
        return f"He entregado {rec.vasos_entregados} vasos en la meta durante esta sesión."
    if re.search(r"(tiempo|cuanto llevas|cuanto tard)", t):
        return f"El recorrido actual lleva {rec.tiempo_s():.0f} segundos y unos {rec.distancia_cm() / 100:.1f} metros estimados."
    if re.search(r"(rumbo|brujula|direccion|hacia donde|orientacion|norte)", t):
        r = e.get("rumbo_actual", 0.0)
        return (f"Voy a {r:.0f} grados, hacia el {punto_cardinal(r)}. El rumbo deseado es "
                f"{e.get('rumbo_deseado', 0):.0f} grados.")
    if re.search(r"(distancia|que tan cerca|ultrasonido|adelante hay)", t):
        d = e.get("distancia_cm", 400)
        return "No veo nada al frente." if d >= 390 else f"Lo más cercano al frente está a {d:.0f} centímetros."
    if re.search(r"(color|piso|suelo)", t):
        if e.get("color") == "negro":
            return "El sensor de color ve negro: estoy sobre la pista."
        return "El sensor de color no ve negro: estoy fuera de la pista."
    if re.search(r"(velocidad|motor|llanta|rueda)", t):
        return (f"La velocidad está al {e.get('velocidad', 0)} %. Ahora mismo el motor izquierdo va al "
                f"{e.get('vel_izq', 0)} % y el derecho al {e.get('vel_der', 0)} %.")
    if re.search(r"(senal|conexion|enlace|bateria)", t):
        return f"El enlace ESP-NOW está activo con una señal de {e.get('rssi', 0)} dBm."
    if re.search(r"(estado|como vas|que haces|donde estas|como estas)", t):
        est = config.ESTADOS_LEGIBLES.get(e.get("estado", ""), e.get("estado", "?"))
        modo = "autónomo" if e.get("modo") == "autonomo" else "manual"
        return (f"Estoy en modo {modo}, {est}. Llevo {e.get('evasiones', 0)} obstáculos esquivados"
                f"{' y ya llegué a la meta' if e.get('meta') else ''}.")
    if re.search(r"(sensor|como ves|que mides)", t):
        return ("Tengo tres sensores: una brújula GY-273 para el rumbo, un ultrasonido HC-SR04 que ve los "
                "obstáculos al frente y un sensor de color TCS3200 mirando al piso, que sabe si estoy sobre la pista negra.")
    if re.search(r"(ayuda|que puedes|comandos|que sabes)", t):
        return ("Puede decirme: avanza, retrocede, izquierda, derecha, detente, modo autónomo, modo manual, "
                "velocidad 50, rumbo 90, aparca de frente, aparca a la derecha o a la izquierda, llegamos a la meta "
                "y nuevo recorrido. "
                "También puede preguntarme por los obstáculos, la meta, el rumbo o la distancia.")
    if re.search(r"\b(hola|buenas|buenos)\b", t):
        return f"Hola, soy {config.NOMBRE}. ¿Qué hacemos con el carro?"
    if "gracias" in t:
        return "Con gusto."
    return None


def responder(texto: str, estado: dict, recorrido) -> dict:
    t = quitar_nombre(normalizar(texto))
    if not t:
        return _r("¿Sí? Dígame qué hago con el carro.")
    if not es_del_tema(t):
        return _r(RECHAZO)
    es_pregunta = texto.strip().startswith("¿") or re.match(
        r"(que|cual|cuanto|cuantos|como|donde|hacia|ya|llegaste|tienes|hay|quien|para que|explica|por que)\b", t)
    if not es_pregunta:
        r = orden(t, estado)
        if r:
            return r
    p = pregunta(t, estado, recorrido)
    if p:
        return _r(p)
    r = orden(t, estado)
    if r:
        return r
    return _r("Puedo explicarle el proyecto, la visión computacional o el embalaje, y manejar el carro. "
              "Pruebe con: ¿qué es el proyecto?, ¿cómo reconoce las monedas?, avanza, aparca a la derecha "
              "o ¿cuántos obstáculos llevas?")