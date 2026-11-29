"""Seguimiento del recorrido del carro por la pista.

El carro no tiene GPS ni encoders, así que la ruta se ESTIMA con la brújula y la
velocidad de los motores (odometría): cada lectura avanza un poco en la
dirección del rumbo. Sirve para ver la forma del recorrido, no para medir exacto.
"""
from __future__ import annotations

import math
import time


class Recorrido:
    def __init__(self, vel_max_cm_s: float = 35.0, obstaculos: int = 3):
        self.vel_max = vel_max_cm_s
        self.obstaculos = obstaculos
        self.vasos_entregados = 0
        self.reiniciar()

    def reiniciar(self):
        self.x = self.y = 0.0
        self.rastro: list[tuple[float, float]] = [(0.0, 0.0)]
        self.marcas_obstaculo: list[tuple[float, float]] = []
        self.punto_meta: tuple[float, float] | None = None
        self.t_inicio: float | None = None
        self.t_meta: float | None = None
        self._evasiones = 0
        self._meta = False
        self._t_ultimo: float | None = None
        self._ignorar_meta_hasta = time.time() + 1.5   # el carro tarda en borrar su meta

    def actualizar(self, e: dict, ahora: float | None = None) -> None:
        """Llamar con cada estado nuevo del carro."""
        ahora = time.time() if ahora is None else ahora
        dt = 0.0 if self._t_ultimo is None else min(1.0, ahora - self._t_ultimo)
        self._t_ultimo = ahora
        if not e.get("conectado"):
            return
        vi, vd = e.get("vel_izq", 0), e.get("vel_der", 0)
        v = (vi + vd) / 2 / 100 * self.vel_max          # cm/s, negativo = atrás
        if abs(v) > 0.5 and self.t_inicio is None and self.t_meta is None:
            self.t_inicio = ahora                       # empieza a contar al primer movimiento
        rumbo = math.radians(e.get("rumbo_actual", 0.0))
        self.x += v * dt * math.sin(rumbo)               # 0° = norte = arriba en el mapa
        self.y += v * dt * math.cos(rumbo)
        if abs(v) > 0.5:
            ux, uy = self.rastro[-1]
            if math.hypot(self.x - ux, self.y - uy) > 1.0:
                self.rastro.append((round(self.x, 1), round(self.y, 1)))
                if len(self.rastro) > 3000:
                    self.rastro = self.rastro[-3000:]
        ev = e.get("evasiones", 0)
        if ev > self._evasiones:                         # esquivó un obstáculo nuevo
            self.marcas_obstaculo.append((self.x, self.y))
        self._evasiones = ev
        meta = bool(e.get("meta")) and ahora >= self._ignorar_meta_hasta
        if meta and not self._meta:                      # acaba de llegar a la meta
            self.t_meta = ahora
            self.punto_meta = (self.x, self.y)
            self.vasos_entregados += 1
        self._meta = meta

    # ----------------------------------------------------------- lecturas
    @property
    def evasiones(self) -> int:
        return self._evasiones

    @property
    def en_meta(self) -> bool:
        return self._meta

    def tiempo_s(self, ahora: float | None = None) -> float:
        if self.t_inicio is None:
            return 0.0
        fin = self.t_meta if self.t_meta is not None else (time.time() if ahora is None else ahora)
        return max(0.0, fin - self.t_inicio)

    def distancia_cm(self) -> float:
        d = 0.0
        for (x1, y1), (x2, y2) in zip(self.rastro, self.rastro[1:]):
            d += math.hypot(x2 - x1, y2 - y1)
        return d

    def progreso(self) -> float:
        """0 a 1: un tercio por cada obstáculo y el final al llegar a la meta."""
        if self._meta:
            return 1.0
        return min(0.95, self._evasiones / (self.obstaculos + 1))
