"""Gráficos de la presentación de SismoAlert (todas las fases). Cada función guarda un PNG
en FIG y devuelve su ruta. Paleta: la de referencia validada (azul, naranja, aqua) + gris para
la línea base; rampa azul para lo ordinal (más filtros = más oscuro)."""
import csv
import json
import statistics
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

AQUI = Path(__file__).parent
DAT = AQUI / "datos"
FIG = AQUI / "figuras"
FIG.mkdir(exist_ok=True)

TXT, TXT2, GRID, EJE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
AZUL, NAR, AQUA, GRIS = "#257de0", "#f47230", "#00b894", "#9a9a9a"
RAMPA = ["#84b9f3", "#257de0", "#0f4a96"]          # ordinal: sin filtros, +coh, +coh+clas
BUENO, MALO = "#0aac23", "#dc3c3d"

plt.rcParams.update({
    "font.family": "Arial", "font.size": 11, "text.color": TXT, "axes.labelcolor": TXT2,
    "axes.edgecolor": EJE, "xtick.color": TXT2, "ytick.color": TXT2, "axes.titlesize": 13,
    "axes.titleweight": "bold", "axes.titlecolor": TXT, "axes.titlelocation": "left",
    "axes.titlepad": 10, "figure.dpi": 200, "savefig.dpi": 200, "legend.frameon": False,
    "legend.fontsize": 10,
})


