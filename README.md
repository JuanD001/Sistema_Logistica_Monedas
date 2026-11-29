# Sistema de Logística de Monedas Inteligentes

Proyecto de Microcontroladores que identifica y clasifica monedas colombianas con visión por computador y las transporta con un carro autónomo controlado por voz.

El sistema tiene dos subsistemas independientes:

1. **Visión y clasificación de monedas.** Un celular transmite video al PC. Una red neuronal (MobileNetV2) identifica la moneda, distinguiendo la versión antigua de la nueva de cada denominación. Un ESP32 gira una rampa con un servomotor para dejarla caer en su recipiente.
2. **Carro de logística.** Un carro con ESP32-S3 lleva el vaso de monedas por una pista negra, detecta y rodea tres obstáculos y se detiene en la meta. Se controla de forma inalámbrica (ESP-NOW) desde un dashboard en Streamlit que incluye un asistente de voz en español llamado LIRA.

---

## Demostración

### Clasificación de monedas

https://youtube.com/shorts/8WWpCd2Wpm8

### Carro de logística

https://youtu.be/ioNbR_mr5S4

### Detección en tiempo real

<p align="center">
  <img src="docs/img/deteccion_moneda.png" alt="Detección de una moneda de 1000 pesos sobre la bandeja" width="720">
</p>

---

## Arquitectura

```mermaid
flowchart LR
    subgraph V["Subsistema 1: Visión y clasificación"]
        CEL["Celular<br/>IP Webcam + linterna"] -- "video MJPEG<br/>Wi-Fi" --> PC1["PC<br/>OpenCV + MobileNetV2 (ONNX)"]
        PC1 -- "USB serie<br/>B&lt;recipiente&gt;" --> ESP["ESP32<br/>servo de la rampa"]
        ESP --> REC["4 recipientes"]
    end
    subgraph C["Subsistema 2: Carro de logística"]
        PC2["PC<br/>Dashboard Streamlit + LIRA"] -- "USB serie" --> MAE["ESP32 maestro"]
        MAE -- "ESP-NOW" --> CAR["ESP32-S3 carro<br/>motores y sensores"]
        CAR -- "telemetría" --> MAE
        MOV["Celular<br/>(voz por HTTPS)"] -. "Wi-Fi" .-> PC2
    end
```

---

## Subsistema 1: Visión y clasificación de monedas

### Funcionamiento

1. **Detección.** OpenCV resta la imagen de la bandeja vacía, segmenta los objetos y acepta solo contornos circulares que no tocan el borde de la imagen.
2. **Recorte.** Cada moneda se recorta en una ventana cuadrada de tamaño fijo. Así se conserva su tamaño relativo, que la red usa como pista adicional.
3. **Clasificación.** Una MobileNetV2 entrenada por transfer learning predice la clase. La predicción se promedia sobre cuatro rotaciones (0, 90, 180 y 270 grados) y sobre varios fotogramas consecutivos.
4. **Corrección por diámetro.** El diámetro medido en milímetros ajusta las probabilidades según el diámetro conocido de cada moneda.
5. **Decisión en dos niveles.**
   - El recipiente se decide con la suma de probabilidades de todas las clases que van a él, así que una duda entre la versión antigua y la nueva no retrasa el servo.
   - La versión (antigua o nueva) se informa por separado, con su propia confianza.
6. **Actuación.** El PC envía la orden al ESP32 por USB en el primer fotograma en que la moneda se confirma, una sola vez por moneda.

### Clases y recipientes

| Recipiente | Monedas |
|---|---|
| 0 | 50 y 1000 |
| 1 | 100 (antigua y nueva) |
| 2 | 200 (antigua y nueva) |
| 3 | 500 (antigua y nueva) |

<p align="center">
  <img src="docs/img/muestras_dataset.jpg" alt="Ejemplos del dataset: ambas caras de cada clase" width="900">
</p>

El modelo publicado reconoce 8 clases: 50 nueva, 100 antigua y nueva, 200 antigua y nueva, 500 antigua y nueva, y 1000. El código admite además la 50 antigua si se agregan fotos de esa moneda.

### Dataset y entrenamiento

| Parámetro | Valor |
|---|---|
| Imágenes de entrenamiento | 444 recortes |
| Imágenes de prueba (sesión independiente) | 164 recortes |
| Resolución guardada | 224 x 224 px |
| Modelo | MobileNetV2 preentrenada en ImageNet, exportada a ONNX |
| Validación | separada por sesión de captura, sin mezclar fotos casi idénticas |
| Aumento de datos | rotación 0-360 grados, desplazamiento, brillo y contraste, desenfoque |

El dataset completo está disponible en la sección **Releases** del repositorio.

### Resultados

Evaluación con `05_evaluar.py` sobre una sesión de captura independiente, que el modelo no vio durante el entrenamiento: 164 recortes, con corrección por diámetro y promedio de rotaciones.

