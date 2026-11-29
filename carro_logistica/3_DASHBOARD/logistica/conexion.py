"""Conexión por USB con la ESP32 maestro.

El maestro imprime una línea JSON por cada lectura del carro (10 por segundo) y
recibe órdenes como texto: "adelante", "aparcar 1", "fijar_rumbo 31"...
Un hilo lee el puerto en segundo plano para que la página nunca se congele.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque

try:
    import serial
    from serial.tools import list_ports
except ImportError:          # pragma: no cover - pyserial falta
    serial = None
    list_ports = None


def describir_puertos() -> list[tuple[str, str]]:
    """[(COM3, 'maestro ESP32 · 1a86:7523'), ...] para elegir el puerto correcto."""
    if list_ports is None:
        return []
    salida = []
    for p in list_ports.comports():
        vid_pid = f"{p.vid:04x}:{p.pid:04x}" if p.vid is not None else "?"
        if vid_pid == "1a86:7523":
            tipo = "maestro ESP32 (CH340)"
        elif vid_pid in ("1a86:55d3", "303a:4001", "303a:1001"):
            tipo = "ESP32-S3 del carro (no elegir)"
        else:
            tipo = p.description or "otro"
        salida.append((p.device, f"{p.device} · {tipo} · {vid_pid}"))
    return salida


class CarroSerial:
    """Carro visto a través del maestro. Misma interfaz para el dashboard y las pruebas."""

    TIEMPO_SIN_DATOS = 2.0      # s sin líneas del carro = desconectado

    def __init__(self, puerto: str, baudios: int = 115200):
        self.puerto = puerto
        self.baudios = baudios
        self.ultimo_error = ""
        self.historial: deque = deque(maxlen=600)   # (t, rumbo, deseado)
        self._estado: dict = {"conectado": False}
        self._t_dato = 0.0
        self._t0 = time.time()
        self._lock = threading.Lock()
        self._ser = None
        self._vivo = True
        self._hilo = threading.Thread(target=self._leer, daemon=True)
        self._hilo.start()

    # ------------------------------------------------------------ puerto
    def _abrir(self):
        if serial is None:
            self.ultimo_error = "Falta pyserial: python -m pip install pyserial"
            return None
        try:
            ser = serial.Serial()
            ser.port = self.puerto
            ser.baudrate = self.baudios
            ser.timeout = 0.5
            ser.dtr = False          # no reiniciar ni dejar la ESP32 en modo descarga
            ser.rts = False
            ser.open()
            self.ultimo_error = ""
            return ser
        except Exception as e:      # noqa: BLE001 - se muestra al usuario
            self.ultimo_error = f"No se pudo abrir {self.puerto}: {e}"
            return None

    def _leer(self):
        while self._vivo:
            if self._ser is None:
                self._ser = self._abrir()
                if self._ser is None:
                    time.sleep(1.5)
                    continue
            try:
                linea = self._ser.readline()
            except Exception as e:  # noqa: BLE001 - cable desconectado, etc.
                self.ultimo_error = f"Se perdió {self.puerto}: {e}"
                try:
                    self._ser.close()
                except Exception:   # noqa: BLE001
                    pass
                self._ser = None
                time.sleep(1.0)
                continue
            if linea:
                self.procesar_linea(linea.decode("utf-8", "ignore"))

    def procesar_linea(self, texto: str) -> None:
        texto = texto.strip()
        if not texto.startswith("{"):
            return                     # mensajes "# ..." del maestro
        try:
            datos = json.loads(texto)
        except ValueError:
            return
        with self._lock:
            if datos.get("conectado"):
                self._estado = datos
                self._t_dato = time.time()
                self.historial.append((round(time.time() - self._t0, 1),
                                       datos.get("rumbo_actual", 0.0), datos.get("rumbo_deseado", 0.0)))
            else:
                self._estado = {**self._estado, "conectado": False}

    # ------------------------------------------------------------ uso
    def leer_estado(self) -> dict:
        with self._lock:
            e = dict(self._estado)
        if time.time() - self._t_dato > self.TIEMPO_SIN_DATOS:
            e["conectado"] = False
        return e

    def enviar_comando(self, accion: str, valor=None, valor2=None) -> bool:
        partes = [accion] + [str(int(v)) for v in (valor, valor2) if v is not None]
        if self._ser is None:
            self.ultimo_error = self.ultimo_error or f"{self.puerto} no está abierto"
            return False
        try:
            self._ser.write((" ".join(partes) + "\n").encode())
            return True
        except Exception as e:      # noqa: BLE001
            self.ultimo_error = f"No se pudo enviar: {e}"
            return False

    def cerrar(self):
        self._vivo = False
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:       # noqa: BLE001
                pass