def limpio(ax, ejey=True, grid="y"):
    for s in ("top", "right") + (() if ejey else ("left",)):
        ax.spines[s].set_visible(False)
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def guardar(fig, nombre):
    f = FIG / f"{nombre}.png"
    fig.savefig(f, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return f


def etiquetas_barras(ax, barras, fmt="{:g}", dentro=False, tam=10, color=TXT):
    for b in barras:
        v = b.get_height()
        if np.isnan(v):
            continue
        ax.text(b.get_x() + b.get_width() / 2, v, fmt.format(v), ha="center",
                va="bottom", fontsize=tam, color=color)


# ------------------------------------------------------------------ esquema P y S
def onda():
    fig, ax = plt.subplots(figsize=(11, 3.2))
    t = np.linspace(0, 60, 4000)
    rng = np.random.default_rng(3)
    y = 0.03 * rng.standard_normal(t.size)
    y += np.where(t > 15, 0.25 * np.exp(-(t - 15) / 8) * np.sin(2 * np.pi * 3 * (t - 15)), 0)
    y += np.where(t > 38, 1.0 * np.exp(-(t - 38) / 7) * np.sin(2 * np.pi * 1.2 * (t - 38)), 0)
    ax.plot(t, y, color="#555", linewidth=0.7)
    ax.axvline(15, color=AZUL, linewidth=2)
    ax.axvline(38, color=MALO, linewidth=2)
    ax.axvspan(15, 19, color=AZUL, alpha=0.12)
    ax.annotate("", xy=(38, 1.18), xytext=(19, 1.18), arrowprops=dict(arrowstyle="<->", color=TXT, lw=1.5))
    ax.text(28.5, 1.27, "tiempo de aviso", ha="center", fontsize=13, weight="bold")
    ax.text(15.4, -1.18, "llega la onda P (débil, rápida)\nuna estación dispara", fontsize=11, color=AZUL)
    ax.text(38.4, -1.18, "llega la onda S (fuerte, lenta)\nes la que se siente", fontsize=11, color=MALO)
    ax.text(17, 0.85, "análisis\n+ envío", fontsize=9, ha="center", color=AZUL)
    ax.set_ylim(-1.4, 1.5)
    ax.set_yticks([])
    ax.set_xlabel("segundos desde el sismo")
    limpio(ax, ejey=False, grid=None)
    return guardar(fig, "onda")


# ------------------------------------------------------------------ línea de tiempo
FASES = [
    ("2026-10-21", "Asociador\nbayesiano (Japón)", 0),
    ("2026-10-22", "Magnitud\npreliminar", 1),
    ("2026-10-23", "Evaluación por\nsitio + latencia", 2),
    ("2026-10-26", "Ubicador:\nestaciones calladas", 0),
    ("2026-11-12", "Intensidad\ncalibrada en HEL", 1),
    ("2026-11-14", "Modelo sintético\nde la red", 2),
    ("2026-11-30", "Sismos\nlejanos", 0),
    ("2026-12-01", "Simulación\npública", 1),
    ("2026-12-04", "Monte Carlo +\nmodelo andino", 2),
    ("2026-12-05", "Cruce con\ncatálogos", 0),
    ("2026-12-07", "Red escalable:\ncoherencia y\nclasificador", 1),
    ("2026-12-09", "Evaluación\nen Bogotá", 2),
]


def linea_tiempo():
    """Hitos con separación pareja (no a escala de fechas) para que no se encimen."""
    fig, ax = plt.subplots(figsize=(13.5, 3.4))
    n = len(FASES)
    ax.axhline(0, color=EJE, linewidth=2, zorder=1)
    meses = {"10": "oct", "11": "nov", "12": "dic"}
    for i, (f, txt, _) in enumerate(FASES):
        arriba = i % 2 == 0
        h = 1.0 if arriba else -1.0
        ax.plot([i, i], [0, h * 0.55], color=EJE, linewidth=1, zorder=1)
        ax.scatter([i], [0], s=80, color=AZUL, zorder=3, edgecolor="white", linewidth=2)
        ax.text(i, h * 0.62, f"{int(f[8:])}-{meses[f[5:7]]}", ha="center", va="bottom" if arriba else "top",
                fontsize=9, color=TXT2, weight="bold")
        ax.text(i, h * 0.95, txt, ha="center", va="bottom" if arriba else "top", fontsize=9.5, color=TXT,
                wrap=True)
    ax.set_ylim(-2.1, 2.1)
    ax.set_xlim(-0.8, n - 0.2)
    ax.axis("off")
    return guardar(fig, "linea_tiempo")


# ------------------------------------------------------------------ fase 1: asociador
def asociador():
    fig, axs = plt.subplots(1, 3, figsize=(13, 4))
    datos = [("Detecciones falsas", 549, 346, "{:.0f}"),
             ("Falsas de nivel «alta»", 271, 157, "{:.0f}"),
             ("Disparos ajenos dentro\nde detecciones reales (%)", 23, 7, "{:.0f} %")]
    for ax, (tit, a, b, fmt) in zip(axs, datos):
        br = ax.bar([0, 1], [a, b], color=[GRIS, AZUL], width=0.6, edgecolor="white", linewidth=2)
        for r, v in zip(br, (a, b)):
            ax.text(r.get_x() + r.get_width() / 2, v, fmt.format(v), ha="center", va="bottom", fontsize=13)
        ax.set_xticks([0, 1], ["Ventana 120 s\n(antes)", "Bayesiano\n(ahora)"])
        ax.set_title(tit, fontsize=12)
        ax.text(0.5, 0.92, f"−{100 * (a - b) / a:.0f} %", transform=ax.transAxes, ha="center",
                fontsize=14, weight="bold", color="#006c10")
        ax.set_ylim(0, a * 1.25)
        ax.set_yticks([])
        limpio(ax, ejey=False, grid=None)
    fig.tight_layout(w_pad=3)
    return guardar(fig, "asociador")


# ------------------------------------------------------------------ fase 1: magnitud
def magnitud():
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 4.2), gridspec_kw={"width_ratios": [1.1, 1]})
    # error mediano por rango, con ubicación del catálogo vs del sistema
    rangos = ["M<3", "M3–4", "M4–5", "M≥5"]
    cat = [-0.2, 0.0, -0.3, -0.1]
    sis = [np.nan, np.nan, -0.6, -1.0]
    x = np.arange(4)
    b1 = a1.bar(x - 0.2, cat, 0.38, color=AZUL, label="con la ubicación del catálogo", edgecolor="white", linewidth=2)
    b2 = a1.bar(x + 0.2, sis, 0.38, color=NAR, label="con la ubicación del sistema", edgecolor="white", linewidth=2)
    for bs in (b1, b2):
        for r in bs:
            v = r.get_height()
            if not np.isnan(v):
                a1.text(r.get_x() + r.get_width() / 2, v - 0.03 if v < 0 else v + 0.02, f"{v:+.1f}".replace("+0.0", "0,0").replace(".", ","),
                        ha="center", va="top" if v < 0 else "bottom", fontsize=10)
    a1.axhline(0, color=EJE)
    a1.set_xticks(x, rangos)
    a1.set_ylim(-1.25, 0.3)
    a1.set_ylabel("error mediano de magnitud")
    a1.set_title("Error de la magnitud preliminar")
    a1.legend(loc="lower left")
    limpio(a1)
    # Panamá Mw 7,7
    etq = ["Solo HEL", "Velocidad 2–10 Hz\n(se satura)", "Desplazamiento\n0,2–5 Hz (2 min)"]
    val = [4.7, 5.1, 7.3]
    br = a2.barh(range(3), val, color=[GRIS, GRIS, AZUL], height=0.55, edgecolor="white", linewidth=2)
    for r, v in zip(br, val):
        a2.text(v - 0.1, r.get_y() + r.get_height() / 2, f"M{v:.1f}".replace(".", ","), va="center", ha="right",
                fontsize=12, color="white", weight="bold")
    a2.axvline(7.7, color=TXT, linestyle="--", linewidth=1.2)
    a2.text(7.75, -0.42, "real: Mw 7,7", ha="left", va="center", fontsize=10)
    a2.set_yticks(range(3), etq)
    a2.set_xlim(3, 8.4)
    a2.invert_yaxis()
    a2.set_title("Panamá, 9-oct-2026: magnitud calculada")
    limpio(a2, grid="x")
    fig.tight_layout(w_pad=4)
    return guardar(fig, "magnitud")


