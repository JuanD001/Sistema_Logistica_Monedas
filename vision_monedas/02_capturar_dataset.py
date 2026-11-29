# -*- coding: utf-8 -*-
"""
02_capturar_dataset.py - captura fotos ya etiquetadas de cada moneda.

    python 02_capturar_dataset.py --fuente http://TU_IP:8080/video --fondo datos/fondo.png --ventana 160 --intervalo 0.5

Cada vez que ejecutas el script es una SESIÓN nueva (fecha y hora).
Para que la clase quede bien etiquetada, solo guarda cuando hay EXACTAMENTE
una moneda válida en la imagen.

Teclas:
  1 50_vieja   2 50_nueva   3 100_vieja  4 100_nueva  5 200_vieja
  6 200_nueva  7 500_vieja  8 500_nueva  9 1000
  ESPACIO = guardar una foto      c = captura continua (cada --intervalo s)
  f = guardar la bandeja VACÍA como fondo (hazlo aquí mismo si ves círculos rojos)
  q = salir

Se guarda en:  <salida>/crops/<clase>/<sesion>_<n>.png  y  <salida>/metadatos.csv
"""
import argparse
import csv
import os
import time
from datetime import datetime

import cv2

from comun import CLASES, Camara, detectar_monedas, dibujar, recortar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuente", default="0")
    ap.add_argument("--sin_linterna", action="store_true", help="no prender la linterna del celular")
    ap.add_argument("--fondo", default=None)
    ap.add_argument("--ventana", type=int, required=True, help="la de 01_probar_camara.py")
    ap.add_argument("--intervalo", type=float, default=0.5)
    ap.add_argument("--salida", default="datos")
    ap.add_argument("--umbral_dif", type=int, default=30)
    ap.add_argument("--area_min", type=int, default=300)
    ap.add_argument("--max_frames", type=int, default=0, help="(solo pruebas) salir tras N fotogramas")
    a = ap.parse_args()

    sesion = datetime.now().strftime("s%Y%m%d-%H%M%S")
    os.makedirs(os.path.join(a.salida, "crops"), exist_ok=True)
    meta_path = os.path.join(a.salida, "metadatos.csv")
    nuevo = not os.path.exists(meta_path)
    meta_f = open(meta_path, "a", newline="", encoding="utf-8")
    meta = csv.writer(meta_f)
    if nuevo:
        meta.writerow(["archivo", "clase", "sesion", "diam_px", "circ", "ventana"])

    ruta_fondo = a.fondo or os.path.join(a.salida, "fondo.png")
    fondo = cv2.imread(ruta_fondo) if os.path.exists(ruta_fondo) else None
    if fondo is None:
        print(f"[aviso] no encontré el fondo '{os.path.abspath(ruta_fondo)}'.")
        print("        Quita las monedas y pulsa f en esta ventana para guardarlo.")
    cam = Camara(a.fuente, linterna=not a.sin_linterna)

    clase = CLASES[0]
    continuo = False
    t_ultimo = 0.0
    n_sesion = {c: 0 for c in CLASES}
    contador = 0
    n_frames = 0
    print(f"Sesión {sesion}. Clase actual: {clase}")

    while True:
        frame = cam.leer()
        if frame is None:
            time.sleep(0.01)
            continue
        n_frames += 1
        vis = frame.copy()
        mon = detectar_monedas(frame, fondo, a.umbral_dif, a.area_min)
        ok = [m for m in mon if m["ok"]]
        for m in mon:
            dibujar(vis, m, "" if m["ok"] else m["motivo"])

        k = cv2.waitKey(1) & 0xFF
        guardar = k == ord(" ")
        if continuo and time.time() - t_ultimo >= a.intervalo:
            guardar = True

        aviso = ""
        if guardar:
            if len(ok) == 1 and len(mon) == 1:
                m = ok[0]
                rec = recortar(frame, m, a.ventana)
                carpeta = os.path.join(a.salida, "crops", clase)
                os.makedirs(carpeta, exist_ok=True)
                contador += 1
                nombre = f"{sesion}_{contador:05d}.png"
                cv2.imwrite(os.path.join(carpeta, nombre), rec)
                meta.writerow([f"{clase}/{nombre}", clase, sesion, f"{m['diam_px']:.2f}", f"{m['circ']:.3f}", a.ventana])
                meta_f.flush()
                n_sesion[clase] += 1
                t_ultimo = time.time()
                cv2.circle(vis, (int(m["cx"]), int(m["cy"])), int(m["diam_px"] / 2) + 6, (255, 255, 255), 3)
            else:
                aviso = "NO GUARDADO: debe haber 1 sola moneda (y sin mano)"
                t_ultimo = time.time()

        if ord("1") <= k <= ord("9"):
            clase = CLASES[k - ord("1")]
            print(f"Clase actual: {clase}")
        elif k == ord("f"):
            os.makedirs(os.path.dirname(os.path.abspath(ruta_fondo)), exist_ok=True)
            cv2.imwrite(ruta_fondo, frame)
            fondo = frame.copy()
            print(f"Fondo guardado en {ruta_fondo}")
        elif k == ord("c"):
            continuo = not continuo
            print("Captura continua", "ON" if continuo else "OFF")
        elif k == ord("q"):
            break

        txt = [f"CLASE: {clase}   ({n_sesion[clase]} en esta sesion)",
               f"continuo: {'ON' if continuo else 'OFF'}   sesion {sesion}"]
        if fondo is None:
            txt.append("SIN FONDO: quita las monedas y pulsa f")
        elif fondo.shape[:2] != frame.shape[:2]:
            txt.append("FONDO DE OTRO TAMANO: quita las monedas y pulsa f")
        if aviso:
            txt.append(aviso)
        for i, t in enumerate(txt):
            col = (0, 0, 255) if (t == aviso or t.startswith(("SIN FONDO", "FONDO DE"))) else (0, 255, 255)
            cv2.putText(vis, t, (10, 30 + 28 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 0), 4)
            cv2.putText(vis, t, (10, 30 + 28 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.75, col, 2)
        cv2.imshow("02 capturar dataset", vis)
        if a.max_frames and n_frames >= a.max_frames:
            break

    meta_f.close()
    cam.cerrar()
    cv2.destroyAllWindows()
    print("\nResumen de la sesión:")
    for c in CLASES:
        print(f"  {c:10s} {n_sesion[c]}")


if __name__ == "__main__":
    main()
