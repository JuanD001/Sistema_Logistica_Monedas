# -*- coding: utf-8 -*-
"""
03_entrenar.py - entrena MobileNetV2 con tus recortes y exporta modelo.onnx.

    python 03_entrenar.py --datos datos --salida modelo --epocas 15 --tam 128

Reentreno rápido (parte del modelo ya entrenado, unos 5 min):
    python 03_entrenar.py --datos datos --salida modelo --continuar modelo/modelo.pt --epocas 6

Qué hace:
  1. Separa validación por SESIÓN (una sesión entera de cada clase queda fuera),
     así las fotos casi idénticas no quedan a la vez en entrenamiento y validación.
  2. Aumenta los datos: rotación 0-360° (la moneda cae en cualquier ángulo),
     pequeño desplazamiento, brillo/contraste y desenfoque. Sin espejo: una
     moneda espejada no existe.
  3. Transfer learning: MobileNetV2 preentrenada en ImageNet.
     Fase 1 (3 épocas): solo la capa final. Fase 2: toda la red, tasa menor.
  4. Guarda el mejor modelo según la validación e imprime:
       exactitud por clase, matriz de confusión, exactitud por RECIPIENTE
       y tabla umbral / cobertura.
  5. Exporta modelo/modelo.onnx, modelo/clases.json y modelo/modelo.pt
"""
import argparse
import glob
import inspect
import json
import os
import random
import time
from collections import Counter, defaultdict

import numpy as np
import torch
import torch.nn as nn
from PIL import Image, ImageFilter
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

from comun import CLASES, RECIPIENTE, denominacion

MEDIA = [0.485, 0.456, 0.406]
STD = [0.229, 0.224, 0.225]


# ------------------------------------------------------------------
def listar(datos):
    """Devuelve [(ruta, idx_clase, sesion)] y la lista de clases presentes."""
    raiz = os.path.join(datos, "crops")
    presentes = [c for c in CLASES if glob.glob(os.path.join(raiz, c, "*.png"))]
    otras = sorted(d for d in os.listdir(raiz)
                   if os.path.isdir(os.path.join(raiz, d)) and d not in CLASES
                   and glob.glob(os.path.join(raiz, d, "*.png")))
    clases = presentes + otras
    items = []
    for i, c in enumerate(clases):
        for p in sorted(glob.glob(os.path.join(raiz, c, "*.png"))):
            sesion = os.path.basename(p).rsplit("_", 1)[0]
            items.append((p, i, sesion))
    return items, clases


def dividir_por_sesion(items, clases, frac_val=0.2, semilla=0):
    rnd = random.Random(semilla)
    tr, va = [], []
    for i, c in enumerate(clases):
        de_clase = [it for it in items if it[1] == i]
        sesiones = sorted({it[2] for it in de_clase})
        if len(sesiones) >= 2:
            val_ses = sesiones[-1]                       # la última sesión a validación
            tr += [it for it in de_clase if it[2] != val_ses]
            va += [it for it in de_clase if it[2] == val_ses]
        else:
            print(f"[aviso] {c}: solo 1 sesión -> validación aleatoria (saldrá optimista)")
            de_clase = de_clase[:]
            rnd.shuffle(de_clase)
            n = max(1, int(len(de_clase) * frac_val))
            va += de_clase[:n]
            tr += de_clase[n:]
    return tr, va


class Desenfoque:
    def __init__(self, p=0.3):
        self.p = p

    def __call__(self, img):
        if random.random() < self.p:
            return img.filter(ImageFilter.GaussianBlur(radius=random.uniform(0.3, 1.2)))
        return img


class Monedas(Dataset):
    def __init__(self, items, tf):
        self.items, self.tf = items, tf

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        p, y, _ = self.items[i]
        img = Image.open(p).convert("RGB")
        return self.tf(img), y


def crear_modelo(n, preentrenado=True):
    pesos = None
    if preentrenado:
        try:
            pesos = models.MobileNet_V2_Weights.IMAGENET1K_V1
            m = models.mobilenet_v2(weights=pesos)
        except Exception as e:
            print(f"[aviso] no se pudieron descargar los pesos de ImageNet ({e}); entreno desde cero")
            m = models.mobilenet_v2(weights=None)
    else:
        m = models.mobilenet_v2(weights=None)
    m.classifier[1] = nn.Linear(m.last_channel, n)
    return m