# ------------------------------------------------------------------ fase 1: ubicación
def ubicacion():
    fig, ax = plt.subplots(figsize=(12, 3.6))
    filas = [("Sismos fuera de la red\n(error mediano, VM sep–oct)", 248, 89, "piso de «callada» por estación"),
             ("M6,8 Chiapas, 30-nov\n(error de epicentro)", 900, 44, "29 estaciones lejanas (Arizona–Chile)")]
    for i, (et, a, b, como) in enumerate(filas):
        ax.plot([b, a], [i, i], color=EJE, linewidth=3, zorder=1)
        ax.scatter([a], [i], s=160, color=GRIS, zorder=3, edgecolor="white", linewidth=2)
        ax.scatter([b], [i], s=160, color=AZUL, zorder=3, edgecolor="white", linewidth=2)
        ax.text(a, i - 0.28, f"{a} km", ha="center", fontsize=11, color=TXT2)
        ax.text(b, i - 0.28, f"{b} km", ha="center", fontsize=11, weight="bold")
        ax.text((a + b) / 2, i + 0.25, como, ha="center", fontsize=10, color=TXT2)
    ax.set_yticks(range(2), [f[0] for f in filas])
    ax.set_ylim(1.6, -0.6)
    ax.set_xlim(0, 980)
    ax.set_xlabel("error de ubicación (km)")
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color=GRIS, ms=10, label="antes"),
                       Line2D([], [], marker="o", ls="", color=AZUL, ms=10, label="después")],
              loc="lower right", ncol=2)
    limpio(ax, grid="x")
    return guardar(fig, "ubicacion")


# ------------------------------------------------------------------ latencia
def latencia():
    est = [("OTAV (EC)", 24.6), ("HEL (Medellín)", 16.5), ("RUS", 16.5), ("URI", 14.0), ("ARGC", 13.6),
           ("PRV", 13.5), ("OCA", 13.2), ("SMAR", 9.1), ("PUYO (EC)", 5.0)]
    fig, ax = plt.subplots(figsize=(12, 4.3))
    cols = [NAR if "HEL" in e else GRIS for e, _ in est]
    br = ax.barh(range(len(est)), [v for _, v in est], color=cols, height=0.62, edgecolor="white", linewidth=2)
    for r, (_, v) in zip(br, est):
        ax.text(v + 0.3, r.get_y() + r.get_height() / 2, f"{v:.1f} s".replace(".", ","), va="center", fontsize=10.5)
    ax.axvline(5, color=AZUL, linewidth=1.5, linestyle="--")
    ax.text(5.2, -0.75, "conexión directa (~5 s)", color=AZUL, fontsize=10)
    ax.set_yticks(range(len(est)), [e for e, _ in est])
    ax.invert_yaxis()
    ax.set_xlabel("retraso mediano de los datos (s), registro del M920x, 24-oct a 6-dic")
    limpio(ax, grid="x")
    return guardar(fig, "latencia")


# ------------------------------------------------------------------ evaluación por sitio (Meier)
def maneras():
    filas = [("Sistema de entonces\n(nivel alta o media)", 0.82, 75, 28, GRIS),
             ("Magnitud del sistema\n(p* = 0,5)", 0.83, 32, 20, AZUL),
             ("Magnitud del catálogo\n(ideal)", 0.87, 11, 25, AQUA),
             ("Red ideal\n(cota)", 0.88, 12, 26, NAR)]
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.1))
    for ax, (j, tit, fmt) in zip(axs, [(1, "Sentidos avisados (TPR)", "{:.0%}"),
                                       (2, "Alertas en sismos no sentidos", "{:.0f}"),
                                       (3, "Aviso mediano (s)", "{:.0f} s")]):
        vals = [f[j] for f in filas]
        br = ax.bar(range(4), vals, color=[f[4] for f in filas], width=0.65, edgecolor="white", linewidth=2)
        for r, v in zip(br, vals):
            ax.text(r.get_x() + r.get_width() / 2, v, fmt.format(v).replace(".", ","), ha="center", va="bottom", fontsize=11)
        ax.set_xticks(range(4), [f[0] for f in filas], fontsize=8.5)
        ax.set_title(tit, fontsize=12)
        ax.set_yticks([])
        ax.set_ylim(0, max(vals) * 1.2)
        limpio(ax, ejey=False, grid=None)
    fig.tight_layout(w_pad=2)
    return guardar(fig, "maneras")


