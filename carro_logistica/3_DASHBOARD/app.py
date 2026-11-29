"""Dashboard del CARRO · Sistema de Logística de Monedas Inteligentes.

Carro (ESP32-S3, con batería) ── ESP-NOW ──▶ Maestro (ESP32) ── USB ──▶ este dashboard
Incluye a LIRA, la asistente que responde y da órdenes por voz.

Ejecutar:  python -m streamlit run app.py
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from logistica import config
from logistica.asistente import punto_cardinal, responder
from logistica.conexion import CarroSerial, describir_puertos
from logistica.ruta import Recorrido

NOMBRE = config.NOMBRE
st.set_page_config(page_title=f"{NOMBRE} · Carro de logística", page_icon="🪙", layout="wide")

asistente_voz = components.declare_component(
    "asistente_voz", path=str(Path(__file__).resolve().parent / "componentes" / "asistente_voz"))

st.markdown("""
<style>
.block-container {padding-top: 3.2rem;}
.titulo {font-size: 2.1rem; font-weight: 800; letter-spacing: .04em; margin-bottom: 0;
  background: linear-gradient(90deg,#f5b041,#e67e22 45%,#c86bfa); -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;}
.chip {display:inline-block;padding:.25rem .7rem;border-radius:999px;font-weight:600;
  font-size:.85rem;margin:0 .3rem .3rem 0;border:1px solid rgba(128,128,128,.35);}
.chip.ok {border-color:#43a047;color:#66bb6a;}
.chip.alerta {border-color:#f5b041;color:#f5b041;}
.swatch {width:100%;height:48px;border-radius:10px;border:2px solid rgba(128,128,128,.5);
  display:flex;align-items:center;justify-content:center;font-weight:700;}
div[data-testid="stButton"] button {font-size: 1.15rem;}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Estado de la sesión
# ---------------------------------------------------------------------------
ss = st.session_state
ss.setdefault("recorrido", Recorrido(config.VEL_MAX_CM_S, config.OBSTACULOS_PISTA))
ss.setdefault("chat", [{"rol": "assistant",
                        "texto": f"Hola, soy {NOMBRE}. Llevo al carro con el vaso de monedas hasta la meta. "
                                 "Puedo moverlo, aparcarlo y contarle cómo va el recorrido. "
                                 "Solo hablo del carro del proyecto."}])
ss.setdefault("hablar", True)
ss.setdefault("ultima_respuesta", "")
ss.setdefault("id_respuesta", 0)
ss.setdefault("ultima_frase_voz", None)


@st.cache_resource(show_spinner=False)
def abrir_maestro(puerto: str) -> CarroSerial:
    """Un solo objeto por puerto, compartido por todas las pestañas (PC y celular)."""
    return CarroSerial(puerto, config.BAUDIOS)


def carro() -> CarroSerial | None:
    return ss.get("carro")


def ejecutar(accion: str, valor=None, valor2=None) -> None:
    c = carro()
    if c is None or not c.enviar_comando(accion, valor, valor2):
        st.toast("No se pudo enviar la orden al maestro.", icon="⚠️")


def agregar_chat(rol: str, texto: str) -> None:
    ss.chat.append({"rol": rol, "texto": texto})
    if rol == "assistant":
        ss.ultima_respuesta = texto
        ss.id_respuesta += 1


def nuevo_recorrido() -> None:
    entregados = ss.recorrido.vasos_entregados
    ss.recorrido.reiniciar()
    ss.recorrido.vasos_entregados = entregados
    ejecutar("reiniciar_ruta")


def procesar_mensaje(texto: str, origen: str = "texto") -> None:
    agregar_chat("user", ("🎙️ " if origen == "voz" else "") + texto)
    e = carro().leer_estado() if carro() else {"conectado": False}
    r = responder(texto, e, ss.recorrido)
    if r["local"] == "reiniciar_ruta":
        nuevo_recorrido()
    elif r["comando"]:
        c = r["comando"]
        ejecutar(c["accion"], c.get("valor"), c.get("valor2"))
    agregar_chat("assistant", r["texto"])


# ---------------------------------------------------------------------------
# Barra lateral: conexión maestro-esclavo y calibración sin cable
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ Conexión maestro-esclavo")
    st.caption("Carro (ESP32-S3, batería) ── ESP-NOW ──▶ Maestro (ESP32) ── USB ──▶ PC")
    puertos = describir_puertos()
    if not puertos:
        st.warning("No se ve ningún puerto USB. Conecte la ESP32 maestro y recargue la página (F5).")
    else:
        nombres = [p for p, _ in puertos]
        etiquetas = dict(puertos)
        preferido = ss.get("puerto") if ss.get("puerto") in nombres else (
            config.PUERTO_MAESTRO if config.PUERTO_MAESTRO in nombres else
            next((p for p, d in puertos if "maestro" in d), nombres[0]))
        puerto = st.selectbox("Puerto del maestro", nombres, index=nombres.index(preferido),
                              format_func=lambda p: etiquetas.get(p, p),
                              help="Elija la ESP32 maestro (CH340 · 1a86:7523). La S3 va en el carro, sin cable.")
        if puerto != ss.get("puerto") or carro() is None:
            ss.puerto = puerto
            ss.carro = abrir_maestro(puerto)
        e_m = carro().leer_estado()
        if e_m.get("conectado"):
            st.caption(f"🟢 Enlace ESP-NOW activo · señal {e_m.get('rssi', '?')} dBm")
        elif carro().ultimo_error:
            st.caption(f"⚠️ {carro().ultimo_error}")
        st.caption("Cierre Thonny o cualquier mpremote en este puerto: solo lo puede usar un programa.")

        with st.expander("🧭 Calibrar sin cable"):
            st.markdown("**Brújula**")
            if st.button("1 · Calibrar brújula (gira solo 2 vueltas)", use_container_width=True,
                         help="En el piso, lejos de metal. Tarda 15-25 s; ⏹️ lo cancela."):
                ejecutar("calibrar_brujula")
            real = st.number_input("2 · ¿Hacia dónde mira el carro? (celular, °)", 0, 359, 0, step=1)
            if st.button("Fijar rumbo", use_container_width=True):
                ejecutar("fijar_rumbo", int(real))
            st.markdown("**Sensor de color**")
            if st.button("⚪ Balance de blancos (sensor sobre blanco)", use_container_width=True):
                ejecutar("calibrar_blanco")
            st.caption(f"La meta es una cinta **{config.COLOR_META}** en el piso.")

    st.header(f"🔮 {NOMBRE}")
    st.caption("Logística Inteligente de Recorrido Autónomo · funciona sin internet y sin claves")
    ss.hablar = st.toggle(f"{NOMBRE} responde en voz alta", value=ss.hablar)
    if st.button("🧹 Borrar conversación", use_container_width=True):
        ss.chat = ss.chat[:1]

if carro() is None:
    st.error("Conecte la ESP32 maestro por USB y elija su puerto en la barra lateral.")
    st.stop()

# ---------------------------------------------------------------------------
# Encabezado
# ---------------------------------------------------------------------------
st.markdown(f'<p class="titulo">{".".join(NOMBRE)}. · CARRO DE LOGÍSTICA DE MONEDAS</p>',
            unsafe_allow_html=True)
st.caption("Transporte del vaso por la pista: control desde la app y por voz, aparcamiento, "
           "obstáculos, meta y recorrido en tiempo real.")

col_ctrl, col_vivo, col_voz = st.columns([1.05, 1.9, 1.25], gap="medium")

# ---------------------------------------------------------------------------
# Columna 1: control
# ---------------------------------------------------------------------------
with col_ctrl:
    st.subheader("🎮 Control")
    e0 = carro().leer_estado()
    modo_actual = e0.get("modo", "manual")
    modo = st.segmented_control("Modo", ["manual", "autonomo"], default=modo_actual,
                                format_func=lambda m: "🕹️ Manual" if m == "manual" else "🧭 Autónomo",
                                key=f"modo_{modo_actual}")
    if modo and modo != modo_actual:
        if modo == "autonomo":
            nuevo_recorrido()
        ejecutar("modo_autonomo" if modo == "autonomo" else "modo_manual")
        st.rerun()

    vel = st.slider("Velocidad (%)", 20, 100, int(e0.get("velocidad") or 60), step=5)
    if e0.get("conectado") and vel != e0.get("velocidad"):
        ejecutar("velocidad", vel)

    st.markdown("**Flechas** · cada toque mueve el carro un momento y se detiene solo; "
                "para avanzar más, oprima varias veces")
    _, c2, _ = st.columns(3)
    if c2.button("⬆️", use_container_width=True, help="Avanza medio segundo"):
        ejecutar("adelante")
    c1, c2, c3 = st.columns(3)
    if c1.button("⬅️", use_container_width=True, help="Gira a la izquierda un momento"):
        ejecutar("izquierda")
    if c2.button("⏹️", use_container_width=True, help="Detener"):
        ejecutar("detener")
    if c3.button("➡️", use_container_width=True, help="Gira a la derecha un momento"):
        ejecutar("derecha")
    _, c2, _ = st.columns(3)
    if c2.button("⬇️", use_container_width=True, help="Retrocede medio segundo"):
        ejecutar("atras")

    st.markdown("**🅿️ Aparcar** · también por voz: *\"aparca a la derecha\"*")
    a1, a2, a3 = st.columns(3)
    if a1.button("↙️ Izq.", use_container_width=True, help="Aparcar en paralelo a la izquierda"):
        ejecutar("aparcar", -1)
    if a2.button("🅿️ Frente", use_container_width=True, help="Avanza despacio hasta quedar cerca de la pared"):
        ejecutar("aparcar", 0)
    if a3.button("↘️ Der.", use_container_width=True, help="Aparcar en paralelo a la derecha"):
        ejecutar("aparcar", 1)

    with st.form("form_rumbo", border=False):
        r1, r2 = st.columns([1.4, 1])
        rumbo_obj = r1.number_input("Rumbo deseado (°)", 0, 359, step=15,
                                    value=int(e0.get("rumbo_deseado", 0)) % 360)
        r2.write("")
        if r2.form_submit_button("Fijar", use_container_width=True):
            ejecutar("rumbo", int(rumbo_obj))

    if st.button("🔄 Nuevo recorrido", use_container_width=True,
                 help="Obstáculos en cero, meta sin marcar y ruta borrada"):
        nuevo_recorrido()


# ---------------------------------------------------------------------------
# Gráficas
# ---------------------------------------------------------------------------
def figura_brujula(actual: float, deseado: float) -> go.Figure:
    fig = go.Figure()
    for ang, color, nombre, ancho in ((deseado, "#f5b041", "Deseado", 5), (actual, "#00b0ff", "Actual", 7)):
        fig.add_trace(go.Scatterpolar(r=[0, 0.92], theta=[ang, ang], mode="lines+markers",
                                      line=dict(color=color, width=ancho),
                                      marker=dict(size=[0, 14], symbol="triangle-up", color=color,
                                                  angleref="previous"),
                                      name=f"{nombre} {ang:.0f}°"))
    fig.update_layout(
        polar=dict(bgcolor="rgba(245,176,65,0.05)",
                   angularaxis=dict(rotation=90, direction="clockwise", gridcolor="rgba(128,128,128,.35)",
                                    tickvals=list(range(0, 360, 45)),
                                    ticktext=["N", "NE", "E", "SE", "S", "SO", "O", "NO"]),
                   radialaxis=dict(visible=False, range=[0, 1])),
        showlegend=True, legend=dict(orientation="h", y=-0.08, x=0.5, xanchor="center"),
        margin=dict(l=30, r=30, t=20, b=20), height=290, paper_bgcolor="rgba(0,0,0,0)")
    return fig


def figura_ruta(rec: Recorrido, rumbo: float) -> go.Figure:
    fig = go.Figure()
    xs = [p[0] for p in rec.rastro] + [rec.x]
    ys = [p[1] for p in rec.rastro] + [rec.y]
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#f5b041", width=3),
                             name="Ruta estimada", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[0], y=[0], mode="markers+text", text=["Salida"], textposition="bottom center",
                             marker=dict(size=12, color="#9e9e9e", symbol="circle"), name="Salida"))
    if rec.marcas_obstaculo:
        fig.add_trace(go.Scatter(x=[p[0] for p in rec.marcas_obstaculo], y=[p[1] for p in rec.marcas_obstaculo],
                                 mode="markers+text", text=[f"Obstáculo {i + 1}" for i in range(len(rec.marcas_obstaculo))],
                                 textposition="top center", name="Obstáculos",
                                 marker=dict(size=16, color="#e53935", symbol="square")))
    if rec.punto_meta:
        fig.add_trace(go.Scatter(x=[rec.punto_meta[0]], y=[rec.punto_meta[1]], mode="markers+text",
                                 text=["🏁 Meta"], textposition="top center", name="Meta",
                                 marker=dict(size=18, color="#43a047", symbol="star")))
    hx = rec.x + 12 * math.sin(math.radians(rumbo))
    hy = rec.y + 12 * math.cos(math.radians(rumbo))
    fig.add_trace(go.Scatter(x=[rec.x, hx], y=[rec.y, hy], mode="lines", line=dict(color="#00b0ff", width=4),
                             showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[rec.x], y=[rec.y], mode="markers", name="Carro",
                             marker=dict(size=15, color="#00b0ff", line=dict(color="white", width=2))))
    fig.update_layout(height=330, margin=dict(l=5, r=5, t=5, b=5), showlegend=False,
                      xaxis=dict(title="cm", zeroline=False, gridcolor="rgba(128,128,128,.15)"),
                      yaxis=dict(title="cm", scaleanchor="x", zeroline=False, gridcolor="rgba(128,128,128,.15)"),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def figura_historial(hist) -> go.Figure:
    t = [h[0] for h in hist]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=t, y=[h[1] for h in hist], name="Rumbo actual", line=dict(color="#00b0ff")))
    fig.add_trace(go.Scatter(x=t, y=[h[2] for h in hist], name="Rumbo deseado",
                             line=dict(color="#f5b041", dash="dash")))
    fig.update_layout(height=230, margin=dict(l=10, r=10, t=10, b=10), yaxis=dict(range=[0, 360], title="°"),
                      xaxis=dict(title="t (s)"), legend=dict(orientation="h", y=1.15),
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig


# ---------------------------------------------------------------------------
# Columna 2: datos en vivo (se refresca sola)
# ---------------------------------------------------------------------------
with col_vivo:
    @st.fragment(run_every=0.3)
    def panel_vivo():
        c = carro()
        e = c.leer_estado()
        rec: Recorrido = ss.recorrido
        rec.actualizar(e)

        if not e.get("conectado"):
            st.error("El maestro no recibe datos del carro. Revise que la ESP32-S3 esté encendida con la "
                     "batería, que ambas tengan el mismo GRUPO y CANAL, y el puerto elegido.")
            return

        modo_txt = "🧭 AUTÓNOMO" if e["modo"] == "autonomo" else "🕹️ MANUAL"
        chips = [f'<span class="chip">{modo_txt}</span>', f'<span class="chip">{e["estado"]}</span>',
                 '<span class="chip">🔗 maestro · ESP-NOW</span>']
        if e.get("obstaculo"):
            chips.append('<span class="chip alerta">⚠️ OBSTÁCULO</span>')
        if e.get("meta"):
            chips.append('<span class="chip ok">🏁 EN LA META</span>')
        st.markdown("".join(chips), unsafe_allow_html=True)

        total = e.get("obstaculos_pista", config.OBSTACULOS_PISTA)
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Obstáculos", f"{min(e.get('evasiones', 0), total)} / {total}")
        k2.metric("Meta", "✅ Sí" if e.get("meta") else "Aún no")
        k3.metric("Tiempo", f"{rec.tiempo_s():.0f} s")
        k4.metric("Vasos entregados", rec.vasos_entregados)
        st.progress(rec.progreso(), text="Avance del recorrido (cada obstáculo y la meta)")

        g1, g2 = st.columns([1.15, 1])
        with g1:
            st.plotly_chart(figura_brujula(e["rumbo_actual"], e["rumbo_deseado"]),
                            use_container_width=True, config={"displayModeBar": False})
        with g2:
            m1, m2 = st.columns(2)
            m1.metric(f"Rumbo ({punto_cardinal(e['rumbo_actual']).upper()})", f"{e['rumbo_actual']:.0f}°")
            m2.metric("Deseado", f"{e['rumbo_deseado']:.0f}°", f"error {e['error_rumbo']:+.0f}°", delta_color="off")
            d = e["distancia_cm"]
            m1.metric("Distancia (cm)", "—" if d >= 390 else f"{d:.0f}")
            m2.metric("Recorrido (m)", f"{rec.distancia_cm() / 100:.1f}")
            col = e.get("color", "desconocido")
            texto_col = "#111" if col in ("blanco", "amarillo") else "#fff"
            st.markdown(f'<div class="swatch" style="background:{config.COLOR_HEX.get(col, "#999")};'
                        f'color:{texto_col}">Piso: {col.upper()}</div>', unsafe_allow_html=True)
            st.caption(f"Motores I {e['vel_izq']} % / D {e['vel_der']} % · señal {e.get('rssi', '?')} dBm")

        t1, t2 = st.tabs(["🗺️ Ruta estimada", "📈 Rumbo en el tiempo"])
        with t1:
            st.plotly_chart(figura_ruta(rec, e["rumbo_actual"]), use_container_width=True,
                            config={"displayModeBar": False})
            st.caption("Ruta calculada con la brújula y la velocidad de los motores (aproximada).")
        with t2:
            st.plotly_chart(figura_historial(c.historial), use_container_width=True,
                            config={"displayModeBar": False})

        with st.expander("Variables en JSON"):
            st.code(json.dumps(e, ensure_ascii=False, indent=1), language="json")

    panel_vivo()


# ---------------------------------------------------------------------------
# Columna 3: LIRA por voz
# ---------------------------------------------------------------------------
with col_voz:
    st.subheader(f"🎙️ Habla con {NOMBRE}")
    frase = asistente_voz(nombre=NOMBRE, alias=config.ALIAS_VOZ, respuesta=ss.ultima_respuesta,
                          id_respuesta=ss.id_respuesta, hablar=ss.hablar, idioma="es-CO",
                          key="asistente_voz", default=None)
    if frase and frase.get("id") != ss.ultima_frase_voz:
        ss.ultima_frase_voz = frase["id"]
        procesar_mensaje(frase["texto"], origen="voz")
        st.rerun()
    st.caption(f"Toque el círculo una vez y hable normal: \"avanza\", \"aparca a la derecha\", "
               f"\"¿cuántos obstáculos llevas?\", \"modo autónomo\"… {NOMBRE} contesta en voz alta y sigue "
               "escuchando. Use Chrome o Edge; en el celular abra la app con `python iniciar_celular.py`.")

    caja = st.container(height=380)
    with caja:
        for m in ss.chat:
            with st.chat_message(m["rol"], avatar="🪙" if m["rol"] == "assistant" else "🧑"):
                st.markdown(m["texto"])

    with st.expander("Si la voz no funciona: escribir"):
        with st.form("form_texto", clear_on_submit=True, border=False):
            texto = st.text_input(f"Escribir a {NOMBRE}", placeholder="Pregunte sobre el carro o dé una orden…")
            if st.form_submit_button("Enviar", use_container_width=True) and texto.strip():
                procesar_mensaje(texto.strip())
                st.rerun()
