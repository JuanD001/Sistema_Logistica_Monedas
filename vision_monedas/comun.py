# -*- coding: utf-8 -*-
"""
comun.py - piezas compartidas por todos los scripts.

  - CLASES y DIAMETRO_MM: las 9 monedas y su diámetro.
  - Camara: lee el video (webcam o celular) sin acumular retraso.
  - detectar_monedas: encuentra monedas sobre el fondo negro.
  - recortar: cuadrado fijo alrededor de la moneda (224 px).
  - Clasificador: carga el modelo .onnx (o .h5 de Teachable Machine).
  - aplicar_diametro / decidir: lógica de decisión vieja/nueva y recipiente.

Todos los scripts usan ESTAS MISMAS funciones, así la captura, el
entrenamiento y el reconocimiento ven la moneda exactamente igual.
"""

import json
import os
import re
import threading
import time

import cv2
import numpy as np

# ------------------------------------------------------------------
# Monedas
# ------------------------------------------------------------------
# Orden de las teclas 1-9 en 02_capturar_dataset.py
CLASES = [
    "50_vieja", "50_nueva",
    "100_vieja", "100_nueva",
    "200_vieja", "200_nueva",
    "500_vieja", "500_nueva",
    "1000",
]

# Diámetros de catálogo en mm. CÁMBIALOS por tus medidas con calibrador.
DIAMETRO_MM = {
    "50_vieja": 21.8, "50_nueva": 17.0,
    "100_vieja": 23.0, "100_nueva": 20.3,
    "200_vieja": 24.4, "200_nueva": 22.4,
    "500_vieja": 23.5, "500_nueva": 23.7,
    "1000": 26.7,
}

# Recipiente de cada denominación (4 recipientes; las de 1000 van con las de 50).
# La posición real de cada recipiente se calibra en el ESP32 (comandos S0..S3).
RECIPIENTE = {50: 0, 1000: 0, 100: 1, 200: 2, 500: 3}
NUM_RECIPIENTES = 4
NOMBRE_RECIPIENTE = {0: "50 y 1000", 1: "100", 2: "200", 3: "500"}

# Tamaño con que se guardan los recortes (la red luego usa --tam)
TAM_GUARDADO = 224


def denominacion(nombre):
    """'500_vieja' -> 500 ; 'fondo' -> None"""
    m = re.match(r"\s*(\d+)", nombre)
    return int(m.group(1)) if m else None


def version(nombre):
    n = nombre.lower()
    if "viej" in n:
        return "vieja"
    if "nuev" in n:
        return "nueva"
    return ""


def clave_diametro(nombre):
    d, v = denominacion(nombre), version(nombre)
    if d is None:
        return None
    if d == 1000:
        return "1000"
    return f"{d}_{v}" if v else None


# ------------------------------------------------------------------
# Cámara
# ------------------------------------------------------------------
def encender_linterna(fuente, encender=True):
    """Prende (o apaga) la linterna del celular con IP Webcam:
    http://IP:8080/enabletorch  o  /disabletorch."""
    from urllib.parse import urlparse
    from urllib.request import urlopen
    u = urlparse(str(fuente))
    if not u.scheme.startswith("http"):
        return False
    url = f"{u.scheme}://{u.netloc}/{'enabletorch' if encender else 'disabletorch'}"
    try:
        urlopen(url, timeout=3).read()
        print(f"[linterna] {'encendida' if encender else 'apagada'} ({url})")
        return True
    except Exception as e:
        print(f"[linterna] no se pudo controlar ({e}). Enciéndela desde la página de IP Webcam.")
        return False


class Camara:
    """Un hilo lee sin parar y guarda solo el último fotograma.
    fuente: 0 (webcam) o 'http://IP:8080/video' (IP Webcam en el celular)."""

    def __init__(self, fuente, linterna=False):
        src = int(fuente) if str(fuente).isdigit() else fuente
        if linterna:
            encender_linterna(fuente)
        self.cap = cv2.VideoCapture(src)
        if not self.cap.isOpened():
            raise RuntimeError(f"No se pudo abrir la cámara: {fuente}\n"
                               "Revisa la IP en la app y que PC y celular estén en el mismo Wi-Fi.")
        self.frame = None
        self.lock = threading.Lock()
        self.vivo = True
        threading.Thread(target=self._leer, daemon=True).start()
        t0 = time.time()
        while self.frame is None and time.time() - t0 < 5:
            time.sleep(0.05)

    def _leer(self):
        while self.vivo:
            ok, f = self.cap.read()
            if ok:
                with self.lock:
                    self.frame = f
            else:
                time.sleep(0.01)

    def leer(self):
        with self.lock:
            return None if self.frame is None else self.frame.copy()

    def cerrar(self):
        self.vivo = False
        self.cap.release()