# ------------------------------------------------------------------ regla de previsión
def regla():
    pts = [("p 0,50 (antes)", 59, 18, 21), ("p 0,15 + sesgo", 48, 18, 21), ("p 0,30 + sesgo", 33, 18, 21),
           ("p 0,30 sin sesgo (elegida)", 26, 18, 21), ("p 0,40 sin sesgo", 18, 18, 16),
           ("p 0,50 sin sesgo", 18, 17, 14)]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 4.2))
    x = np.arange(len(pts))
    cols = [GRIS] * 3 + [AZUL] + [GRIS] * 2
    b = a1.bar(x, [p[1] for p in pts], color=cols, width=0.65, edgecolor="white", linewidth=2)
    etiquetas_barras(a1, b, "{:.0f}")
    a1.set_title("Alertas en sismos no sentidos (lote de 114)")
    b = a2.bar(x, [p[3] for p in pts], color=cols, width=0.65, edgecolor="white", linewidth=2)
    etiquetas_barras(a2, b, "{:.0f} s")
    a2.set_title("Aviso mediano antes de MMI 2 en HEL")
    for ax in (a1, a2):
        ax.set_xticks(x, [p[0].replace(" (", "\n(").replace(" sin", "\nsin").replace(" +", "\n+") for p in pts], fontsize=8.5)
        ax.set_yticks([])
        limpio(ax, ejey=False, grid=None)
    for i, p in enumerate(pts):
        a1.text(i, -10, f"{p[2]}/19", ha="center", fontsize=9, color=TXT2)
    a1.text(-0.9, -10, "avisados:", ha="right", fontsize=9, color=TXT2)
    a1.set_ylim(-14, 68)
    fig.tight_layout(w_pad=3)
    return guardar(fig, "regla")


# ------------------------------------------------------------------ modelo sintético
ESC = [("actual", "Red de hoy (11)", GRIS), ("sgc_telemetria", "SGC en tiempo real (75)", AZUL),
       ("sgc_completa", "SGC completa (180)", AQUA)]


def _sim():
    return list(csv.DictReader(open(DAT / "simulacion.csv", encoding="utf-8-sig")))


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def sim_cajas():
    filas = [r for r in _sim() if _f(r["mag"]) >= 4]
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.4), sharey=True)
    for ax, (ret, tit) in zip(axs, [("publico", "Retraso público (~16 s)"), ("directo", "Conexión directa (~2 s)")]):
        datos = [[_f(r[f"{k}_{ret}_aviso_s_p50"]) for r in filas if not np.isnan(_f(r[f"{k}_{ret}_aviso_s_p50"]))] for k, _, _ in ESC]
        rng = np.random.default_rng(1)
        for i, (d, (_, nom, c)) in enumerate(zip(datos, ESC)):
            ax.scatter(rng.normal(i, 0.07, len(d)), d, s=12, color=c, alpha=0.45, edgecolor="none")
            med = statistics.median(d)
            ax.plot([i - 0.3, i + 0.3], [med, med], color=TXT, linewidth=2.2)
            ax.text(i + 0.33, med, f"{med:+.0f} s", va="center", fontsize=11, weight="bold")
        ax.axhline(0, color=MALO, linewidth=1.2)
        ax.set_xticks(range(3), [n for _, n, _ in ESC])
        ax.set_title(tit)
        limpio(ax)
    axs[0].set_ylabel("segundos de aviso antes de la onda S en Medellín")
    axs[0].text(-0.45, 2, "la S ya llegó ↓", color=MALO, fontsize=9.5, va="bottom")
    fig.tight_layout(w_pad=2)
    return guardar(fig, "sim_cajas"), len(filas)


def sim_prob():
    filas = [r for r in _sim() if _f(r["mag"]) >= 4]
    fig, ax = plt.subplots(figsize=(12, 3.9))
    x = np.arange(3)
    for j, (ret, nom, alfa) in enumerate([("publico", "retraso público", 0.55), ("directo", "conexión directa", 1.0)]):
        vals = [np.nanmean([_f(r[f"{k}_{ret}_prob_aviso"]) for r in filas]) for k, _, _ in ESC]
        br = ax.bar(x + (j - 0.5) * 0.38, vals, 0.36, color=[c for *_, c in ESC], alpha=alfa,
                    edgecolor="white", linewidth=2, hatch=None if j else "//")
        for r, v in zip(br, vals):
            ax.text(r.get_x() + r.get_width() / 2, v + 0.01, f"{v:.0%}", ha="center", va="bottom", fontsize=11)
    ax.set_xticks(x, [n for _, n, _ in ESC])
    ax.set_ylim(0, 1.15)
    ax.set_yticks([])
    ax.legend(handles=[Patch(facecolor="#cccccc", hatch="//", edgecolor="white", label="retraso público (~16 s)"),
                       Patch(facecolor="#777777", label="conexión directa (~2 s)")], loc="upper left")
    ax.set_title(f"Probabilidad de avisar antes de la onda S (promedio de {len(filas)} sismos M ≥ 4, 400 sorteos c/u)")
    limpio(ax, ejey=False, grid=None)
    return guardar(fig, "sim_prob")


