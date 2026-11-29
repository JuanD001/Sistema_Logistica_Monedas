# -*- coding: utf-8 -*-
"""
07_clasificar_y_enviar.py - reconocimiento en vivo + orden al ESP32.

    python 07_clasificar_y_enviar.py --fuente http://TU_IP:8080/video --modelo modelo/modelo.onnx ^
        --fondo datos/fondo.png --ventana 160 --mm_por_px 0.085 --puerto COM3

Sin --puerto funciona igual pero solo muestra en pantalla (modo prueba).

Cómo decide:
  1. Cada moneda se clasifica girada 0/90/180/270° y se promedia (TTA).
  2. Se promedian los últimos --hist fotogramas de esa moneda.
  3. Si hay --mm_por_px, el diámetro medido corrige las probabilidades.
  4. RECIPIENTE = suma de todas las clases que van a ese recipiente
     (recipiente 0 = 50 vieja + 50 nueva + 1000). Si supera
     --umbral, se envía al ESP32 en ese instante (una sola vez por moneda).
  5. VERSIÓN (vieja/nueva) se muestra aparte; con poca confianza sale "¿?".

Teclas: q salir | f guardar fondo vacío | 0-3 mover servo a mano | r reiniciar conteo
"""
import argparse
import os
import threading
import time
from collections import deque

import cv2
import numpy as np

from comun import (NOMBRE_RECIPIENTE, Camara, Clasificador, aplicar_diametro,
                   decidir, detectar_monedas, recortar, version)


class ESP32:
    def __init__(self, puerto, baud=115200):
        self.ser = None
        if not puerto:
            print("[serie] sin --puerto: modo prueba (no se envía nada)")
            return
        import serial
        self.ser = serial.Serial(puerto, baud, timeout=0.05)
        time.sleep(2.0)                      # el ESP32 se reinicia al abrir el puerto
        self.ser.reset_input_buffer()
        threading.Thread(target=self._escuchar, daemon=True).start()
        print(f"[serie] conectado a {puerto}")

    def _escuchar(self):
        while self.ser and self.ser.is_open:
            try:
                ln = self.ser.readline().decode(errors="ignore").strip()
                if ln:
                    print(f"[ESP32] {ln}")
            except Exception:
                break

    def enviar(self, recipiente, texto=""):
        msg = f"B{recipiente} {texto}".strip() + "\n"
        if self.ser:
            self.ser.write(msg.encode())
            self.ser.flush()
        print(f"[->ESP32] {msg.strip()}   (recipiente de {NOMBRE_RECIPIENTE.get(recipiente, '?')})")

    def cerrar(self):
        if self.ser:
            self.ser.close()


class Pista:
    _n = 0

    def __init__(self, m, hist):
        Pista._n += 1
        self.id = Pista._n
        self.cx, self.cy = m["cx"], m["cy"]
        self.hist = deque(maxlen=hist)
        self.diams = deque(maxlen=hist)
        self.perdidos = 0
        self.enviada = False