# ------------------------------------------------------------------
# Detección
# ------------------------------------------------------------------
def detectar_monedas(frame, fondo=None, umbral_dif=30, area_min=300, circ_min=0.80):
    """Devuelve una lista de dicts: cx, cy, diam_px, circ, ok, motivo.
    ok=False si toca el borde ('borde') o no es redonda ('forma', p. ej. dos pegadas)."""
    gris = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    if fondo is not None and fondo.shape[:2] == frame.shape[:2]:
        g0 = cv2.GaussianBlur(cv2.cvtColor(fondo, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        _, mask = cv2.threshold(cv2.absdiff(gris, g0), umbral_dif, 255, cv2.THRESH_BINARY)
    else:
        _, mask = cv2.threshold(gris, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k, iterations=1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=2)

    h, w = mask.shape
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    monedas = []
    for c in cnts:
        area = cv2.contourArea(c)
        if area < area_min:
            continue
        per = cv2.arcLength(c, True)
        circ = 4 * np.pi * area / (per * per) if per > 0 else 0
        diam = 2 * np.sqrt(area / np.pi)
        M = cv2.moments(c)
        cx, cy = M["m10"] / M["m00"], M["m01"] / M["m00"]
        x, y, bw, bh = cv2.boundingRect(c)
        toca_borde = x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2
        motivo = "borde" if toca_borde else ("forma" if circ < circ_min else "")
        monedas.append(dict(cx=cx, cy=cy, diam_px=diam, circ=circ, ok=motivo == "", motivo=motivo))
    return monedas


def recortar(frame, m, ventana, mascara=True):
    """Cuadrado fijo de 'ventana' px centrado en la moneda, fuera de la moneda en
    negro, escalado a TAM_GUARDADO. Al ser fijo, una moneda chica se ve chica."""
    half = ventana // 2
    pad = cv2.copyMakeBorder(frame, half, half, half, half, cv2.BORDER_CONSTANT, value=0)
    cx, cy = int(round(m["cx"])) + half, int(round(m["cy"])) + half
    rec = pad[cy - half: cy - half + ventana, cx - half: cx - half + ventana].copy()
    if mascara:
        mk = np.zeros(rec.shape[:2], np.uint8)
        cv2.circle(mk, (ventana // 2, ventana // 2), int(m["diam_px"] / 2 * 1.06), 255, -1)
        rec[mk == 0] = 0
    return cv2.resize(rec, (TAM_GUARDADO, TAM_GUARDADO), interpolation=cv2.INTER_AREA)


def dibujar(vis, m, texto="", color=None):
    x, y, r = int(m["cx"]), int(m["cy"]), int(m["diam_px"] / 2)
    if color is None:
        color = (0, 255, 0) if m["ok"] else (0, 0, 255)
    cv2.circle(vis, (x, y), r, color, 2)
    if texto:
        cv2.putText(vis, texto, (x - r, y - r - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)


# ------------------------------------------------------------------
# Clasificador
# ------------------------------------------------------------------
MEDIA_IMAGENET = np.array([0.485, 0.456, 0.406], np.float32)
STD_IMAGENET = np.array([0.229, 0.224, 0.225], np.float32)


def softmax(x):
    x = x - x.max(axis=-1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis=-1, keepdims=True)


class Clasificador:
    """Carga modelo.onnx (03_entrenar.py) o keras_model.h5 (Teachable Machine)."""

    def __init__(self, ruta, norm="auto", tam=None):
        carpeta = os.path.dirname(os.path.abspath(ruta))
        ext = os.path.splitext(ruta)[1].lower()

        if ext == ".onnx":
            import onnxruntime as ort
            self.tipo = "onnx"
            self.sess = ort.InferenceSession(ruta, providers=["CPUExecutionProvider"])
            inp = self.sess.get_inputs()[0]
            self.nombre_in = inp.name
            shp = inp.shape
            self.nchw = len(shp) == 4 and shp[1] == 3
            lado = shp[2] if self.nchw else shp[1]
            self.tam = tam or (lado if isinstance(lado, int) else 128)
            self.lote_fijo = isinstance(shp[0], int)
            self.norm = "imagenet" if norm == "auto" else norm
            self.clases = self._leer_clases_json(os.path.join(carpeta, "clases.json"))
        elif ext in (".h5", ".keras"):
            self.tipo = "keras"
            self.modelo = self._cargar_keras(ruta)
            self.tam = tam or int(self.modelo.input_shape[1])
            self.nchw = False
            self.lote_fijo = False
            self.norm = "tm" if norm == "auto" else norm
            self.clases = self._leer_labels_txt(os.path.join(carpeta, "labels.txt"))
        else:
            raise ValueError("El modelo debe ser .onnx, .h5 o .keras")
        print(f"[modelo] {self.tipo}  entrada {self.tam}px  clases: {self.clases}")

    @staticmethod
    def _leer_clases_json(p):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            if "clases" in d:
                return list(d["clases"])
            if all(str(k).isdigit() for k in d):
                return [d[k] for k in sorted(d, key=lambda k: int(k))]
            return [k for k, _ in sorted(d.items(), key=lambda kv: kv[1])]
        return list(d)

    @staticmethod
    def _leer_labels_txt(p):
        clases = []
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    partes = ln.split(maxsplit=1)
                    clases.append(partes[1] if len(partes) == 2 and partes[0].isdigit() else ln)
        return clases

    @staticmethod
    def _cargar_keras(ruta):
        from tensorflow import keras

        class DWConv(keras.layers.DepthwiseConv2D):
            def __init__(self, *a, **kw):
                kw.pop("groups", None)
                super().__init__(*a, **kw)

        return keras.models.load_model(ruta, compile=False, custom_objects={"DepthwiseConv2D": DWConv})

    def _preparar(self, recortes_bgr):
        x = np.stack([cv2.resize(r, (self.tam, self.tam), interpolation=cv2.INTER_AREA)
                      for r in recortes_bgr])
        x = x[..., ::-1].astype(np.float32)               # BGR -> RGB
        if self.norm == "imagenet":
            x = (x / 255.0 - MEDIA_IMAGENET) / STD_IMAGENET
        elif self.norm == "tm":
            x = x / 127.5 - 1.0
        else:
            x = x / 255.0
        if self.nchw:
            x = x.transpose(0, 3, 1, 2)
        return np.ascontiguousarray(x, dtype=np.float32)

    def _inferir(self, x):
        if self.tipo == "keras":
            y = self.modelo.predict(x, verbose=0)
        elif self.lote_fijo:
            y = np.concatenate([self.sess.run(None, {self.nombre_in: x[i:i + 1]})[0]
                                for i in range(len(x))])
        else:
            y = self.sess.run(None, {self.nombre_in: x})[0]
        y = np.asarray(y, np.float32)
        if y.min() < 0 or not np.allclose(y.sum(axis=1), 1, atol=1e-2):
            y = softmax(y)
        return y

    def probabilidades(self, recortes, tta=True):
        """(n_recortes, n_clases). Con TTA promedia la moneda girada 0/90/180/270°."""
        if len(recortes) == 0:
            return np.zeros((0, len(self.clases)), np.float32)
        giros = [None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE] \
            if tta else [None]
        lote = [r if g is None else cv2.rotate(r, g) for r in recortes for g in giros]
        salida = []
        for i in range(0, len(lote), 64):                # en bloques para no llenar la RAM
            salida.append(self._inferir(self._preparar(lote[i:i + 64])))
        p = np.concatenate(salida)
        return p.reshape(len(recortes), len(giros), -1).mean(axis=1)


# ------------------------------------------------------------------
# Decisión
# ------------------------------------------------------------------
def aplicar_diametro(p, clases, diam_mm, sigma_mm=0.8, peso=1.0):
    """Multiplica cada probabilidad por la verosimilitud del diámetro medido."""
    if diam_mm is None or peso <= 0:
        return p
    lik = np.ones(len(clases), np.float32)
    for i, c in enumerate(clases):
        k = clave_diametro(c)
        if k in DIAMETRO_MM:
            lik[i] = np.exp(-0.5 * ((diam_mm - DIAMETRO_MM[k]) / sigma_mm) ** 2) ** peso + 1e-6
    q = p * lik
    return q / q.sum() if q.sum() > 0 else p


def decidir(p, clases):
    """1) Recipiente: el de mayor suma de probabilidad de todas sus clases
          (p. ej. recipiente 0 = 50 vieja + 50 nueva + 1000). Esto mueve el servo.
       2) Denominación: la de mayor suma dentro de ese recipiente.
       3) Versión (vieja/nueva): la clase más probable dentro de la denominación."""
    por_rec, por_denom = {}, {}
    for i, c in enumerate(clases):
        d = denominacion(c)
        if d in RECIPIENTE:
            por_rec.setdefault(RECIPIENTE[d], []).append(i)
            por_denom.setdefault(d, []).append(i)
    if not por_rec:
        return None
    s_rec = {r: float(p[idx].sum()) for r, idx in por_rec.items()}
    r_best = max(s_rec, key=s_rec.get)
    s_den = {d: float(p[idx].sum()) for d, idx in por_denom.items() if RECIPIENTE[d] == r_best}
    d_best = max(s_den, key=s_den.get)
    idx = por_denom[d_best]
    i_best = idx[int(np.argmax(p[idx]))]
    return dict(recipiente=r_best, conf_recipiente=s_rec[r_best],
                denom=d_best, conf_denom=s_den[d_best], clase=clases[i_best],
                conf_clase=float(p[i_best]),
                conf_version=float(p[i_best] / max(s_den[d_best], 1e-9)))