def sim_distancia():
    filas = _sim()
    fig, ax = plt.subplots(figsize=(12, 4.4))
    for k, ret, c, lab in [("actual", "publico", GRIS, "Red de hoy, retraso público"),
                           ("sgc_completa", "directo", AQUA, "SGC completa, conexión directa")]:
        xs = [_f(r["km_medellin"]) for r in filas]
        ys = [_f(r[f"{k}_{ret}_aviso_s_p50"]) for r in filas]
        ax.scatter(xs, ys, s=10, color=c, alpha=0.6, label=lab, edgecolor="none")
    ax.axhline(0, color=MALO, linewidth=1.2)
    ax.axvspan(0, 40, color=MALO, alpha=0.08)
    ax.text(20, ax.get_ylim()[1] * 0.85, "zona\nciega", ha="center", color=MALO, fontsize=10)
    ax.set_xlim(0, 800)
    ax.set_xlabel("distancia del epicentro a Medellín (km)")
    ax.set_ylabel("aviso antes de la S (s)")
    ax.legend(loc="upper left", markerscale=2.5)
    ax.set_title(f"Cada punto es un sismo del catálogo del SGC (M ≥ 3, mar–nov 2026, n = {len(filas)})")
    limpio(ax)
    return guardar(fig, "sim_distancia")


# ------------------------------------------------------------------ sistema en vivo
def vivo():
    feats = json.load(open(DAT / "vivo.geojson", encoding="utf-8"))["features"]
    sem = {}
    for f in feats:
        p = f["properties"]
        if p.get("nivel") not in ("alta", "media", "baja") or not p.get("primera_senal"):
            continue
        t = datetime.fromisoformat(p["primera_senal"][:19])
        w = (t - timedelta(days=t.weekday())).date()
        d = sem.setdefault(w, {"alta": 0, "media": 0, "baja": 0, "cat": 0})
        d[p["nivel"]] += 1
        d["cat"] += bool(p["deteccion"].get("catalog"))
    ws = sorted(sem)[1:-1]  # sin semanas incompletas
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(13, 5.2), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    abajo = np.zeros(len(ws))
    for niv, c in (("alta", RAMPA[2]), ("media", RAMPA[1]), ("baja", RAMPA[0])):
        v = np.array([sem[w][niv] for w in ws])
        a1.bar(ws, v, 6.2, align="edge", bottom=abajo, color=c, label=niv, edgecolor="white", linewidth=1)
        abajo += v
    a1.set_title("Detecciones por semana en vivo (VM → M920x), por nivel")
    a1.legend(ncol=3, loc="lower left", bbox_to_anchor=(0.62, 1.0))
    frac = [100 * sem[w]["cat"] / max(1, sum(sem[w][n] for n in ("alta", "media", "baja"))) for w in ws]
    a2.plot([w + timedelta(days=3) for w in ws], frac, color=AZUL, linewidth=2, marker="o", ms=4)
    a2.set_title("% de detecciones con sismo de catálogo", fontsize=11)
    a2.set_ylim(0, max(frac) * 1.3)
    for fecha, txt in (("2026-10-22", "bayesiano"), ("2026-11-12", "intensidad HEL"), ("2026-11-30", "Japon2 + lejanos"),
                       ("2026-12-02", "SGC bloquea (403)")):
        x = datetime.fromisoformat(fecha).date()
        for ax in (a1, a2):
            ax.axvline(x, color=EJE, linestyle="--", linewidth=1)
        a1.text(x, a1.get_ylim()[1] * 0.97, txt + " ", fontsize=9, color=TXT2, va="top", ha="right", rotation=90)
    import matplotlib.dates as mdates
    a2.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=0, interval=2))
    a2.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: (lambda d: f"{d.day}-{['', 'ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'][d.month]}")(mdates.num2date(v))))
    for ax in (a1, a2):
        limpio(ax)
    fig.tight_layout()
    n = sum(sum(sem[w][k] for k in ("alta", "media", "baja")) for w in sem)
    return guardar(fig, "vivo"), n, ws[0], ws[-1]


