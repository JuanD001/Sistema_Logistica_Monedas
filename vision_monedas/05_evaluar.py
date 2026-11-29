# -*- coding: utf-8 -*-
"""
05_evaluar.py - examen honesto con una sesión que el modelo NUNCA vio.

    python 05_evaluar.py --datos datos_prueba --modelo modelo/modelo.onnx
    python 05_evaluar.py --datos datos_prueba --modelo modelo/modelo.onnx --mm_por_px 0.085

Usa exactamente la misma decisión que 07_clasificar_y_enviar.py
(rotaciones + diámetro + recipiente), así que esta cifra es la que verás en vivo.
"""
import argparse
import csv
import glob
import os

import cv2
import numpy as np

from comun import RECIPIENTE, Clasificador, aplicar_diametro, decidir, denominacion


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", default="datos_prueba")
    ap.add_argument("--modelo", default="modelo/modelo.onnx")
    ap.add_argument("--mm_por_px", type=float, default=None)
    ap.add_argument("--sigma_mm", type=float, default=0.8)
    ap.add_argument("--umbral", type=float, default=0.85)
    ap.add_argument("--sin_tta", action="store_true")
    a = ap.parse_args()

    clf = Clasificador(a.modelo)
    clases = clf.clases

    diam = {}
    meta = os.path.join(a.datos, "metadatos.csv")
    if os.path.exists(meta):
        with open(meta, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                diam[r["archivo"].replace("\\", "/")] = float(r["diam_px"])

    rutas, reales = [], []
    for c in clases:
        for p in sorted(glob.glob(os.path.join(a.datos, "crops", c, "*.png"))):
            rutas.append(p)
            reales.append(c)
    if not rutas:
        raise SystemExit(f"No hay fotos en {a.datos}/crops/<clase>/")

    imgs = [cv2.imread(p) for p in rutas]
    P = clf.probabilidades(imgs, tta=not a.sin_tta)

    n = len(clases)
    conf = np.zeros((n, n), int)
    ok_rec, ok_clase, aceptadas, errores_rec = [], [], 0, 0
    for p, ruta, real in zip(P, rutas, reales):
        clave = f"{real}/{os.path.basename(ruta)}"
        dmm = diam[clave] * a.mm_por_px if (a.mm_por_px and clave in diam) else None
        q = aplicar_diametro(p, clases, dmm, a.sigma_mm)
        dec = decidir(q, clases)
        pred = dec["clase"] if dec else clases[int(np.argmax(q))]
        conf[clases.index(real), clases.index(pred)] += 1
        ok_clase.append(pred == real)
        if denominacion(real) in RECIPIENTE and dec:
            bien = dec["recipiente"] == RECIPIENTE[denominacion(real)]
            ok_rec.append(bien)
            if dec["conf_recipiente"] >= a.umbral:
                aceptadas += 1
                errores_rec += 0 if bien else 1

    print(f"\nFotos evaluadas: {len(rutas)}   diámetro: {'SÍ' if a.mm_por_px and diam else 'NO'}"
          f"   rotaciones: {'NO' if a.sin_tta else 'SÍ'}")
    print("\n=== Exactitud por clase ===")
    for i, c in enumerate(clases):
        tot = conf[i].sum()
        if tot == 0:
            continue
        err = ", ".join(f"{clases[j]}: {conf[i, j]}" for j in range(n) if j != i and conf[i, j])
        print(f"  {c:10s} {conf[i, i]/tot*100:6.1f}%  ({tot})" + (f"   confundida con -> {err}" if err else ""))

    print("\n=== Matriz de confusión (fila = real, columna = predicha) ===")
    ancho = max(len(c) for c in clases)
    print(" " * (ancho + 2) + " ".join(f"{i:>4d}" for i in range(n)))
    for i, c in enumerate(clases):
        print(f"{i} {c:{ancho}s} " + " ".join(f"{v:>4d}" for v in conf[i]))

    print(f"\nExactitud CLASE exacta (vieja/nueva): {np.mean(ok_clase)*100:.1f}%")
    if ok_rec:
        print(f"Exactitud RECIPIENTE (servo):         {np.mean(ok_rec)*100:.1f}%")
        print(f"Con umbral {a.umbral}: el servo se movería en {aceptadas}/{len(ok_rec)} monedas "
              f"({aceptadas/len(ok_rec)*100:.1f}%), con {errores_rec} recipiente(s) equivocado(s). "
              f"El resto queda como '?' (no adivina).")


if __name__ == "__main__":
    main()
