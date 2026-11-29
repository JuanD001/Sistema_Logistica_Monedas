"""Pruebas de la lógica del dashboard (sin hardware):  python -m pytest -q"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from logistica.asistente import responder            # noqa: E402
from logistica.conexion import CarroSerial            # noqa: E402
from logistica.ruta import Recorrido                  # noqa: E402

E = {"conectado": True, "modo": "manual", "estado": "DETENIDO", "rumbo_actual": 0.0, "rumbo_deseado": 0.0,
     "distancia_cm": 400, "velocidad": 60, "vel_izq": 0, "vel_der": 0, "evasiones": 0,
     "obstaculos_pista": 3, "meta": False, "color": "negro", "rssi": -40}


def cmd(texto, e=E):
    r = responder(texto, e, Recorrido())
    return r["comando"]["accion"] if r["comando"] else None, (r["comando"] or {}).get("valor")


def test_ordenes_basicas():
    assert cmd("avanza") == ("adelante", None)
    assert cmd("Lira, retrocede") == ("atras", None)
    assert cmd("detente") == ("detener", None)
    assert cmd("modo autónomo") == ("modo_autonomo", None)
    assert cmd("velocidad 45") == ("velocidad", 45)
    assert cmd("rumbo 90") == ("rumbo", 90)


def test_aparcar_por_voz():
    assert cmd("aparca a la derecha") == ("aparcar", 1)
    assert cmd("estaciona a la izquierda") == ("aparcar", -1)
    assert cmd("aparca de frente") == ("aparcar", 0)


def test_rechaza_temas_ajenos():
    for q in ("¿cuál es la capital de Francia?", "escribe un poema", "explica la fotosíntesis"):
        r = responder(q, E, Recorrido())
        assert r["comando"] is None and "solo puedo" in r["texto"]


def test_preguntas_usan_datos_en_vivo():
    e = {**E, "evasiones": 2}
    assert "2 de 3" in responder("¿cuántos obstáculos llevas?", e, Recorrido())["texto"]
    assert "noreste" in responder("¿hacia dónde vas?", {**E, "rumbo_actual": 31}, Recorrido())["texto"]


def test_ruta_cuenta_obstaculos_meta_y_vasos():
    rec = Recorrido(vel_max_cm_s=40)
    t = time.time() + 10
    for i in range(20):                       # 2 s avanzando al norte al 50 %
        rec.actualizar({**E, "vel_izq": 50, "vel_der": 50}, ahora=t + i * 0.1)
    assert 35 < rec.y < 45 and abs(rec.x) < 1
    rec.actualizar({**E, "evasiones": 1}, ahora=t + 2.1)
    assert len(rec.marcas_obstaculo) == 1
    rec.actualizar({**E, "evasiones": 1, "meta": True}, ahora=t + 3)
    rec.actualizar({**E, "evasiones": 1, "meta": True}, ahora=t + 3.1)
    assert rec.vasos_entregados == 1 and rec.en_meta and rec.progreso() == 1.0
    assert 2.5 < rec.tiempo_s() < 3.5


def test_conexion_lee_lineas_json():
    c = CarroSerial("COM_PRUEBA_INEXISTENTE")
    c.procesar_linea('# mensaje del maestro')
    c.procesar_linea('{"conectado": true, "rumbo_actual": 12.5, "rumbo_deseado": 10, "meta": false}')
    e = c.leer_estado()
    assert e["conectado"] and e["rumbo_actual"] == 12.5
    assert c.enviar_comando("adelante") is False      # sin puerto abierto no se envía
    c.cerrar()