# ------------------------------------------------------------------ ejemplo M7,4
def ejemplo_m74():
    ciud = [("Quibdó", -35, -3, 8), ("Pereira", -32, -4, 7), ("Manizales", -30, -1, 10), ("Armenia", -29, -1, 10),
            ("Ibagué", -21, 7, 18), ("Cali", -14, 13, 24), ("Bogotá", 0, 31, 42), ("Villavicencio", 14, 44, 55)]
    fig, ax = plt.subplots(figsize=(13, 4.6))
    y = np.arange(len(ciud))
    for j, (lab, c) in enumerate([("Red de hoy, 16 s de retraso", GRIS), ("SGC, 16 s de retraso", AZUL),
                                  ("SGC con conexión directa (5 s)", AQUA)]):
        v = [r[j + 1] for r in ciud]
        br = ax.barh(y + (j - 1) * 0.27, v, 0.25, color=c, label=lab, edgecolor="white", linewidth=1)
        for r, val in zip(br, v):
            ax.text(val + (0.8 if val >= 0 else -0.8), r.get_y() + r.get_height() / 2, f"{val:+d}",
                    va="center", ha="left" if val >= 0 else "right", fontsize=8.5, color=TXT2)
    ax.axvline(0, color=TXT, linewidth=1)
    ax.set_yticks(y, [c[0] for c in ciud])
    ax.invert_yaxis()
    ax.set_xlabel("segundos de aviso antes de la sacudida fuerte (negativo: la alerta llega tarde)")
    ax.legend(loc="lower left")
    limpio(ax, grid="x")
    return guardar(fig, "ejemplo_m74")


# ================================================================== repaso con señal real
CONF_MED = [("hoy", "Hoy (11)"), ("sismometros", "113 sism."), ("sismometros-coh", "113 sism.\n+coh."),
            ("sismometros-clas", "113 sism.\n+coh.+clas."), ("completa", "184 est."),
            ("completa-coh", "184 est.\n+coh."), ("completa-clas", "184 est.\n+coh.+clas.")]
CONF_BOG = [("hoy", "Hoy (11)"), ("sismometros", "113 sism."), ("sismometros-clas", "113 sism.\n+coh.+clas."),
            ("completa-clas", "184 est.\n+coh.+clas.")]


def color_conf(k):
    if k == "hoy":
        return GRIS
    return RAMPA[2] if "clas" in k else RAMPA[1] if "coh" in k else RAMPA[0]


def cargar_ciudad(prefijo, confs):
    """Une los JSON por red de exportar.py: {sismos: [...], redes: {...}}."""
    out = None
    for k, _ in confs:
        f = DAT / f"{prefijo}-{k}.json"
        if not f.exists():
            continue
        d = json.load(open(f, encoding="utf-8"))
        if out is None:
            out = d
        else:
            out["redes"].update(d["redes"])
    if out:  # el universo de Medellín trae un sismo repetido (11-abr-2016)
        vistos, unicos = set(), []
        for s in out["sismos"]:
            if s["id"] not in vistos:
                vistos.add(s["id"])
                unicos.append(s)
        out["sismos"] = unicos
    return out


def resumen_ciudad(C, k, lat=16, umbral=2):
    """TP, FN, FP, aviso mediano y falsas de la regla operativa para una red."""
    r = C["redes"][k]
    clases = [v.get(f"c{umbral}_{lat}") for v in r["por_sismo"].values()]
    tp = [c for c in clases if c and c[0] == "TP"]
    fn = sum(1 for c in clases if c and c[0] == "FN")
    fp = sum(1 for c in clases if c and c[0] == "FP")
    av = statistics.median([c[1] for c in tp]) if tp else None
    return {"tp": len(tp), "fn": fn, "fp": fp, "aviso": av, "falsas": r["falsas"],
            "tpr": len(tp) / (len(tp) + fn) if tp or fn else None}


def barras_config(C, confs, nombre, ciudad, n_sismos):
    ks = [k for k, _ in confs if k in C["redes"]]
    lab = dict(confs)
    R = {k: resumen_ciudad(C, k) for k in ks}
    fig, axs = plt.subplots(1, 3, figsize=(13.5, 4.5))
    specs = [("falsas", f"Detecciones sin sismo\n(en {n_sismos} repasos)", "{:.0f}"),
             ("tpr", f"Sentidos (MMI ≥ 2) avisados a tiempo\nen {ciudad}", "{:.0%}"),
             ("aviso", f"Aviso mediano en {ciudad}\n(retraso 16 s)", "{:.0f} s")]
    for ax, (campo, tit, fmt) in zip(axs, specs):
        vals = [R[k][campo] if R[k][campo] is not None else np.nan for k in ks]
        br = ax.bar(range(len(ks)), vals, color=[color_conf(k) for k in ks], width=0.7, edgecolor="white", linewidth=2)
        for r, v, k in zip(br, vals, ks):
            if not np.isnan(v):
                t = fmt.format(v)
                if campo == "tpr":
                    t += f"\n{R[k]['tp']}/{R[k]['tp'] + R[k]['fn']}"
                ax.text(r.get_x() + r.get_width() / 2, v, t, ha="center", va="bottom", fontsize=9.5)
        ax.set_xticks(range(len(ks)), [lab[k] for k in ks], fontsize=8.5)
        ax.set_title(tit, fontsize=11.5)
        ax.set_yticks([])
        ax.set_ylim(0, np.nanmax(vals) * 1.28)
        limpio(ax, ejey=False, grid=None)
    fig.legend(handles=[Patch(color=GRIS, label="red de hoy"), Patch(color=RAMPA[0], label="sin filtros"),
                        Patch(color=RAMPA[1], label="+ coherencia"), Patch(color=RAMPA[2], label="+ coherencia + clasificador")],
               loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.06))
    fig.tight_layout(w_pad=2, rect=(0, 0.04, 1, 1))
    return guardar(fig, nombre), R