def evaluar(modelo, loader, dev):
    modelo.eval()
    P, Y = [], []
    with torch.no_grad():
        for x, y in loader:
            P.append(torch.softmax(modelo(x.to(dev)), 1).cpu().numpy())
            Y.append(y.numpy())
    return np.concatenate(P), np.concatenate(Y)


def informe(P, Y, clases):
    pred = P.argmax(1)
    n = len(clases)
    print("\n=== Exactitud por clase (validación) ===")
    conf = np.zeros((n, n), int)
    for y, p in zip(Y, pred):
        conf[y, p] += 1
    for i, c in enumerate(clases):
        tot = conf[i].sum()
        if tot == 0:
            continue
        acc = conf[i, i] / tot
        errores = [(clases[j], conf[i, j]) for j in range(n) if j != i and conf[i, j] > 0]
        txt = ", ".join(f"{cj}: {k}" for cj, k in sorted(errores, key=lambda t: -t[1]))
        print(f"  {c:10s} {acc*100:6.1f}%  ({tot} fotos)" + (f"   se confunde con -> {txt}" if txt else ""))

    print("\n=== Matriz de confusión (fila = real, columna = predicha) ===")
    ancho = max(len(c) for c in clases)
    print(" " * (ancho + 2) + " ".join(f"{i:>4d}" for i in range(n)))
    for i, c in enumerate(clases):
        print(f"{i} {c:{ancho}s} " + " ".join(f"{v:>4d}" for v in conf[i]))

    # Exactitud por recipiente (lo que importa para el servo)
    rec = [RECIPIENTE.get(denominacion(c)) for c in clases]
    ok_rec = [rec[y] == rec[p] for y, p in zip(Y, pred) if rec[y] is not None]
    if ok_rec:
        print(f"\nExactitud por RECIPIENTE (lo que importa al servo): {np.mean(ok_rec)*100:.1f}%")
    print(f"Exactitud por CLASE exacta (vieja/nueva):         {np.mean(pred == Y)*100:.1f}%")

    print("\n=== Umbral de confianza -> cobertura / exactitud ===")
    conf_max = P.max(1)
    for u in [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95]:
        sel = conf_max >= u
        if sel.sum() == 0:
            continue
        print(f"  umbral {u:.2f}: acepta {sel.mean()*100:5.1f}%  exactitud {np.mean(pred[sel] == Y[sel])*100:5.1f}%")


def exportar_onnx(modelo, tam, ruta):
    modelo.eval().cpu()
    x = torch.randn(1, 3, tam, tam)
    kw = dict(input_names=["entrada"], output_names=["salida"],
              dynamic_axes={"entrada": {0: "lote"}, "salida": {0: "lote"}}, opset_version=13)
    if "dynamo" in inspect.signature(torch.onnx.export).parameters:
        kw["dynamo"] = False
    torch.onnx.export(modelo, x, ruta, **kw)


