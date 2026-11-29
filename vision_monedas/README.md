# Visión y clasificación de monedas

Identifica monedas colombianas con la cámara de un celular y envía cada una a su recipiente mediante una rampa movida por un servomotor controlado por un ESP32.

```
Celular (IP Webcam) --Wi-Fi--> PC (OpenCV + MobileNetV2 ONNX) --USB serie--> ESP32 (servo de la rampa)
```

## Requisitos

- Python 3.12 (Python 3.13 y 3.14 pueden no tener todas las dependencias disponibles).
- Celular Android con la aplicación IP Webcam, en la misma red Wi-Fi que el PC.
- ESP32 DevKit y servomotor de posición, programados con PlatformIO.
- Fondo negro mate, cámara fija y la linterna del celular cubierta con papel traslúcido como difusor.

## Instalación

```
cd vision_monedas
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Uso con el modelo incluido

El repositorio incluye el modelo entrenado en `modelo/modelo.onnx`.

```
python 07_clasificar_y_enviar.py --fuente http://IP_CELULAR:8080/video --modelo modelo/modelo.onnx --fondo datos/fondo.png --ventana 204 --mm_por_px 0.1571 --puerto COM5
```

- `--ventana` y `--mm_por_px` dependen de la altura de la cámara. Los valores anteriores corresponden al montaje original. Si la cámara cambia, se recalculan con `01_probar_camara.py`.
- Sin `--puerto`, el programa funciona en modo de prueba y no envía órdenes.
- Si no existe `datos/fondo.png`, retire todas las monedas y pulse `f` para guardarlo.

Teclas: `q` salir, `f` guardar fondo, `0` a `3` mover el servo a un recipiente, `r` reiniciar el conteo.

## Entrenamiento desde cero

| Paso | Comando | Resultado |
|---|---|---|
| 1. Cámara y escala | `python 01_probar_camara.py --fuente http://IP:8080/video` | Fondo (`f`), ventana sugerida y `mm_por_px` con la moneda de 1000 |
| 2. Captura | `python 02_capturar_dataset.py --fuente http://IP:8080/video --fondo datos/fondo.png --ventana 204 --intervalo 0.5` | Recortes etiquetados en `datos/crops/<clase>/` |
| 3. Revisión | `python 06_revisar_dataset.py --datos datos` | Mosaicos en `datos/revision/` para eliminar fotos erróneas |
| 4. Entrenamiento | `python 03_entrenar.py --datos datos --salida modelo --epocas 15 --tam 128` | `modelo.onnx`, `modelo.pt` y `clases.json` |
| 5. Evaluación | `python 05_evaluar.py --datos datos_prueba --modelo modelo/modelo.onnx --mm_por_px 0.1571` | Exactitud por clase, matriz de confusión y exactitud por recipiente |

Teclas de clase en la captura:

| 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|
| 50 antigua | 50 nueva | 100 antigua | 100 nueva | 200 antigua | 200 nueva | 500 antigua | 500 nueva | 1000 |

Cada ejecución de `02_capturar_dataset.py` es una sesión. La validación reserva una sesión completa por clase, por lo que conviene capturar al menos cuatro sesiones. Para la evaluación se captura una sesión adicional con `--salida datos_prueba`.

Para reentrenar rápido después de agregar fotos, se parte del modelo existente:

```
python 03_entrenar.py --datos datos --salida modelo_v2 --continuar modelo/modelo.pt --epocas 6
```

El dataset usado está disponible en la sección Releases del repositorio. Se descomprime dentro de `vision_monedas/`.

## Decisión de clasificación

1. Cada recorte se clasifica rotado 0, 90, 180 y 270 grados y se promedian las probabilidades.
2. Se promedian los últimos 7 fotogramas de la misma moneda.
3. Las probabilidades se multiplican por la verosimilitud del diámetro medido. Los diámetros de referencia están en `DIAMETRO_MM`, en `comun.py`.
4. Se elige el recipiente con mayor probabilidad acumulada. Si supera `--umbral` (0,85 por defecto), se envía la orden al ESP32.
5. La versión, antigua o nueva, se muestra aparte. Si su confianza es menor que `--umbral_version`, se indica como dudosa.

| Recipiente | Monedas |
|---|---|
| 0 | 50 y 1000 |
| 1 | 100 |
| 2 | 200 |
| 3 | 500 |

La asignación se define en `RECIPIENTE`, en `comun.py`.

## Firmware del ESP32 (`esp32_clasificador/`)

Proyecto de PlatformIO. La librería ESP32Servo se instala automáticamente desde `platformio.ini`. El pulso del servo se genera directamente con el PWM del ESP32, entre `PULSO_LIMITE_MIN` y `PULSO_LIMITE_MAX`, y la posición de cada recipiente se calibra desde el monitor serie y se guarda en la memoria no volátil.

Conexiones: señal del servo en GPIO 18; alimentación de 5 V desde una fuente externa, con tierra común con el ESP32.

| Comando serie | Función |
|---|---|
| `B<n> <clase> <conf>` | Orden enviada por Python: mover al recipiente `n` |
| `<n>` | Mover al recipiente `n` |
| `P<us>` | Mover a un pulso exacto en microsegundos |
| `+`, `-`, `++`, `--` | Ajustar el pulso en 10 o 50 µs |
| `S<n>` | Guardar el pulso actual como posición del recipiente `n` |
| `L` | Listar la calibración |
| `T` | Recorrer todos los recipientes |
| `Z` | Barrido de todo el rango del servo |
| `R` | Restablecer la calibración |

El monitor serie de PlatformIO debe estar cerrado mientras `07_clasificar_y_enviar.py` usa el puerto.

## Solución de problemas

| Síntoma | Causa probable y solución |
|---|---|
| Muchos círculos rojos en la imagen | El fondo no corresponde a la iluminación actual. Retire las monedas y pulse `f`. |
| Una moneda aparece con "?" y la clase correcta | Confianza por debajo del umbral. Ajuste su diámetro en `DIAMETRO_MM` o reduzca `--umbral`. |
| Se confunden 500 antigua y 500 nueva | Reentrene con `--tam 192`. |
| `PermissionError` al abrir el puerto COM | Otro programa, por ejemplo el monitor serie, está usando el puerto. |