def sentidos_puntos(C, confs, nombre, mmi_min, ciudad, lat=16):
    """Una fila por sismo sentido; puntos = segundos de aviso con cada red; ✕ = sin aviso a tiempo."""
    ks = [k for k in confs if k in C["redes"]]
    cols = {"hoy": GRIS, "sismometros": RAMPA[0], "sismometros-clas": AZUL, "completa-clas": NAR}
    labs = {"hoy": "Red de hoy", "sismometros": "113 sismómetros sin filtros",
            "sismometros-clas": "113 sismómetros + filtros", "completa-clas": "184 estaciones + filtros"}
    sis = sorted([s for s in C["sismos"] if (s["mmi"] or 0) >= mmi_min], key=lambda s: s["t"])
    h = 0.27 * len(sis) + 1.3
    fig, ax = plt.subplots(figsize=(9.5, max(4.2, h)))
    off = np.linspace(-0.27, 0.27, len(ks))
    for i, s in enumerate(sis):
        for o, k in zip(off, ks):
            c = C["redes"][k]["por_sismo"].get(s["id"], {}).get(f"c2_{lat}")
            if c and c[0] == "TP":
                ax.scatter(c[1], i + o, s=38, color=cols[k], edgecolor="white", linewidth=0.8, zorder=3)
            else:
                ax.scatter(-8, i + o, s=30, marker="x", color=cols[k], linewidth=1.6, zorder=3)
    eti = []
    for s in sis:
        f = s["t"][:10]
        eti.append(f"{f}  M{s['mag']:.1f}  {s['dist_km']:.0f} km  MMI {s['mmi']:.1f}".replace(".", ","))
    ax.set_yticks(range(len(sis)), eti, fontsize=9.5, family="Consolas")
    ax.invert_yaxis()
    ax.axvline(0, color=EJE)
    ax.axvspan(-12, -4, color="#f6f6f6", zorder=0)
    ax.text(-8, -0.9, "sin aviso\na tiempo", ha="center", fontsize=8.5, color=TXT2)
    ax.set_xlim(-12, None)
    ax.set_xlabel(f"segundos de aviso antes de que {ciudad} llegue a MMI 2\n(retraso de los datos: {lat} s)")
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color=cols[k], ms=7, label=labs[k]) for k in ks],
              loc="lower right", fontsize=9)
    limpio(ax, grid="x")
    return guardar(fig, nombre), len(sis)


def mapa_sentidos(C, nombre, ciudad, latlon, extent):
    paises = json.load(open(DAT / "ne_50m_admin_0_countries.geojson", encoding="utf-8"))["features"]
    fig, ax = plt.subplots(figsize=(7.2, 7.2))
    for f in paises:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            x, y = zip(*poly[0])
            ax.fill(x, y, color="#f4f4f4", edgecolor="#bdbdbd", linewidth=0.7, zorder=0)
    sis = C["sismos"]
    no = [s for s in sis if (s["mmi"] or 0) < 2]
    ax.scatter([s["lon"] for s in no], [s["lat"] for s in no], s=[4 * s["mag"] ** 2 for s in no],
               facecolor="none", edgecolor=GRIS, linewidth=0.8, label=f"no sentidos ({len(no)})", zorder=2)
    for lo, hi, c, lab in [(2, 3, RAMPA[0], "MMI 2–3"), (3, 4, RAMPA[1], "MMI 3–4"), (4, 9, RAMPA[2], "MMI ≥ 4")]:
        ss = [s for s in sis if lo <= (s["mmi"] or 0) < hi]
        ax.scatter([s["lon"] for s in ss], [s["lat"] for s in ss], s=[4 * s["mag"] ** 2 for s in ss], color=c,
                   edgecolor="white", linewidth=0.8, label=f"{lab} ({len(ss)})", zorder=3)
    ax.scatter([latlon[1]], [latlon[0]], marker="*", s=380, color=NAR, edgecolor="white", linewidth=1.2, zorder=4)
    ax.text(latlon[1] + 0.3, latlon[0] + 0.25, ciudad, fontsize=12, weight="bold", zorder=5)
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect("equal")
    ax.tick_params(labelsize=8)
    ax.legend(loc="lower left", fontsize=9, title="intensidad medida", title_fontsize=9,
              facecolor="white", frameon=True, edgecolor="#dddddd")
    for s in ax.spines.values():
        s.set_color("#dddddd")
    return guardar(fig, nombre)