# ------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", default="datos")
    ap.add_argument("--salida", default="modelo")
    ap.add_argument("--epocas", type=int, default=15)
    ap.add_argument("--tam", type=int, default=128, help="128 rápido, 192 más detalle")
    ap.add_argument("--lote", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--hilos", type=int, default=0, help="hilos de CPU (0 = automático)")
    ap.add_argument("--sin_preentrenado", action="store_true")
    ap.add_argument("--semilla", type=int, default=0)
    ap.add_argument("--continuar", default=None, help="modelo.pt previo para reentreno rápido")
    a = ap.parse_args()
    if a.continuar:
        a.tam = torch.load(a.continuar, map_location="cpu")["tam"]   # mismo tamaño que el modelo previo

    random.seed(a.semilla)
    np.random.seed(a.semilla)
    torch.manual_seed(a.semilla)
    if a.hilos:
        torch.set_num_threads(a.hilos)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    items, clases = listar(a.datos)
    if not items:
        raise SystemExit(f"No hay fotos en {a.datos}/crops/. Primero corre 02_capturar_dataset.py")
    tr, va = dividir_por_sesion(items, clases)
    print(f"Clases ({len(clases)}): {clases}")
    print(f"Entrenamiento: {len(tr)} fotos   Validación: {len(va)} fotos   Dispositivo: {dev}")
    cuenta = Counter(it[1] for it in tr)
    for i, c in enumerate(clases):
        print(f"  {c:10s} entrenamiento {cuenta.get(i, 0):4d}   sesiones {len({it[2] for it in items if it[1]==i})}")

    tf_tr = transforms.Compose([
        transforms.RandomRotation(180, fill=0),
        transforms.RandomAffine(0, translate=(0.04, 0.04), scale=(0.97, 1.03), fill=0),
        transforms.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.15, hue=0.02),
        Desenfoque(0.3),
        transforms.Resize((a.tam, a.tam)),
        transforms.ToTensor(),
        transforms.Normalize(MEDIA, STD),
    ])
    tf_va = transforms.Compose([
        transforms.Resize((a.tam, a.tam)),
        transforms.ToTensor(),
        transforms.Normalize(MEDIA, STD),
    ])
    dl_tr = DataLoader(Monedas(tr, tf_tr), batch_size=a.lote, shuffle=True, num_workers=0)
    dl_va = DataLoader(Monedas(va, tf_va), batch_size=64, shuffle=False, num_workers=0)

    fase1 = min(3, a.epocas)
    if a.continuar:
        ck0 = torch.load(a.continuar, map_location="cpu")
        if list(ck0["clases"]) != list(clases):
            raise SystemExit(f"Las clases no coinciden con {a.continuar}: {ck0['clases']} vs {clases}")
        a.tam = ck0["tam"]
        modelo = crear_modelo(len(clases), False)
        modelo.load_state_dict(ck0["estado"])
        modelo.to(dev)
        fase1 = 0                       # ya sabe: se ajusta toda la red desde el inicio
        a.lr *= 0.3                     # tasa menor para no olvidar lo aprendido
        print(f"Continuando desde {a.continuar} (entrada {a.tam}px)")
    else:
        modelo = crear_modelo(len(clases), not a.sin_preentrenado).to(dev)
    pesos_clase = torch.tensor([len(tr) / (len(clases) * max(cuenta.get(i, 1), 1))
                                for i in range(len(clases))], dtype=torch.float32, device=dev)
    crit = nn.CrossEntropyLoss(weight=pesos_clase, label_smoothing=0.1)

    os.makedirs(a.salida, exist_ok=True)
    ruta_pt = os.path.join(a.salida, "modelo.pt")
    mejor, mejor_ep = -1.0, 0

    for ep in range(1, a.epocas + 1):
        if ep == 1 and fase1 > 0:
            for p in modelo.features.parameters():
                p.requires_grad = False
            opt = torch.optim.AdamW(modelo.classifier.parameters(), lr=a.lr)
            sched = None
        if ep == fase1 + 1:
            for p in modelo.features.parameters():
                p.requires_grad = True
            opt = torch.optim.AdamW(modelo.parameters(), lr=a.lr * 0.3, weight_decay=1e-4)
            sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, a.epocas - fase1))

        modelo.train()
        t0, perd, aciertos, total = time.time(), 0.0, 0, 0
        for x, y in dl_tr:
            x, y = x.to(dev), y.to(dev)
            opt.zero_grad()
            out = modelo(x)
            loss = crit(out, y)
            loss.backward()
            opt.step()
            perd += loss.item() * len(y)
            aciertos += (out.argmax(1) == y).sum().item()
            total += len(y)
        if sched:
            sched.step()

        P, Y = evaluar(modelo, dl_va, dev)
        val_acc = float(np.mean(P.argmax(1) == Y))
        marca = ""
        if val_acc >= mejor:
            mejor, mejor_ep = val_acc, ep
            torch.save({"estado": modelo.state_dict(), "clases": clases, "tam": a.tam}, ruta_pt)
            marca = "  <- mejor"
        fase = "1 (capa final)" if ep <= fase1 else "2 (toda la red)"
        print(f"época {ep:2d}/{a.epocas}  fase {fase}  perdida {perd/total:.3f}  "
              f"acc_entr {aciertos/total*100:5.1f}%  val_acc {val_acc*100:5.1f}%  "
              f"({time.time()-t0:.0f}s){marca}")

    ck = torch.load(ruta_pt, map_location="cpu")
    modelo.load_state_dict(ck["estado"])
    modelo.to(dev)
    print(f"\nMejor época: {mejor_ep} (val_acc {mejor*100:.1f}%)")
    P, Y = evaluar(modelo, dl_va, dev)
    informe(P, Y, clases)

    with open(os.path.join(a.salida, "clases.json"), "w", encoding="utf-8") as f:
        json.dump(clases, f, ensure_ascii=False, indent=1)
    ruta_onnx = os.path.join(a.salida, "modelo.onnx")
    exportar_onnx(modelo, a.tam, ruta_onnx)
    print(f"\nGuardado: {ruta_onnx}, {ruta_pt}, clases.json  (entrada {a.tam}px)")


if __name__ == "__main__":
    main()