| Métrica | Valor |
|---|---|
| Exactitud por clase exacta (antigua/nueva) | 100,0 % (164/164) |
| Exactitud por recipiente | 100,0 % (164/164) |
| Monedas aceptadas con umbral 0,85 | 93,9 % (154/164) |
| Recipientes equivocados con umbral 0,85 | 0 |

Las 10 monedas restantes (6,1 %) quedan como no confirmadas: el sistema no mueve el servo y espera más fotogramas en lugar de arriesgar un error.

| Clase | Muestras | Exactitud |
|---|---|---|
| 50 nueva | 18 | 100 % |
| 100 antigua | 19 | 100 % |
| 100 nueva | 20 | 100 % |
| 200 antigua | 20 | 100 % |
| 200 nueva | 21 | 100 % |
| 500 antigua | 20 | 100 % |
| 500 nueva | 25 | 100 % |
| 1000 | 21 | 100 % |

**Alcance de la evaluación.** El dataset se construyó con una moneda física por clase, con iluminación y cámara fijas. La prueba mide la estabilidad del sistema con esas monedas en ese montaje. Con monedas distintas del mismo tipo, más desgastadas o en otras condiciones de luz, la exactitud puede ser menor.

Instrucciones de instalación y uso: [`vision_monedas/README.md`](vision_monedas/README.md).

---

## Subsistema 2: Carro de logística

### Funcionamiento

- **Modo autónomo.** Seguidor de línea con un sensor de color TCS3200 orientado al piso. Ante un obstáculo detectado con el HC-SR04, el carro se detiene, lo rodea con una maniobra temporizada y vuelve a la pista. Si pierde la línea, retrocede y la busca con un barrido.
- **Meta.** Se marca desde el dashboard o por voz ("llegamos a la meta"); el carro se detiene y suma un vaso entregado.
- **Modo manual por pulsos.** Cada orden mueve el carro durante un tiempo corto y lo detiene. El carro no avanza si hay un objeto a menos de 12 cm.
- **Aparcamiento.** De frente, o en paralelo a la derecha o a la izquierda.
- **Seguridad.** Si se pierde el enlace inalámbrico durante 2 s, el carro se detiene.
- **Asistente LIRA.** Reconoce órdenes y preguntas en español, responde en voz alta con los datos en vivo del carro y rechaza temas ajenos al proyecto.
- **Dashboard.** Conexión, control, ruta estimada, rumbo en el tiempo, obstáculos esquivados y vasos entregados.

Instrucciones de instalación y uso: [`carro_logistica/README.md`](carro_logistica/README.md).

---

## Hardware

| Componente | Subsistema | Función |
|---|---|---|
| ESP32 DevKit | Visión | Control del servomotor de la rampa |
| Servomotor de posición | Visión | Gira la rampa hacia cada recipiente |
| Celular Android con IP Webcam | Visión | Cámara e iluminación (linterna con difusor) |
| ESP32-S3 | Carro | Control de motores y lectura de sensores |
| ESP32 DevKit | Carro | Puente ESP-NOW entre el carro y el PC |
| Driver L298N y motores DC | Carro | Tracción |
| HC-SR04 | Carro | Detección de obstáculos |
| GY-273 (magnetómetro) | Carro | Rumbo del carro (telemetría y corrección en manual) |
| TCS3200 | Carro | Detección de la pista negra |

---

## Estructura del repositorio

```
sistema-logistica-monedas/
├── vision_monedas/              Subsistema 1
│   ├── comun.py                 Funciones compartidas (cámara, detección, modelo, decisión)
│   ├── 01_probar_camara.py      Prueba de cámara, fondo y calibración de escala
│   ├── 02_capturar_dataset.py   Captura de imágenes etiquetadas
│   ├── 03_entrenar.py           Entrenamiento y exportación a ONNX
│   ├── 05_evaluar.py            Evaluación con una sesión independiente
│   ├── 06_revisar_dataset.py    Mosaicos para revisar el dataset
│   ├── 07_clasificar_y_enviar.py  Clasificación en vivo y envío al ESP32
│   ├── modelo/                  Modelo entrenado (modelo.onnx, clases.json)
│   └── esp32_clasificador/      Firmware del servo (PlatformIO, C++)
├── carro_logistica/             Subsistema 2
│   ├── 1_CARRO_ESP32-S3/        Firmware del carro (MicroPython)
│   ├── 2_MAESTRO_ESP32/         Firmware del puente ESP-NOW (MicroPython)
│   └── 3_DASHBOARD/             Dashboard Streamlit y asistente LIRA
└── docs/img/                    Imágenes del README
```

---

## Tecnologías

Python 3.12, OpenCV, PyTorch, torchvision, ONNX Runtime, pyserial, Streamlit, Plotly, MicroPython, C++ (Arduino y PlatformIO), ESP-NOW.

---

## Autores

- Juan David Artunduaga Díaz - Código: 7004605
- Alix Estefanía Maldonado Roa - Código: 7004640
- María Fernanda Peñuela - Código: 7004788

Microcontroladores, quinto semestre. Universidad Militar Nueva Granada, 2026.

## Licencia

Distribuido bajo la licencia MIT. Ver [`LICENSE`](LICENSE).
