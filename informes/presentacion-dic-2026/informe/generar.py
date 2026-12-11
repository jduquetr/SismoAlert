"""Informe para no especialistas: la revisión de SismoAlert para crecer a la red del SGC."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

AQUI = Path(__file__).parent
T = json.load(open(AQUI / "tabla.json", encoding="utf-8"))
TB = json.load(open(AQUI / "tabla_bog.json", encoding="utf-8"))
FIGURAS = AQUI.parent / "figuras"
SALIDA = Path(sys.argv[1]) if len(sys.argv) > 1 else AQUI / "informe.pdf"

pdfmetrics.registerFont(TTFont("Arial", "C:/Windows/Fonts/arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-B", "C:/Windows/Fonts/arialbd.ttf"))
pdfmetrics.registerFont(TTFont("Arial-I", "C:/Windows/Fonts/ariali.ttf"))
pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-B", italic="Arial-I", boldItalic="Arial-B")

AZUL = colors.HexColor("#1f4e79")
GRIS = colors.HexColor("#555555")
FONDO = colors.HexColor("#eef3f8")
ss = getSampleStyleSheet()
N = ParagraphStyle("n", parent=ss["Normal"], fontName="Arial", fontSize=10.5, leading=14.5, spaceAfter=6)
P = ParagraphStyle("p", parent=N, leftIndent=12, bulletIndent=2, spaceAfter=3)
H1 = ParagraphStyle("h1", parent=N, fontName="Arial-B", fontSize=15, leading=19, textColor=AZUL,
                    spaceBefore=12, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=N, fontName="Arial-B", fontSize=12, leading=15, textColor=AZUL,
                    spaceBefore=8, spaceAfter=5)
NOTA = ParagraphStyle("nota", parent=N, fontSize=9, leading=12, textColor=GRIS)
CAJA = ParagraphStyle("caja", parent=N, backColor=FONDO, borderPadding=8, spaceBefore=6, spaceAfter=10)
TIT = ParagraphStyle("tit", parent=N, fontName="Arial-B", fontSize=22, leading=27, textColor=AZUL,
                     alignment=TA_CENTER, spaceAfter=6)
SUB = ParagraphStyle("sub", parent=N, fontSize=12, leading=16, alignment=TA_CENTER, textColor=GRIS)
CEL = ParagraphStyle("cel", parent=N, fontSize=9, leading=11.5, spaceAfter=0)
CELB = ParagraphStyle("celb", parent=CEL, fontName="Arial-B")


def p(t, st=N):
    return Paragraph(t, st)


def bullets(items):
    return [Paragraph(t, P, bulletText="•") for t in items if t]


def tabla(filas, anchos, cabecera=True, resaltar=None):
    data = [[Paragraph(str(c), CELB if (cabecera and i == 0) else CEL) for c in f]
            for i, f in enumerate(filas)]
    t = Table(data, colWidths=[a * cm for a in anchos], repeatRows=1 if cabecera else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b0b8c4")),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if cabecera:
        st.append(("BACKGROUND", (0, 0), (-1, 0), FONDO))
    for r in resaltar or []:
        st.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fff4d6")))
    t.setStyle(TableStyle(st))
    return t


def v(k, campo, umbral="mmi2"):
    return T[k][umbral][campo] if campo != "falsas" else T[k]["falsas"]


VERS = [("hoy", "Red de hoy (11 estaciones)", "—"),
        ("sismometros", "SGC, 113 sismómetros", "ninguna"),
        ("sismometros-coh", "SGC, 113 sismómetros", "coherencia"),
        ("sismometros-clas", "SGC, 113 sismómetros", "coherencia + clasificador"),
        ("completa", "SGC completa, 184 estaciones", "ninguna"),
        ("completa-coh", "SGC completa, 184 estaciones", "coherencia"),
        ("completa-clas", "SGC completa, 184 estaciones", "coherencia + clasificador")]
VERS = [x for x in VERS if f"{x[0]}-16" in T]


def grafico():
    etiquetas = {"hoy": "Hoy\n(11)", "sismometros": "113 sism.\nsin filtros",
                 "sismometros-coh": "113 sism.\n+coherencia", "sismometros-clas": "113 sism.\n+coh.+clasif.",
                 "completa": "184 est.\nsin filtros", "completa-coh": "184 est.\n+coherencia",
                 "completa-clas": "184 est.\n+coh.+clasif."}
    ks = [k for k, _, _ in VERS]
    vals = [T[f"{k}-16"]["falsas"] for k in ks]
    avis = [int(T[f"{k}-16"]["mmi2"]["aviso"]) for k in ks]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), dpi=200)
    col = ["#8a8a8a"] + ["#2f6fad" if "clas" in k else "#7aa6d1" if "coh" in k else "#c9d9ea" for k in ks[1:]]
    for ax, y, tit, fmt in ((a1, vals, f"Detecciones sin sismo (en {T['sismos']} sismos)", "{}"),
                            (a2, avis, "Aviso mediano en Medellín (s)\nretraso de los datos 16 s", "{} s")):
        b = ax.bar(range(len(ks)), y, color=col, edgecolor="white", linewidth=1.5)
        for r, val in zip(b, y):
            ax.text(r.get_x() + r.get_width() / 2, r.get_height(), fmt.format(val), ha="center",
                    va="bottom", fontsize=8, color="#333")
        ax.set_xticks(range(len(ks)), [etiquetas[k] for k in ks], fontsize=6.5)
        ax.set_title(tit, fontsize=9, color="#1f4e79")
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.tick_params(axis="y", labelsize=7, colors="#777")
        ax.grid(axis="y", color="#e5e5e5", linewidth=0.6)
        ax.set_axisbelow(True)
    fig.tight_layout()
    f = AQUI / "grafico.png"
    fig.savefig(f)
    return f


def onda():
    """Esquema: la P llega primero, la S después; el aviso es la diferencia."""
    fig, ax = plt.subplots(figsize=(8, 2.2), dpi=200)
    import numpy as np
    t = np.linspace(0, 60, 3000)
    rng = np.random.default_rng(3)
    y = 0.03 * rng.standard_normal(t.size)
    y += np.where(t > 15, 0.25 * np.exp(-(t - 15) / 8) * np.sin(2 * np.pi * 3 * (t - 15)), 0)
    y += np.where(t > 38, 1.0 * np.exp(-(t - 38) / 7) * np.sin(2 * np.pi * 1.2 * (t - 38)), 0)
    ax.plot(t, y, color="#555", linewidth=0.6)
    ax.axvline(15, color="#2f6fad", linewidth=1)
    ax.axvline(38, color="#c0392b", linewidth=1)
    ax.annotate("", xy=(38, 1.15), xytext=(19, 1.15), arrowprops=dict(arrowstyle="<->", color="#1f4e79"))
    ax.text(28.5, 1.22, "tiempo de aviso", ha="center", fontsize=8, color="#1f4e79")
    ax.text(15.3, -1.05, "llega la onda P\n(débil, rápida): se detecta", fontsize=7, color="#2f6fad")
    ax.text(38.3, -1.05, "llega la onda S\n(fuerte, lenta): se siente", fontsize=7, color="#c0392b")
    ax.axvspan(15, 19, color="#2f6fad", alpha=0.12)
    ax.text(17, 0.9, "análisis\n+ envío", fontsize=6, ha="center", color="#2f6fad")
    ax.set_ylim(-1.3, 1.45)
    ax.set_yticks([])
    ax.set_xlabel("segundos desde el sismo", fontsize=7)
    ax.tick_params(labelsize=7)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    f = AQUI / "onda.png"
    fig.savefig(f)
    return f


def pie(canvas, doc):
    canvas.saveState()
    canvas.setFont("Arial", 8)
    canvas.setFillColor(GRIS)
    canvas.drawString(2 * cm, 1.2 * cm, "SismoAlert · Revisión para la red del SGC · diciembre de 2026")
    canvas.drawRightString(letter[0] - 2 * cm, 1.2 * cm, f"Página {doc.page}")
    canvas.restoreState()


def main():
    h16, s16, sc16, sk16 = (T.get(f"{k}-16") for k in ("hoy", "sismometros", "sismometros-coh", "sismometros-clas"))
    c16 = T.get("completa-16")
    cc16 = T.get("completa-coh-16")
    ck16 = T.get("completa-clas-16")
    s = []
    # ---------------------------------------------------------------- portada y resumen
    s += [Spacer(1, 2.5 * cm), p("SismoAlert", TIT),
          p("Cómo preparamos el sistema de alerta de sismos para crecer de 11 a 180 estaciones, "
            "y qué ganamos con ello", SUB), Spacer(1, 0.6 * cm),
          p("Informe explicado para quien no conoce el tema · diciembre de 2026 (actualizado el 9 de diciembre con Bogotá)", SUB),
          Spacer(1, 1.5 * cm)]
    s += [p("En pocas palabras", H1),
          p("SismoAlert es un sistema que vigila sismómetros en tiempo real y avisa a Medellín unos "
            "segundos antes de que llegue la sacudida fuerte de un sismo. Hoy escucha 11 estaciones. "
            "El Servicio Geológico Colombiano (SGC) opera unas 180. Esta revisión respondió una pregunta "
            "práctica: <b>¿qué pasa si conectamos el sistema a toda la red del SGC, y qué hay que cambiar "
            "para que funcione bien?</b>"),
          p("Para responderla, repetimos 116 sismos reales ocurridos entre 2015 y 2026 con la señal "
            "archivada de las estaciones, pasándola por el mismo programa que funciona en vivo, como si "
            "los sismos estuvieran ocurriendo otra vez. Lo hicimos con la red de hoy y con la red del SGC."),
          ]
    resumen = [
        f"<b>Con la red del SGC el aviso en Medellín pasa de unos {h16['mmi2']['aviso']} s a unos "
        f"{s16['mmi2']['aviso']} s</b> (mediana, con el retraso actual de los datos), y se avisan más de los "
        f"sismos que se sintieron.",
        f"<b>Pero más estaciones traen más ruido.</b> Sin cambios, las detecciones de sismos que no existieron "
        f"pasaban de {h16['falsas']} a {s16['falsas']} con 113 sismómetros"
        + (f" y a {c16['falsas']} con las 184 estaciones." if c16 else "."),
        "<b>Agregamos dos filtros que lo resuelven:</b> una <i>prueba de coherencia</i> (un sismo real "
        "hace sonar a las estaciones cercanas; el ruido no) y un <i>clasificador</i> entrenado para "
        "distinguir, en cada estación, la señal de un sismo de la de un camión, una obra o el viento.",
        f"<b>Con ambos filtros y 113 sismómetros, las detecciones sin sismo bajan de {s16['falsas']} a "
        f"{sk16['falsas']}</b>, menos que las {h16['falsas']} de la red de hoy, sin perder sismos sentidos."
        if sk16 else "",
        f"<b>En Bogotá la ganancia es aún mayor:</b> con la red de hoy se avisan a tiempo {TB['hoy-16']['mmi2']['tp']} de "
        f"{TB['hoy-16']['mmi2']['tp'] + TB['hoy-16']['mmi2']['fn']} sismos sentidos; con 113 sismómetros y los dos filtros, "
        f"{TB['sismometros-clas-16']['mmi2']['tp']} de {TB['sismometros-clas-16']['mmi2']['tp'] + TB['sismometros-clas-16']['mmi2']['fn']}.",
        "Además: el sistema ya puede prever la intensidad en 29 ciudades, usar acelerógrafos y corregir "
        "su previsión con lo que van midiendo las estaciones durante el sismo.",
        "<b>Lo que no resuelve:</b> los sismos muy cercanos a Medellín (la sacudida llega antes que la "
        "alerta) y algunas alertas en sismos que al final se sintieron poco. Y el retraso con que llegan "
        "los datos importa tanto como el número de estaciones.",
    ]
    s += bullets([r for r in resumen if r])
    s.append(PageBreak())

    # ---------------------------------------------------------------- qué es una alerta
    s += [p("1. ¿Qué es una alerta temprana de sismos?", H1),
          p("Un sismo produce varias ondas. La primera en llegar, la <b>onda P</b>, viaja rápido pero "
            "sacude poco. Detrás viene la <b>onda S</b>, más lenta y mucho más fuerte: es la que se "
            "siente y la que hace daño. Una alerta temprana aprovecha esa diferencia: detecta la onda P "
            "en estaciones cercanas al sismo, calcula dónde fue y qué tan grande es, y avisa a las "
            "ciudades antes de que les llegue la onda S."),
          Image(str(onda()), width=16 * cm, height=4.4 * cm),
          p("Lo que se gana se llama <b>tiempo de aviso</b>: los segundos entre la alerta y la sacudida. "
            "Depende de tres cosas:"),
          *bullets(["<b>Qué tan lejos está el sismo.</b> Si está lejos, la onda S tarda más en llegar y hay "
                    "más tiempo. Si está muy cerca, la sacudida llega antes de que el sistema alcance a "
                    "decidir: es la llamada <i>zona ciega</i>.",
                    "<b>Qué tan cerca del sismo hay estaciones.</b> Mientras más estaciones haya, antes "
                    "alguna registra la onda P y antes se puede calcular el sismo.",
                    "<b>Cuánto tardan los datos en llegar.</b> Hoy los datos llegan con unos 16 segundos de "
                    "retraso, porque pasan por un servidor en Estados Unidos (EarthScope). Una conexión "
                    "directa al SGC podría bajarlo a unos 5 segundos."]),
          p("La sacudida se mide con la <b>intensidad</b> (escala MMI, de 1 a 10). En este informe, "
            "<i>sentido</i> significa intensidad 2 o más: lo nota la gente en reposo. Intensidad 3 se "
            "nota claramente dentro de las casas; de 5 en adelante puede haber daños menores."),
          ]
    s += [p("2. Cómo funciona SismoAlert", H1),
          p("Cada pocos segundos el sistema recibe la señal de sus estaciones y sigue estos pasos:"),
          tabla([["Paso", "Qué hace", "En palabras simples"],
                 ["Detección", "STA/LTA en cada estación", "Nota cuándo la señal de una estación sube "
                  "de golpe respecto a su ruido de fondo (un «disparo»)."],
                 ["Asociación", "Asociador bayesiano", "Decide qué disparos de distintas estaciones "
                  "pertenecen al mismo sismo y si ya hay suficientes para declararlo."],
                 ["Ubicación", "Búsqueda en una malla 3D", "Busca el punto y la hora que mejor explican a "
                  "qué hora le llegó la onda a cada estación."],
                 ["Magnitud", "Amplitud de los primeros segundos", "Estima el tamaño del sismo por qué "
                  "tan fuerte llegó la onda, corregido por la distancia."],
                 ["Previsión", "Ecuación de intensidad", "Con la magnitud y la distancia calcula la "
                  "intensidad esperada en Medellín y la probabilidad de que se sienta."],
                 ["Alerta", "Umbral de probabilidad", "Si la probabilidad de sentirlo supera el 30 %, "
                  "avisa (página web, Telegram, parlante)."]],
                [2.6, 4.2, 9.7]),
          Spacer(1, 6)]
    s.append(PageBreak())

    # ---------------------------------------------------------------- la pregunta y el método
    s += [p("3. La pregunta de esta revisión", H1),
          p("Hoy SismoAlert escucha 11 estaciones que llegan por EarthScope: 9 del SGC y 2 de Ecuador. "
            "La red completa del SGC tiene unas 180 estaciones en todo el país: 113 sismómetros, que "
            "miden movimientos muy pequeños, y 71 acelerógrafos, que miden sobre todo movimientos fuertes "
            "y muchos están dentro de ciudades. El objetivo es conectarse a toda esa red. Antes de "
            "hacerlo queríamos saber si el programa está listo, qué se gana y qué puede salir mal."),
          p("4. Cómo lo medimos: repetir sismos reales", H1),
          p("El SGC guarda la señal de sus estaciones. Tomamos <b>116 sismos reales</b> de 2015 a 2026:"),
          *bullets(["los <b>20</b> que de verdad se sintieron en Medellín (intensidad 2 o más medida por la "
                    "estación HEL, en Medellín);",
                    "<b>75</b> que estuvieron cerca de sentirse, que son los más difíciles de decidir;",
                    "<b>21</b> escogidos al azar entre los demás."]),
          p("Para cada sismo descargamos la señal de todas las estaciones que estaban funcionando y la "
            "pasamos, segundo a segundo, por <b>el mismo programa que corre en vivo</b>. Así vemos qué "
            "habría hecho el sistema: cuándo detectó, dónde ubicó, qué magnitud calculó y si alertó a "
            "Medellín. Luego comparamos con lo que pasó de verdad: dónde fue el sismo según el catálogo y "
            "qué intensidad midió HEL."),
          p("Medimos cuatro cosas:"),
          tabla([["Medida", "Qué significa", "¿Mejor si…?"],
                 ["Sentidos avisados", "Sismos que se sintieron en Medellín y para los que hubo alerta.", "más alto"],
                 ["Sentidos sin aviso", "Se sintieron y la alerta no llegó, o llegó después de la sacudida.", "más bajo"],
                 ["Alertas en sismos no sentidos", "Alertas para sismos que en Medellín casi no se notaron.", "más bajo"],
                 ["Detecciones sin sismo", "El sistema declaró un sismo que no existió (casi siempre ruido "
                  "de varias estaciones que coincidió por azar).", "más bajo"],
                 ["Aviso mediano", "Segundos entre la alerta y el momento en que Medellín empezó a sentir "
                  "(la mitad de los casos tuvo más, la mitad menos).", "más alto"]],
                [3.8, 10.2, 2.5]),
          Spacer(1, 4),
          p("Los resultados se calcularon con dos retrasos de los datos: <b>16 s</b> (el de hoy, por "
            "EarthScope) y <b>5 s</b> (lo que podría lograr una conexión directa al SGC).", NOTA)]
    s.append(PageBreak())

    # ---------------------------------------------------------------- el problema
    s += [p("5. Lo que encontramos: más estaciones, más ruido", H1),
          p("El primer repaso con la red del SGC trajo una buena noticia y una mala."),
          p(f"<b>La buena:</b> con 113 sismómetros el aviso mediano en Medellín pasa de {h16['mmi2']['aviso']} s "
            f"a {s16['mmi2']['aviso']} s, y se avisan {s16['mmi2']['tp']} sismos sentidos (o casi) "
            f"en vez de {h16['mmi2']['tp']}. Con más estaciones, alguna está casi siempre cerca del sismo, "
            "así que se detecta y se calcula antes."),
          p(f"<b>La mala:</b> las detecciones de sismos que no existieron pasaron de {h16['falsas']} a "
            f"{s16['falsas']}" + (f", y a {c16['falsas']} al sumar los acelerógrafos." if c16 else ".") +
            " Cada estación «dispara» decenas o cientos de veces al día por ruido: tráfico, obras, viento, "
            "lluvia. Con 11 estaciones, que el ruido de tres coincida en el tiempo es raro. Con 180 pasa "
            "todo el tiempo, y el programa lo confundía con un sismo. Las estaciones de esas falsas "
            "detecciones estaban, en mediana, a <b>900 km</b> unas de otras: imposible para un sismo "
            "pequeño de verdad."),
          p("Ese ruido no solo produce falsas detecciones: a veces se «come» los primeros disparos de un "
            "sismo real, que entonces se ubica mal durante los primeros segundos. Los acelerógrafos "
            "urbanos (en Manizales, Armenia, Popayán…) eran los que más ruido aportaban."),
          p("6. Lo que cambiamos", H1)]
    cambios = [
        ("Inventario automático de estaciones",
         "Antes las estaciones estaban escritas a mano dentro del programa. Ahora hay un inventario "
         "(<i>red.json</i>) que se actualiza solo con el SGC y con lo que transmite cada servidor. Las "
         "estaciones nuevas entran «en prueba»: se escuchan y se mide su comportamiento (cuánto ruido "
         "tienen, cuánto se retrasan, cuántas veces callan en un sismo) antes de usarlas para alertar. "
         "Pasar a la red del SGC queda como un cambio de configuración, no de programa."),
        ("Prueba de coherencia",
         "Cuando el programa cree haber encontrado un sismo, revisa las estaciones que están entre "
         "el supuesto epicentro y las que dispararon: si el sismo fuera real, esas estaciones también "
         "habrían tenido que registrarlo. Si más de la mitad se quedaron calladas (aunque estaban "
         "funcionando), no lo declara. Con 11 estaciones casi nunca hay a quién preguntar; con 180, "
         "casi siempre."),
        ("Clasificador sismo o ruido",
         "Siguiendo un método publicado (Meier y otros, 2019), entrenamos un programa de aprendizaje "
         "automático con 7.400 disparos de los repasos (4.300 de sismos y 3.100 de ruido). A los "
         "3 segundos de cada disparo mira cómo subió la señal en distintas frecuencias y decide si "
         "parece sismo. Comprobado con sismos que no vio al aprender, conserva el 93 % de los disparos "
         "de sismos y descarta el 89 % de los de ruido. Si dice «ruido», ese disparo no cuenta."),
        ("Acelerógrafos",
         "El programa ahora entiende la señal de los acelerógrafos (que miden aceleración y no "
         "velocidad). Lo verificamos con 31 casos en sitios del SGC que tienen los dos instrumentos: "
         "miden lo mismo (razón mediana 1,0). En sismos fuertes y cercanos el acelerógrafo resultó "
         "más confiable, porque el sismómetro se satura."),
        ("Previsión para 29 ciudades",
         "Además de Medellín, el sistema calcula para 29 ciudades la intensidad prevista, la "
         "probabilidad de sentirlo y cuándo les llega la sacudida. Bogotá, Manizales, Pereira y "
         "Armenia usan una ecuación ajustada con lo que han medido sus propias estaciones durante "
         "años. Por ahora se muestra en la página pero no envía avisos («modo prueba»)."),
        ("Corrección con lo medido",
         "Durante un sismo, las estaciones que ya sintieron la sacudida dicen si la previsión se está "
         "quedando corta o se está pasando, y esa diferencia corrige la previsión para las ciudades a "
         "las que aún no ha llegado (De Matteis y Convertito, 2015). Queda registrada en cada "
         "detección; se activará cuando la evaluemos con todos los sismos."),
    ]
    for t, d in cambios:
        s.append(KeepTogether([p(t, H2), p(d)]))
    s.append(PageBreak())

    # ---------------------------------------------------------------- resultados
    s += [p("7. Resultados", H1),
          p("La tabla resume, para Medellín y con el retraso actual de los datos (16 s), qué habría "
            "hecho cada versión en los 116 sismos. Las filas resaltadas son las versiones con los dos "
            "filtros.")]
    filas = [["Red", "Filtros", "Detecciones sin sismo", "Sentidos avisados*", "Sentidos sin aviso",
              "Alertas en no sentidos", "Aviso mediano"]]
    res = []
    for i, (k, red_, filt) in enumerate(VERS, start=1):
        d = T[f"{k}-16"]
        filas.append([red_, filt, d["falsas"], d["mmi2"]["tp"], d["mmi2"]["fn"], d["mmi2"]["fp"],
                      f"{d['mmi2']['aviso']} s"])
        if "clas" in k:
            res.append(i)
    s += [tabla(filas, [3.5, 3.0, 2.4, 1.9, 1.7, 1.9, 1.9], resaltar=res), Spacer(1, 4),
          p("* Alerta para sismos que alcanzaron intensidad 2 en Medellín, o casi (se acepta un margen de "
            "media unidad, como en la literatura; por eso el total cambia un poco entre filas). "
            "«Sentidos sin aviso» incluye los casos en que la alerta llegó después de la sacudida. "
            "<b>Corrección (9-dic):</b> la versión del 8 de diciembre decía 262 detecciones sin sismo para los 113 "
            "sismómetros sin filtros; esa fila se había evaluado sin cargar la red completa y la cifra correcta es "
            f"{T['sismometros-16']['falsas']}. Además, un sismo (11-abr-2016) estaba repetido en la lista; ahora "
            "cuenta una sola vez. Ninguna conclusión cambia.", NOTA),
          Image(str(grafico()), width=17 * cm, height=6.1 * cm)]
    # 5 s
    filas5 = [["Red", "Filtros", "Sentidos avisados", "Sentidos sin aviso", "Alertas en no sentidos",
               "Aviso mediano"]]
    for k, red_, filt in VERS:
        if f"{k}-5" in T:
            d = T[f"{k}-5"]
            filas5.append([red_, filt, d["mmi2"]["tp"], d["mmi2"]["fn"], d["mmi2"]["fp"], f"{d['mmi2']['aviso']} s"])
    s += [p("Con conexión directa al SGC (retraso de 5 s)", H2),
          tabla(filas5, [4.4, 3.6, 2.2, 2.2, 2.4, 2.2]), Spacer(1, 6)]

    s += [p("Cómo leer estos números", H2),
          *bullets([
              f"<b>Los filtros hacen viable la red grande.</b> Con 113 sismómetros, la coherencia reduce las "
              f"detecciones sin sismo de {s16['falsas']} a {sc16['falsas']}, y el clasificador las lleva a "
              f"{sk16['falsas']}: menos que las {h16['falsas']} de la red de hoy." if sk16 and sc16 else "",
              (f"Con las 184 estaciones bajan de {c16['falsas']} a {cc16['falsas']} con coherencia"
               + (f" y a {ck16['falsas']} con el clasificador." if ck16 else ".")) if c16 and cc16 else "",
              f"<b>No se pierden sismos sentidos por filtrar.</b> Con 113 sismómetros y los dos filtros se "
              f"avisan {sk16['mmi2']['tp']} y quedan sin aviso {sk16['mmi2']['fn']}, frente a "
              f"{s16['mmi2']['tp']} y {s16['mmi2']['fn']} sin filtros. Al quitar el ruido, los disparos "
              f"del sismo real ya no se mezclan con él." if sk16 else "",
              f"<b>El aviso baja algo con el clasificador</b> ({s16['mmi2']['aviso']} s → "
              f"{sk16['mmi2']['aviso']} s de mediana) porque necesita 3 segundos de señal para opinar y "
              f"entran a la cuenta sismos cercanos que antes no se avisaban, que dan poco tiempo. Sigue "
              f"siendo el doble de lo que da la red de hoy ({h16['mmi2']['aviso']} s)." if sk16 else "",
              (f"<b>Los acelerógrafos solo valen la pena con los filtros.</b> Sin ellos, la red de 184 "
               f"estaciones da más ruido ({c16['falsas']}) y menos aviso ({c16['mmi2']['aviso']} s) que la de "
               f"113 sismómetros. Con los dos filtros queda en {ck16['falsas']} detecciones sin sismo y "
               f"{ck16['mmi2']['aviso']} s de aviso, parecido a los sismómetros ({sk16['falsas']} y "
               f"{sk16['mmi2']['aviso']} s), pero sin ventaja clara para Medellín. Recomendación: activar "
               f"primero los sismómetros y sumar los acelerógrafos después, sobre todo para medir la "
               f"sacudida fuerte.") if ck16 and sk16 else "",
              "<b>Las alertas en sismos no sentidos no bajan</b> (siguen entre 10 y 20). No vienen del "
              "ruido sino de la previsión de intensidad: son sismos reales que la ecuación esperaba "
              "sentir un poco más fuerte. Para eso sirve la corrección con lo medido y la elección del "
              "umbral, que son los siguientes pasos.",
          ]),
          ]

    # ---------------------------------------------------------------- Bogotá
    VB = [("hoy", "Red de hoy (11 estaciones)", "—"), ("sismometros", "SGC, 113 sismómetros", "ninguna"),
          ("sismometros-clas", "SGC, 113 sismómetros", "coherencia + clasificador"),
          ("completa-clas", "SGC completa, 184 estaciones", "coherencia + clasificador")]
    bh, bs, bk, bc = (TB[f"{k}-16"] for k, _, _ in VB)
    bk5 = TB["sismometros-clas-5"]
    s += [PageBreak(), p("8. Bogotá", H1),
          p(f"Repetimos la misma evaluación para Bogotá con <b>{TB['sismos']} sismos de 2017 a 2026</b>. Qué se "
            f"sintió en la ciudad lo dice la estación BOG del SGC, en Bogotá: {TB['sentidos']['2']} sismos llegaron "
            f"a intensidad 2, {TB['sentidos']['3']} a intensidad 3 y {TB['sentidos']['4']} a 4 o más. La estación BOG "
            "no se usa para detectar, solo para saber qué se sintió. Bogotá se siente mucho más que Medellín en estos "
            "registros: tiene cerca el piedemonte llanero (Paratebueno 2025, El Calvario 2023, Mesetas 2019), una "
            "de las zonas más activas del país.")]
    filasb = [["Red", "Filtros", "Detecciones sin sismo", "Sentidos avisados*", "Sentidos sin aviso",
               "Alertas en no sentidos", "Aviso mediano"]]
    for k, red_, filt in VB:
        d = TB[f"{k}-16"]
        filasb.append([red_, filt, d["falsas"], d["mmi2"]["tp"], d["mmi2"]["fn"], d["mmi2"]["fp"], f"{d['mmi2']['aviso']} s"])
    s += [tabla(filasb, [3.5, 3.0, 2.4, 1.9, 1.7, 1.9, 1.9], resaltar=[3, 4]), Spacer(1, 4),
          p("* Con el retraso actual de los datos (16 s). Mismo criterio que para Medellín.", NOTA),
          Image(str(FIGURAS / "bog_barras.png"), width=17 * cm, height=5.9 * cm)]
    filasb5 = [["Red", "Filtros", "Sentidos avisados", "Sentidos sin aviso", "Alertas en no sentidos", "Aviso mediano"]]
    for k, red_, filt in VB:
        d = TB[f"{k}-5"]
        filasb5.append([red_, filt, d["mmi2"]["tp"], d["mmi2"]["fn"], d["mmi2"]["fp"], f"{d['mmi2']['aviso']} s"])
    s += [p("Con conexión directa al SGC (retraso de 5 s)", H2), tabla(filasb5, [4.4, 3.6, 2.2, 2.2, 2.4, 2.2]),
          Spacer(1, 6), p("Lo que muestra Bogotá", H2),
          *bullets([
              f"<b>Con la red de hoy casi no hay aviso.</b> Solo {bh['mmi2']['tp']} de los "
              f"{bh['mmi2']['tp'] + bh['mmi2']['fn']} sismos sentidos tienen alerta a tiempo: las 11 estaciones de hoy "
              "están lejos de Bogotá: en 26 de los 40 sin aviso la alerta llegó, pero después de la sacudida.",
              f"<b>Con 113 sismómetros y los dos filtros se avisan {bk['mmi2']['tp']} de "
              f"{bk['mmi2']['tp'] + bk['mmi2']['fn']}</b>, con {bk['mmi2']['aviso']} s de aviso mediano. Es el mayor "
              "cambio de toda la revisión.",
              f"<b>Los filtros funcionan igual que en Medellín:</b> las detecciones sin sismo bajan de "
              f"{bs['falsas']} a {bk['falsas']}, casi las mismas que hoy ({bh['falsas']}), sin perder sismos sentidos.",
              f"<b>Los acelerógrafos tampoco ayudan aquí:</b> con 184 estaciones se avisan {bc['mmi2']['tp']} "
              f"con {bc['mmi2']['aviso']} s, igual que con los sismómetros, y las detecciones sin sismo suben a {bc['falsas']}.",
              f"<b>La conexión directa vale mucho:</b> con 5 s de retraso y 113 sismómetros se avisan "
              f"{bk5['mmi2']['tp']} sismos con {bk5['mmi2']['aviso']} s de aviso mediano.",
              "<b>Conclusión:</b> la receta para Medellín (sismómetros del SGC con coherencia y clasificador, y "
              "conexión directa) sirve también para Bogotá, y allí la ganancia es mucho mayor.",
          ]),
          p("Las alertas para Bogotá usan la misma regla que para Medellín, con la ecuación de intensidad ajustada "
            "con lo que ha medido BOG durante años. Los repasos de Medellín y Bogotá no tienen los mismos sismos: "
            "hay que comparar las tendencias, no las cifras exactas.", NOTA)]

    s += [p("9. Un ejemplo: el sismo de magnitud 7,4 del 10 de agosto de 2026", H1),
          p("Ocurrió bajo el Chocó, a 116 km de profundidad, y se sintió en buena parte del país. "
            "Así habría avisado el sistema a algunas ciudades, en segundos antes de la sacudida fuerte "
            "(negativo: la alerta llega después):"),
          tabla([["Ciudad", "Red de hoy (16 s de retraso)", "SGC (16 s de retraso)", "SGC con conexión directa (5 s)"],
                 ["Quibdó", "−35", "−3", "+8"], ["Pereira", "−32", "−4", "+7"],
                 ["Manizales", "−30", "−1", "+10"], ["Armenia", "−29", "−1", "+10"],
                 ["Ibagué", "−21", "+7", "+18"], ["Cali", "−14", "+13", "+24"],
                 ["Bogotá", "0", "+31", "+42"], ["Villavicencio", "+14", "+44", "+55"]],
                [3.2, 4.4, 4.0, 4.9]),
          Spacer(1, 4),
          p("Con la red de hoy, la única estación cerca era la de Medellín; las demás ciudades tuvieron "
            "que esperar a una segunda estación (52 s) para conocer la magnitud. Con la red del SGC, a "
            "los 18 s ya había 80 estaciones con el sismo, la magnitud (7,3) y el epicentro con un error "
            "de 12 km. Para las ciudades a 100–150 km (Eje Cafetero, Quibdó) solo hay aviso con la "
            "conexión directa: <b>el retraso de los datos importa tanto como el número de estaciones.</b>"),
          p("La corrección con lo medido también se probó aquí: el sistema preveía intensidad 4,6 en "
            "Medellín y HEL midió 3,9. A los 44 s, con 9 a 16 estaciones que ya habían sentido el sismo, "
            "la previsión bajó a 3,5–3,8. Con la red de hoy, la corrección habría llegado a los 102 s, "
            "demasiado tarde.", N)]

    s += [p("10. Lo que todavía no está resuelto", H1),
          *bullets([
              "<b>La zona ciega.</b> Para sismos a menos de unos 40 km de Medellín la sacudida llega antes "
              "de cualquier alerta posible. Ninguna red lo evita; solo se reduce con detección en el "
              "propio sitio (los primeros segundos de la onda P en HEL), que ya está incluida.",
              "<b>Alertas en sismos poco sentidos.</b> Siguen siendo de 10 a 20 en estos 116 casos en Medellín y menos de 10 en Bogotá. Hay que "
              "evaluar la corrección con lo medido y elegir el umbral con un criterio de costos "
              "(Minson y otros, 2019): cuánto «cuesta» una alerta de más frente a un aviso perdido.",
              "<b>Los datos de entrenamiento no son perfectos.</b> Algunos disparos marcados como ruido "
              "pueden ser sismos pequeños que el catálogo usado (el del USGS) no registra. El catálogo "
              "completo del SGC hoy bloquea las consultas del sistema.",
              "<b>Es una evaluación con 116 sismos en Medellín y 133 en Bogotá.</b> Cada cifra puede moverse unos pocos casos. Las "
              "tendencias (menos ruido con los filtros, más aviso con la red del SGC) son claras; los "
              "segundos exactos, menos.",
              "<b>Solo Medellín y Bogotá están evaluadas</b>: son las ciudades con una estación del SGC que mide la intensidad desde hace años (HEL y BOG). Las otras 27 ciudades todavía no.",
              "<b>Nada de esto está en producción aún.</b> Todo está en una rama de prueba "
              "(«red-escalable»). El sistema en vivo sigue igual hasta que se decida activarlo.",
          ]),
          p("11. Próximos pasos", H1),
          *bullets([
              "Evaluar la corrección con lo medido y elegir el umbral de alerta con los sismos repasados.",
              "Evaluar las otras 27 ciudades con el mismo repaso (Medellín y Bogotá ya están).",
              "Poner el clasificador y la coherencia en el sistema en vivo, primero en modo de prueba "
              "(solo registran), para ver cómo se comportan con la señal de cada día.",
              "Pedir al SGC acceso directo en tiempo real a sus estaciones: es lo que más aviso daría.",
          ]),
          p("Glosario", H1),
          tabla([["Término", "Significado"],
                 ["Onda P / onda S", "Las dos primeras ondas de un sismo. La P llega primero y sacude poco; "
                  "la S llega después y es la que se siente."],
                 ["Sismómetro", "Instrumento muy sensible que mide la velocidad del suelo; ve sismos lejanos "
                  "y pequeños pero puede saturarse con los fuertes y cercanos."],
                 ["Acelerógrafo", "Instrumento que mide la aceleración del suelo; menos sensible, no se satura."],
                 ["Disparo", "Momento en que la señal de una estación sube de golpe; puede ser un sismo o ruido."],
                 ["Detección", "Cuando el sistema concluye que varios disparos son un mismo sismo."],
                 ["Intensidad (MMI)", "Qué tan fuerte se siente en un lugar (1 a 10). 2: lo nota gente en reposo."],
                 ["Retraso de los datos", "Tiempo entre que la estación registra y el sistema recibe la señal."],
                 ["HEL", "La estación del SGC en Medellín, con la que se mide qué se sintió en la ciudad."],
                 ["Repaso", "Pasar la señal archivada de un sismo real por el programa, como si ocurriera de nuevo."]],
                [3.6, 12.9])]

    s = [x for x in s if x is not None]
    doc = SimpleDocTemplate(str(SALIDA), pagesize=letter, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=2 * cm, title="SismoAlert: revisión para la red del SGC",
                            author="SismoAlert")
    doc.build(s, onFirstPage=pie, onLaterPages=pie)
    print("->", SALIDA)


if __name__ == "__main__":
    main()