def comparar_ciudades(RM, RB):
    ks = [("hoy", "Hoy (11)"), ("sismometros", "113 sism.\nsin filtros"),
          ("sismometros-clas", "113 sism.\n+ filtros"), ("completa-clas", "184 est.\n+ filtros")]
    fig, axs = plt.subplots(1, 3, figsize=(13.5, 4.3))
    x = np.arange(len(ks))
    for ax, (campo, tit, fmt) in zip(axs, [("tpr", "Sentidos avisados a tiempo", "{:.0%}"),
                                           ("aviso", "Aviso mediano (s)", "{:.0f}"),
                                           ("falsas", "Detecciones sin sismo", "{:.0f}")]):
        for j, (R, c, lab) in enumerate([(RM, AZUL, "Medellín (HEL)"), (RB, NAR, "Bogotá (BOG)")]):
            v = [R[k][campo] if k in R and R[k][campo] is not None else np.nan for k, _ in ks]
            br = ax.bar(x + (j - 0.5) * 0.38, v, 0.36, color=c, label=lab, edgecolor="white", linewidth=2)
            for r, val in zip(br, v):
                if not np.isnan(val):
                    ax.text(r.get_x() + r.get_width() / 2, val, fmt.format(val), ha="center", va="bottom", fontsize=9)
        ax.set_xticks(x, [l for _, l in ks], fontsize=8.5)
        ax.set_title(tit, fontsize=12)
        ax.set_yticks([])
        limpio(ax, ejey=False, grid=None)
    fig.legend(handles=[Patch(color=AZUL, label="Medellín (HEL)"), Patch(color=NAR, label="Bogotá (BOG)")],
               loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.05))
    fig.tight_layout(w_pad=2, rect=(0, 0.05, 1, 1))
    return guardar(fig, "comparar_ciudades")


def latencia_pendiente(RM5, RM16, RB5, RB16):
    fig, axs = plt.subplots(1, 2, figsize=(12.5, 4.3), sharey=True)
    ks = [("hoy", "Hoy", GRIS), ("sismometros-clas", "113 sism. + filtros", AZUL), ("completa-clas", "184 est. + filtros", AQUA)]
    for ax, (A16, A5, tit) in zip(axs, [(RM16, RM5, "Medellín"), (RB16, RB5, "Bogotá")]):
        etq = []
        for k, lab, c in ks:
            if k not in A16 or A16[k]["aviso"] is None:
                continue
            y = [A16[k]["aviso"], A5[k]["aviso"]]
            ax.plot([0, 1], y, color=c, linewidth=2.5, marker="o", ms=8)
            etq.append([y[1], f"{lab}: {y[0]:.0f} → {y[1]:.0f} s"])
        etq.sort()
        for i in range(1, len(etq)):  # separar etiquetas a menos de 2,2 s
            etq[i][0] = max(etq[i][0], etq[i - 1][0] + 2.2)
        for y, t in etq:
            ax.text(1.06, y, t, va="center", fontsize=10.5)
        ax.set_xticks([0, 1], ["16 s (hoy)", "5 s (directo)"])
        ax.set_xlim(-0.2, 2.1)
        ax.set_title(tit)
        limpio(ax)
    axs[0].set_ylabel("aviso mediano (s)")
    fig.tight_layout(w_pad=2)
    return guardar(fig, "latencia_pendiente")


def mejoras(filas):
    """filas: (fase, qué, antes, después, unidad, mejor_si_baja)."""
    fig, ax = plt.subplots(figsize=(13, 0.62 * len(filas) + 1))
    for i, (fase, que, a, b, u, baja) in enumerate(filas):
        cambio = (a - b) / a if baja else (b - a) / a
        ax.barh(i, cambio * 100, color=AZUL if cambio > 0 else MALO, height=0.55, edgecolor="white")
        ax.text(cambio * 100 + 3, i, f"{a:g} → {b:g} {u}".replace(".", ","), va="center", fontsize=11)
    ax.set_yticks(range(len(filas)), [f"{f}: {q}" for f, q, *_ in filas], fontsize=11)
    ax.invert_yaxis()
    ax.set_xlabel("mejora (%) respecto a lo anterior — cada fila en su propia medida")
    ax.set_xlim(0, max(((a - b) / a if baja else (b - a) / a) * 100 for _, _, a, b, _, baja in filas) * 1.35)
    limpio(ax, grid="x")
    return guardar(fig, "mejoras")