def emparejar(pistas, monedas, dist_max, hist):
    usadas = set()
    for m in monedas:
        mejor, dmin = None, dist_max
        for t in pistas:
            if t.id in usadas:
                continue
            d = np.hypot(m["cx"] - t.cx, m["cy"] - t.cy)
            if d < dmin:
                mejor, dmin = t, d
        if mejor is None:
            mejor = Pista(m, hist)
            pistas.append(mejor)
        mejor.cx, mejor.cy = m["cx"], m["cy"]
        mejor.perdidos = -1
        usadas.add(mejor.id)
        m["pista"] = mejor
    for t in pistas:
        t.perdidos += 1
    return [t for t in pistas if t.perdidos <= 8]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuente", default="0")
    ap.add_argument("--sin_linterna", action="store_true", help="no prender la linterna del celular")
    ap.add_argument("--modelo", default="modelo/modelo.onnx")
    ap.add_argument("--fondo", default=None)
    ap.add_argument("--ventana", type=int, required=True, help="la MISMA que en la captura")
    ap.add_argument("--puerto", default=None, help="COM3, COM4... (Windows)")
    ap.add_argument("--mm_por_px", type=float, default=None)
    ap.add_argument("--sigma_mm", type=float, default=0.8)
    ap.add_argument("--peso_diam", type=float, default=1.0)
    ap.add_argument("--umbral", type=float, default=0.85, help="confianza mínima del recipiente")
    ap.add_argument("--umbral_version", type=float, default=0.70)
    ap.add_argument("--min_frames", type=int, default=3)
    ap.add_argument("--hist", type=int, default=7)
    ap.add_argument("--espera", type=float, default=1.0, help="s sin enviar tras una moneda")
    ap.add_argument("--norm", default="auto", choices=["auto", "imagenet", "tm", "01"])
    ap.add_argument("--sin_tta", action="store_true")
    ap.add_argument("--umbral_dif", type=int, default=30)
    ap.add_argument("--area_min", type=int, default=300)
    a = ap.parse_args()

    clf = Clasificador(a.modelo, a.norm)
    esp = ESP32(a.puerto)
    cam = Camara(a.fuente, linterna=not a.sin_linterna)
    ruta_fondo = a.fondo or "datos/fondo.png"
    fondo = cv2.imread(ruta_fondo) if os.path.exists(ruta_fondo) else None
    if fondo is None:
        print(f"[aviso] no encontré el fondo '{os.path.abspath(ruta_fondo)}': quita las monedas y pulsa f")

    pistas, ultimo_envio, t_prev, fps, conteo = [], 0.0, time.time(), 0.0, {}
    print("Listo. q = salir, f = guardar fondo, 0-3 = mover servo a mano")

    while True:
        frame = cam.leer()
        if frame is None:
            time.sleep(0.01)
            continue
        vis = frame.copy()
        monedas = detectar_monedas(frame, fondo, a.umbral_dif, a.area_min)
        buenas = [m for m in monedas if m["ok"]]
        pistas = emparejar(pistas, buenas, a.ventana * 0.5, a.hist)

        if buenas:
            P = clf.probabilidades([recortar(frame, m, a.ventana) for m in buenas], tta=not a.sin_tta)
            for m, p in zip(buenas, P):
                m["pista"].hist.append(p)
                m["pista"].diams.append(m["diam_px"])

        ahora = time.time()
        for m in monedas:
            x, y, r = int(m["cx"]), int(m["cy"]), int(m["diam_px"] / 2)
            if not m["ok"]:
                cv2.circle(vis, (x, y), r, (0, 0, 255), 2)
                cv2.putText(vis, m["motivo"], (x - r, y - r - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
                continue
            t = m["pista"]
            p = np.mean(t.hist, axis=0)
            dmm = float(np.median(t.diams)) * a.mm_por_px if a.mm_por_px else None
            p = aplicar_diametro(p, clf.clases, dmm, a.sigma_mm, a.peso_diam)
            dec = decidir(p, clf.clases)
            confirmada = dec is not None and len(t.hist) >= a.min_frames and dec["conf_recipiente"] >= a.umbral

            color = (0, 255, 0) if confirmada else (0, 200, 255)
            cv2.circle(vis, (x, y), r, color, 2)
            if dec is None:
                etiqueta = "?"
            else:
                ver = version(dec["clase"])
                if ver and dec["conf_version"] < a.umbral_version:
                    ver = "vieja/nueva?"
                etiqueta = ("" if confirmada else "? ") + f"{dec['denom']} {ver}".strip() + f" {dec['conf_recipiente']:.2f}"
            if dmm:
                etiqueta += f" {dmm:.1f}mm"
            cv2.putText(vis, etiqueta, (x - r, y - r - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

            if confirmada and not t.enviada and ahora - ultimo_envio >= a.espera:
                rec = dec["recipiente"]
                esp.enviar(rec, f"{dec['clase']} {dec['conf_clase']:.2f}")
                t.enviada = True
                ultimo_envio = ahora
                conteo[dec["clase"]] = conteo.get(dec["clase"], 0) + 1
                print(f"[moneda] {dec['clase']} -> recipiente {rec} ({NOMBRE_RECIPIENTE[rec]})  "
                      f"conf. recipiente {dec['conf_recipiente']:.2f}  conf. versión {dec['conf_version']:.2f}")

        fps = 0.9 * fps + 0.1 / max(ahora - t_prev, 1e-3)
        t_prev = ahora
        cv2.putText(vis, f"fps {fps:4.1f}  monedas ok {len(buenas)}", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        for i, (c, n) in enumerate(sorted(conteo.items())):
            cv2.putText(vis, f"{c}: {n}", (10, 50 + 20 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)

        cv2.imshow("07 clasificador de monedas", vis)
        k = cv2.waitKey(1) & 0xFF
        if k == ord("q"):
            break
        elif k == ord("f"):
            os.makedirs("datos", exist_ok=True)
            cv2.imwrite("datos/fondo.png", frame)
            fondo = frame.copy()
            print("[fondo] guardado en datos/fondo.png")
        elif ord("0") <= k <= ord("3"):
            esp.enviar(k - ord("0"), "manual")
        elif k == ord("r"):
            pistas, conteo = [], {}

    cam.cerrar()
    esp.cerrar()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
