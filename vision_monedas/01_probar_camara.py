# -*- coding: utf-8 -*-
"""
01_probar_camara.py - comprueba la cámara y la detección, y calcula la ventana.

    python 01_probar_camara.py --fuente http://TU_IP:8080/video
    python 01_probar_camara.py --fuente http://TU_IP:8080/video --fondo datos/fondo.png

Pon la moneda de 1000 (la más grande) y anota:
  - VENTANA sugerida  -> se usa igual en TODOS los demás scripts (--ventana)
  - mm_por_px         -> 26.7 / diámetro px de la de 1000 (--mm_por_px)

Teclas: f = guardar bandeja VACÍA como fondo | q = salir
"""
import argparse
import os
import time

import cv2
import numpy as np

from comun import Camara, detectar_monedas, dibujar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuente", default="0")
    ap.add_argument("--sin_linterna", action="store_true", help="no prender la linterna del celular")
    ap.add_argument("--fondo", default=None)
    ap.add_argument("--umbral_dif", type=int, default=30)
    ap.add_argument("--area_min", type=int, default=300)
    a = ap.parse_args()

    cam = Camara(a.fuente, linterna=not a.sin_linterna)
    fondo = cv2.imread(a.fondo) if a.fondo and os.path.exists(a.fondo) else None
    hist_diam = []
    t_prev, fps = time.time(), 0.0

    while True:
        frame = cam.leer()
        if frame is None:
            time.sleep(0.01)
            continue
        vis = frame.copy()
        mon = detectar_monedas(frame, fondo, a.umbral_dif, a.area_min)
        ok = [m for m in mon if m["ok"]]
        for m in mon:
            dibujar(vis, m, f"{m['diam_px']:.0f}px" if m["ok"] else m["motivo"])

        if ok:
            hist_diam.append(max(m["diam_px"] for m in ok))
            hist_diam = hist_diam[-30:]
        ahora = time.time()
        fps = 0.9 * fps + 0.1 / max(ahora - t_prev, 1e-3)
        t_prev = ahora

        lineas = [f"fps {fps:4.1f}   monedas ok: {len(ok)}   {'fondo: SI' if fondo is not None else 'fondo: NO (pulsa f con la bandeja vacia)'}"]
        if hist_diam:
            d = float(np.median(hist_diam))
            ventana = int(round(d * 1.2 / 2) * 2)
            lineas.append(f"diametro mayor {d:.1f}px  ->  VENTANA sugerida = {ventana}")
            lineas.append(f"si es la de 1000:  mm_por_px = {26.7 / d:.4f}")
        for i, t in enumerate(lineas):
            cv2.putText(vis, t, (10, 25 + 25 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
            cv2.putText(vis, t, (10, 25 + 25 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

        cv2.imshow("01 probar camara", vis)
        k = cv2.waitKey(1) & 0xFF
        if k == ord("q"):
            break
        if k == ord("f"):
            os.makedirs("datos", exist_ok=True)
            cv2.imwrite("datos/fondo.png", frame)
            fondo = frame.copy()
            print("Fondo guardado en datos/fondo.png  (úsalo con --fondo datos/fondo.png)")

    if hist_diam:
        d = float(np.median(hist_diam))
        print(f"\nDiámetro mayor: {d:.1f} px")
        print(f"VENTANA sugerida: {int(round(d * 1.2 / 2) * 2)}")
        print(f"mm_por_px (si era la de 1000): {26.7 / d:.4f}")
    cam.cerrar()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
