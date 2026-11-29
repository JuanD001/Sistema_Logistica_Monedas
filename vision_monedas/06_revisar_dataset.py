# -*- coding: utf-8 -*-
"""
06_revisar_dataset.py - mosaicos para revisar las fotos ANTES de entrenar.

    python 06_revisar_dataset.py --datos datos

Genera datos/revision/<clase>.jpg con todas las fotos de cada clase, con el
nombre de archivo debajo. Borra de datos/crops/<clase>/ las que tengan manos,
monedas cortadas, sombras raras o la clase equivocada.
"""
import argparse
import glob
import os

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", default="datos")
    ap.add_argument("--lado", type=int, default=96)
    ap.add_argument("--columnas", type=int, default=12)
    a = ap.parse_args()

    raiz = os.path.join(a.datos, "crops")
    salida = os.path.join(a.datos, "revision")
    os.makedirs(salida, exist_ok=True)
    clases = sorted(d for d in os.listdir(raiz) if os.path.isdir(os.path.join(raiz, d)))
    for c in clases:
        rutas = sorted(glob.glob(os.path.join(raiz, c, "*.png")))
        if not rutas:
            continue
        L, C = a.lado, a.columnas
        filas = (len(rutas) + C - 1) // C
        lienzo = np.full((filas * (L + 14), C * L, 3), 40, np.uint8)
        for i, p in enumerate(rutas):
            img = cv2.imread(p)
            if img is None:
                continue
            r, k = divmod(i, C)
            y, x = r * (L + 14), k * L
            lienzo[y:y + L, x:x + L] = cv2.resize(img, (L, L))
            num = os.path.splitext(os.path.basename(p))[0].rsplit("_", 1)[-1]
            cv2.putText(lienzo, num, (x + 2, y + L + 11), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (220, 220, 220), 1)
        destino = os.path.join(salida, f"{c}.jpg")
        cv2.imwrite(destino, lienzo)
        sesiones = sorted({os.path.basename(p).rsplit("_", 1)[0] for p in rutas})
        print(f"{c:10s} {len(rutas):4d} fotos  {len(sesiones)} sesiones  -> {destino}")
    print("\nRevisa los mosaicos y borra las fotos malas (el número es el final del nombre de archivo).")


if __name__ == "__main__":
    main()
