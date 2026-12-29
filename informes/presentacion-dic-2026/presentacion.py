"""Presentación (PDF 16:9) de todo el trabajo en SismoAlert, de octubre a diciembre de 2026.
Uso: python -X utf8 presentacion.py [salida.pdf]"""
import statistics
import sys
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

import graficos as g

AQUI = Path(__file__).parent
SALIDA = Path(sys.argv[1]) if len(sys.argv) > 1 else AQUI / "SismoAlert_presentacion.pdf"
W, H = 960, 540

pdfmetrics.registerFont(TTFont("Arial", "C:/Windows/Fonts/arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-B", "C:/Windows/Fonts/arialbd.ttf"))
pdfmetrics.registerFont(TTFont("Arial-I", "C:/Windows/Fonts/ariali.ttf"))
pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-B", italic="Arial-I", boldItalic="Arial-B")

TINTA, TINTA2, AZUL, FONDO = colors.HexColor("#191919"), colors.HexColor("#666666"), colors.HexColor("#1b64be"), colors.HexColor("#f3f7fc")
TXT = ParagraphStyle("t", fontName="Arial", fontSize=14, leading=19, textColor=TINTA, spaceAfter=8)
BUL = ParagraphStyle("b", parent=TXT, fontSize=13, leading=16.5, spaceAfter=4, leftIndent=14, bulletIndent=0)
NOTA = ParagraphStyle("n", fontName="Arial", fontSize=9.5, leading=12, textColor=TINTA2)
CEL = ParagraphStyle("c", fontName="Arial", fontSize=8.6, leading=10.4, textColor=TINTA)
CELB = ParagraphStyle("cb", parent=CEL, fontName="Arial-B")


def num(x, d=0):
    return f"{x:.{d}f}".replace(".", ",")


class Deck:
    def __init__(self, f):
        self.c = canvas.Canvas(str(f), pagesize=(W, H))
        self.c.setTitle("SismoAlert: lo que hemos hecho (oct–dic 2026)")
        self.c.setAuthor("SismoAlert")
        self.n = 0

    def _pie(self, fuente):
        c = self.c
        c.setFont("Arial", 8.5)
        c.setFillColor(TINTA2)
        c.drawString(36, 18, "SismoAlert · lo que hemos hecho · diciembre de 2026")
        c.drawRightString(W - 36, 18, str(self.n))
        if fuente:
            p = Paragraph(f"Fuente: {fuente}", NOTA)
            _, h = p.wrap(W - 140, 40)
            p.drawOn(c, 36, 32)

    def _encabezado(self, titulo, seccion):
        c = self.c
        if seccion:
            c.setFont("Arial-B", 10.5)
            c.setFillColor(AZUL)
            c.drawString(36, H - 40, seccion.upper())
        c.setFont("Arial-B", 25)
        c.setFillColor(TINTA)
        c.drawString(36, H - 72, titulo)

    def _texto(self, items, x, y, w, h, estilo=None):
        """Dibuja párrafos (str) o viñetas (('•', str)) de arriba hacia abajo."""
        yy = y + h
        for it in items:
            if isinstance(it, tuple):
                p = Paragraph(it[1], BUL, bulletText="•")
            else:
                p = Paragraph(it, estilo or TXT)
            _, ph = p.wrap(w, h)
            yy -= ph
            p.drawOn(self.c, x, yy)
            yy -= (estilo or TXT).spaceAfter

    def _imagen(self, f, x, y, w, h):
        iw, ih = PILImage.open(f).size
        s = min(w / iw, h / ih)
        dw, dh = iw * s, ih * s
        self.c.drawImage(str(f), x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)

    def portada(self, titulo, sub, linea):
        self.n += 1
        c = self.c
        c.setFillColor(colors.HexColor("#0f4a96"))
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Arial-B", 46)
        c.drawString(60, 300, titulo)
        c.setFont("Arial", 22)
        c.drawString(60, 258, sub)
        c.setFont("Arial", 14)
        c.setFillColor(colors.HexColor("#cce3fd"))
        c.drawString(60, 90, linea)
        c.showPage()

    def separador(self, numero, titulo, sub):
        self.n += 1
        c = self.c
        c.setFillColor(FONDO)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillColor(AZUL)
        c.setFont("Arial-B", 70)
        c.drawString(60, 270, numero)
        c.setFillColor(TINTA)
        c.setFont("Arial-B", 34)
        c.drawString(60, 215, titulo)
        c.setFont("Arial", 17)
        c.setFillColor(TINTA2)
        self._texto([sub], 60, 110, 760, 90, ParagraphStyle("s", parent=TXT, fontSize=17, leading=23, textColor=TINTA2))
        c.showPage()

    def grafico(self, titulo, img, seccion="", puntos=None, fuente="", lado=0):
        """Gráfico a todo lo ancho (puntos debajo) o con columna de texto a la derecha (lado>0 y puntos)."""
        self.n += 1
        self._encabezado(titulo, seccion)
        arriba, abajo = H - 90, 52 if fuente else 34
        if puntos and lado:
            wt = W * lado
            self._imagen(img, 30, abajo, W - wt - 60, arriba - abajo)
            self.c.setFillColor(FONDO)
            self.c.roundRect(W - wt - 18, abajo + 6, wt - 14, arriba - abajo - 12, 8, stroke=0, fill=1)
            self._texto([("•", p) for p in puntos], W - wt - 4, abajo + 16, wt - 42, arriba - abajo - 40)
        elif puntos:
            ht = 6 + sum(Paragraph(p, BUL, bulletText="•").wrap(W - 90, H)[1] + BUL.spaceAfter for p in puntos)
            self._imagen(img, 30, abajo + ht + 4, W - 60, arriba - abajo - ht - 4)
            self._texto([("•", p) for p in puntos], 44, abajo, W - 90, ht)
        else:
            self._imagen(img, 30, abajo, W - 60, arriba - abajo)
        self._pie(fuente)
        self.c.showPage()

    def texto(self, titulo, items, seccion="", fuente=""):
        self.n += 1
        self._encabezado(titulo, seccion)
        self._texto(items, 44, 60, W - 100, H - 170)
        self._pie(fuente)
        self.c.showPage()

    def tabla(self, titulo, filas, anchos, seccion="", fuente="", nota="", resaltar=()):
        self.n += 1
        self._encabezado(titulo, seccion)
        data = [[Paragraph(str(x), CELB if i == 0 else CEL) for x in f] for i, f in enumerate(filas)]
        t = Table(data, colWidths=anchos, repeatRows=1)
        st = [("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#c2c2c2")),
              ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#e7e7e7")),
              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 1.6),
              ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]
        for r in resaltar:
            st.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#eaf3fe")))
        t.setStyle(TableStyle(st))
        _, th = t.wrap(W - 72, H)
        t.drawOn(self.c, 36, H - 92 - th)
        if nota:
            pn = Paragraph(nota, NOTA)
            _, nh = pn.wrap(W - 72, 80)
            pn.drawOn(self.c, 36, H - 100 - th - nh)
        self._pie(fuente)
        self.c.showPage()

    def guardar(self):
        self.c.save()


# =================================================================== datos de las ciudades
def ciudad(prefijo, confs):
    C = g.cargar_ciudad(prefijo, confs)
    R16 = {k: g.resumen_ciudad(C, k, 16) for k, _ in confs if k in C["redes"]}
    R5 = {k: g.resumen_ciudad(C, k, 5) for k, _ in confs if k in C["redes"]}
    return C, R16, R5


def filas_sentidos(C, mmi_min, ks):
    """Tabla de sismos sentidos: fecha, M, prof., distancia, MMI, y resultado con cada red."""
    sis = sorted([s for s in C["sismos"] if (s["mmi"] or 0) >= mmi_min], key=lambda s: s["t"])
    out = []
    for s in sis:
        fila = [s["t"][:10], num(s["mag"], 1), f"{s['prof']:.0f}" if s.get("prof") is not None else "—",
                f"{s['dist_km']:.0f}", num(s["mmi"], 1)]
        for k in ks:
            c = C["redes"][k]["por_sismo"].get(s["id"], {}).get("c2_16")
            if c and c[0] == "TP":
                fila.append(f"<font color='#006c10'><b>+{c[1]:.0f} s</b></font>")
            elif c and c[0] == "FN":
                fila.append("<font color='#dc3c3d'>tarde</font>" if c[2] else "<font color='#dc3c3d'>sin alerta</font>")
            else:
                fila.append("<font color='#666666'>sin alerta*</font>")
        out.append(fila)
    return out


def main():
    CM, RM, RM5 = ciudad("red-completa", g.CONF_MED)
    CB, RB, RB5 = ciudad("bogota", g.CONF_BOG)
    nM, nB = len(CM["sismos"]), len(CB["sismos"])
    sentM = sum(1 for s in CM["sismos"] if (s["mmi"] or 0) >= 2)
    sentB = sum(1 for s in CB["sismos"] if (s["mmi"] or 0) >= 2)
    sentB3 = sum(1 for s in CB["sismos"] if (s["mmi"] or 0) >= 3)

    d = Deck(SALIDA)
    d.portada("SismoAlert", "Lo que hemos hecho: de 11 estaciones a la red del SGC",
              "Octubre a diciembre de 2026 · alerta temprana de sismos para Medellín, Bogotá y otras ciudades")

    # ------------------------------------------------------------ contexto
    d.grafico("La idea: avisar en la ventana entre la onda P y la S", g.onda(), "Contexto", [
        "Una estación cerca del epicentro registra la onda P; el sistema calcula y avisa antes de que la S llegue a la ciudad.",
        "El aviso depende de tres cosas: <b>qué tan cerca hay una estación</b>, <b>qué tan rápido llegan los datos</b> y <b>qué tan bien se estima el sismo</b>.",
        "Todo lo que sigue ataca una de las tres."])
    d.grafico("Doce pasos en siete semanas", g.linea_tiempo(), "Contexto", [
        "<b>Fase 1 (oct):</b> ideas del sistema japonés: asociador, magnitud, ubicación, evaluación.",
        "<b>Fase 2 (nov):</b> modelos de intensidad y un modelo sintético de qué daría la red del SGC.",
        "<b>Fase 3 (dic):</b> repaso con la señal real de toda la red, filtros contra el ruido y otras ciudades."],
        fuente="ramas Japon, modelos-medellin, SismoAlertMODEL, sismos-lejanos, cruce-catalogos, red-escalable del repositorio SismoAlert")

    # ------------------------------------------------------------ fase 1
    d.separador("1", "Aprender del sistema de Japón", "Asociador bayesiano, magnitud preliminar, ubicación con "
                "estaciones calladas y una evaluación honesta por sitio (Meier, 2017).")
    d.grafico("Asociador bayesiano: 37 % menos detecciones falsas", g.asociador(), "Fase 1 · 21-oct", [
        "Decide qué disparos son del mismo sismo comparando con las ondas esperadas, no con una ventana de 120 s.",
        "Pierde muy pocos sismos reales: 411 → 396 detectados (−4 %).",
        "Las «alta» en que HEL había disparado por otra cosa bajan de 33 a 9."],
        fuente="registro de la VM, 25-sep a 21-oct de 2026 (1.033 detecciones, 3.000 disparos), contra SGC, USGS y EMSC")
    d.grafico("Magnitud preliminar en los primeros segundos", g.magnitud(), "Fase 1 · 22-oct", [
        "Calibrada con 1.633 sismos del USGS y 978 pequeños del SGC; validada con el 25 % más reciente: desviación 0,35 a los 30 s, 85 % dentro de ±0,5.",
        "Con la ubicación del sistema el error crece (M ≥ 5: −1,0): <b>mejorar la ubicación mejora la magnitud</b>.",
        "El desplazamiento en 0,2–5 Hz (como la JMA) evita que los sismos grandes se saturen."],
        fuente="JAPON.md · tools/calibrar_magnitud.py")
    d.grafico("Ubicación: de cientos de kilómetros a decenas", g.ubicacion(), "Fase 1 · 26-oct y 30-nov", [
        "Cada estación tiene ahora su propia probabilidad de «quedarse callada» en un sismo real (OCA: 62 %).",
        "Para sismos lejanos se usan 29 estaciones de las Américas: el M6,8 de Chiapas dejó de ubicarse en Nicaragua."],
        fuente="registro de la VM (sep–oct) · LEJANOS.md")
    d.grafico("Evaluar por sitio: ¿sirvió la alerta en Medellín?", g.maneras(), "Fase 1 · 23-oct", [
        "Lote histórico de 113 sismos (2015–2026) repasado con la señal archivada del SGC; 15 s de latencia, umbral MMI 2 en HEL.",
        "Para Medellín, <b>detectar ya es casi tan rápido como con una red ideal</b>; lo que falta es conocer bien el sismo.",
        "Decidir con la magnitud del sistema baja las alertas en no sentidos de 75 a 32 sin perder aciertos."],
        fuente="evaluacion/ (métricas de Meier, 2017) · JAPON.md")
    d.grafico("El retraso de los datos se come el aviso", g.latencia(), "Fase 1 · 23-oct", [
        "HEL tarda 16,5 s en llegar: 4 s en llenar el paquete y ~12 s entre el SGC y EarthScope.",
        "Las estaciones de Ecuador llegan en 5 s: el problema no es la distancia sino el camino de los datos.",
        "No se arregla con programa: hace falta <b>conexión directa con el SGC</b>."],
        fuente="RED.md, registro del M920x 24-oct a 6-dic de 2026 (mediana por paquete)")

    # ------------------------------------------------------------ fase 2
    d.separador("2", "Modelos: intensidad y la red que podríamos tener", "La intensidad calibrada con lo que mide "
                "HEL, la regla de alerta, y un modelo sintético de qué aviso daría la red del SGC.")
    d.grafico("Regla de alerta: menos de la mitad de las falsas", g.regla(), "Fase 2 · 12-nov", [
        "Intensidad en Medellín ajustada con 1.363 sismos medidos en HEL: la ecuación general se pasaba ~0,6 en los sismos someros.",
        "Alertar con probabilidad ≥ 0,30 de MMI 2, sin sumar un margen a la magnitud: <b>59 → 26 alertas en no sentidos</b>, mismos 18 de 19 sentidos avisados y el mismo aviso."],
        fuente="lote histórico repasado con señal (114 sismos 2015–2026, 19 sentidos en HEL) · tools/umbral_repaso.py")
    figc, n4 = g.sim_cajas()
    d.grafico("Modelo sintético: cuánto aviso daría la red del SGC", figc, "Fase 2 · 14-nov a 4-dic", [
        f"{n4} sismos M ≥ 4 del catálogo del SGC (mar–nov 2026); tiempos de viaje con el modelo andino; 400 sorteos por sismo (Monte Carlo).",
        "Con la red de hoy y el retraso público la alerta llega <b>6 s después</b> de la S (mediana). Con la red del SGC en tiempo real, <b>26 s antes</b>; con conexión directa, ~40 s antes.",
        "Público en <b>simulacion.jduquetr.com</b>."], fuente="modelo/simular.py · modelo/resultados/simulacion.csv")
    d.grafico("Con la red del SGC casi siempre hay aviso", g.sim_prob(), "Fase 2", [
        "La red de hoy avisa antes de la S en 1 de cada 4 sismos M ≥ 4; con una conexión directa, en 2 de cada 3.",
        "Con 75 o 180 estaciones del SGC la probabilidad pasa del 99 %: siempre hay una estación cerca."],
        fuente="modelo/resultados/simulacion.csv (prob. de aviso positivo, Monte Carlo)")
    d.grafico("El aviso crece con la distancia; cerca no hay aviso posible", g.sim_distancia(), "Fase 2", [
        "Cada punto es un sismo. A menos de ~40 km de Medellín la sacudida llega antes que cualquier alerta («zona ciega»).",
        "La red completa con conexión directa sube todos los puntos: más estaciones cerca + menos retraso."],
        fuente="modelo/resultados/simulacion.csv (aviso mediano antes de la S, escenario típico)")

    # ------------------------------------------------------------ fase 3
    d.separador("3", "La red real: 113 sismómetros y 184 estaciones", f"Repasamos {nM} sismos (2015–2026) con la señal "
                "archivada de toda la red del SGC, como si ocurrieran hoy. Más estaciones traen más aviso… y más ruido.")
    d.grafico("Lo que pasa en vivo hoy", g.vivo()[0], "El sistema en operación", [
        "Las detecciones pasaron de 300–400 por semana a 130–180 desde la semana del asociador bayesiano (22-oct); casi desaparece el nivel «media».",
        "Solo 6–30 % por semana tienen sismo de catálogo: el resto es ruido de las 11 estaciones o sismos que el USGS y el EMSC no publican. Desde el 2-dic el SGC bloquea las consultas (403)."],
        fuente="sismos-detectados.geojson del M920x (agosto a diciembre de 2026)")
    figb, _ = g.barras_config(CM, g.CONF_MED, "med_barras", "Medellín", nM)
    s, sc, sk, cc, ck, h = (RM[k] for k in ("sismometros", "sismometros-coh", "sismometros-clas", "completa", "completa-clas", "hoy"))
    d.grafico("Medellín: los filtros hacen viable la red grande", figb, "Fase 3 · 6 a 8-dic", [
        f"Más estaciones, más ruido: las detecciones sin sismo pasan de {h['falsas']} a {s['falsas']} (113 sismómetros) y {cc['falsas']} (184 estaciones).",
        f"La <b>coherencia</b> (¿callaron las estaciones que debían sentirlo?) y el <b>clasificador</b> sismo/ruido las bajan a <b>{sk['falsas']}</b>, menos que hoy.",
        f"Sentidos avisados: {h['tp']}/{h['tp'] + h['fn']} hoy → {sk['tp']}/{sk['tp'] + sk['fn']}; aviso mediano {h['aviso']:.0f} s → {sk['aviso']:.0f} s."],
        fuente=f"repaso con señal real de {nM} sismos, regla operativa (magnitud del sistema, p ≥ 0,30), retraso 16 s")
    figp, nsm = g.sentidos_puntos(CM, ["hoy", "sismometros", "sismometros-clas", "completa-clas"], "med_puntos", 2.0, "Medellín")
    d.grafico(f"Medellín: los {nsm} sismos sentidos, uno por uno", figp, "Fase 3 · sismos sentidos", [
        "Cada fila es un sismo que llegó a MMI 2 o más en HEL. Una × en la franja gris = sin aviso a tiempo.",
        "Los cercanos (Bello 2024, 24 km) no tienen aviso posible; los lejanos ganan 20–60 s con la red del SGC.",
        "El M7,4 del 10-ago (MMI 3,9) no tiene aviso con 16 s de retraso: llegó a MMI 2 a los 27 s del origen."],
        fuente="repaso con señal real; aviso antes de que HEL cruce MMI 2", lado=0.3)
    d.grafico("Medellín: dónde fueron los sismos repasados", g.mapa_sentidos(CM, "med_mapa", "Medellín", CM["sitio_latlon"], (-84, -66, -4, 14)),
              "Fase 3 · sismos sentidos", [
        f"{nM} sismos, {sentM} sentidos en HEL (MMI ≥ 2), ninguno con MMI ≥ 4.",
        "Los sentidos vienen sobre todo del Eje Cafetero, el Chocó, el nido de Bucaramanga y los grandes de Panamá y Ecuador.",
        "El tamaño del círculo crece con la magnitud."], fuente="catálogos USGS/SGC · intensidad medida en HEL", lado=0.34)

    # ------------------------------------------------------------ Bogotá
    figbb, _ = g.barras_config(CB, g.CONF_BOG, "bog_barras", "Bogotá", nB)
    hb, sb, kb, cb = (RB[k] for k in ("hoy", "sismometros", "sismometros-clas", "completa-clas"))
    d.separador("4", "Bogotá", f"La misma evaluación para la capital: {nB} sismos (2017–2026) con la intensidad medida en "
                f"la estación BOG; {sentB} llegaron a MMI 2 y {sentB3} a MMI 3.")
    d.grafico("Bogotá: con la red de hoy casi no hay aviso", figbb, "Fase 3 · 9-dic", [
        f"Hoy se avisa a tiempo solo {hb['tp']} de {hb['tp'] + hb['fn']} sismos sentidos ({hb['tpr']:.0%}): las estaciones de hoy están lejos de Bogotá.",
        f"Con 113 sismómetros y los filtros: <b>{kb['tp']} de {kb['tp'] + kb['fn']} ({kb['tpr']:.0%})</b>, aviso mediano {kb['aviso']:.0f} s y {kb['falsas']} detecciones sin sismo.",
        f"Sin filtros serían {sb['falsas']} detecciones sin sismo; los acelerógrafos suben a {cb['falsas']} sin mejorar el aviso."],
        fuente=f"repaso con señal real de {nB} sismos, regla operativa, retraso 16 s; intensidad medida en BOG")
    figpb, nsb = g.sentidos_puntos(CB, ["hoy", "sismometros", "sismometros-clas", "completa-clas"], "bog_puntos", 3.0, "Bogotá")
    d.grafico(f"Bogotá: los {nsb} sismos que llegaron a MMI 3", figpb, "Fase 3 · sismos sentidos", [
        "Cada fila es un sismo con MMI ≥ 3 en BOG (la lista completa de MMI ≥ 2 está en el anexo). Una × en la franja gris = sin aviso a tiempo.",
        "La red de hoy casi no avisa; con la del SGC la mayoría queda con 20–60 s.",
        "Los que más se sienten vienen del piedemonte llanero (Paratebueno 2025, El Calvario 2023, Mesetas 2019), del nido de Bucaramanga y de grandes sismos lejanos."],
        fuente="repaso con señal real; aviso antes de que BOG cruce MMI 2", lado=0.3)
    d.grafico("Bogotá: dónde fueron los sismos repasados", g.mapa_sentidos(CB, "bog_mapa", "Bogotá", CB["sitio_latlon"], (-84, -66, -4, 14)),
              "Fase 3 · sismos sentidos", [
        f"{nB} sismos, {sentB} sentidos en BOG (MMI ≥ 2).",
        "BOG registra muchos más sismos sentidos que HEL: tiene cerca el piedemonte llanero, una de las fuentes más activas del país.",
        "El tamaño del círculo crece con la magnitud."], fuente="catálogos USGS/SGC · intensidad medida en BOG", lado=0.34)

    # ------------------------------------------------------------ comparación
    d.grafico("Medellín y Bogotá: la misma receta funciona en las dos", g.comparar_ciudades(RM, RB), "Comparación", [
        "Con 113 sismómetros + filtros, las dos ciudades avisan a tiempo ~80–90 % de los sismos sentidos con 35–40 s de mediana.",
        "Las detecciones sin sismo dependen de cuántos sismos se repasan (más en Bogotá); sirven para comparar redes, no como tasa por día.",
        "<b>Recomendación:</b> activar primero los sismómetros con los dos filtros; los acelerógrafos, después."],
        fuente="repasos con señal real · regla operativa · retraso 16 s")
    d.grafico("Bajar el retraso a 5 s vale casi tanto como la red", g.latencia_pendiente(RM5, RM, RB5, RB), "Comparación", [
        "Mismas decisiones, pero con los datos llegando en 5 s en vez de 16 s.",
        "En Bogotá, con 113 sismómetros + filtros, el aviso mediano sube de "
        f"{kb['aviso']:.0f} a {RB5['sismometros-clas']['aviso']:.0f} s y se avisan {RB5['sismometros-clas']['tp']} sismos en vez de {kb['tp']}.",
        f"En Medellín la mediana baja ({sk['aviso']:.0f} → {RM5['sismometros-clas']['aviso']:.0f} s) porque entran sismos cercanos que antes no alcanzaban: se avisan {RM5['sismometros-clas']['tp']} en vez de {sk['tp']}."],
        fuente="repasos con señal real · regla operativa")
    d.grafico("Un ejemplo: el M7,4 del 10 de agosto de 2026", g.ejemplo_m74(), "Comparación", [
        "Bajo el Chocó, a 116 km de profundidad. Con la red de hoy solo había una estación cerca: las demás ciudades esperaron 52 s.",
        "Con la red del SGC, a los 18 s ya había 80 estaciones, M7,3 y el epicentro a 12 km. Para el Eje Cafetero y Quibdó, solo la conexión directa da aviso."],
        fuente="repaso con señal real del sismo (informe de la revisión de la red)")

    # ------------------------------------------------------------ resumen de mejoras
    filas = [("Fase 1", "asociador bayesiano · falsas en vivo", 549, 346, "", True),
             ("Fase 1", "ubicación fuera de la red · error", 248, 89, "km", True),
             ("Fase 1", "sismos lejanos · error en Chiapas", 900, 44, "km", True),
             ("Fase 1", "decidir con la magnitud · alertas en no sentidos", 75, 32, "", True),
             ("Fase 2", "regla p 0,30 · alertas en no sentidos", 59, 26, "", True),
             ("Fase 2", "modelo: SGC en tiempo real · prob. de aviso antes de la S", 27, 99, "%", False),
             ("Fase 3", f"Medellín, 113 sism. · aviso mediano", round(h["aviso"]), round(sk["aviso"]), "s", False),
             ("Fase 3", "Medellín, coherencia + clasificador · detecciones sin sismo", s["falsas"], sk["falsas"], "", True),
             ("Fase 3", "Bogotá, 113 sism. + filtros · sentidos avisados", hb["tp"], kb["tp"], "", False),
             ("Fase 3", "Bogotá, 113 sism. + filtros · aviso mediano", round(hb["aviso"]), round(kb["aviso"]), "s", False)]
    d.grafico("Lo que ganamos en cada fase", g.mejoras(filas), "Resumen", fuente="cada fila con su propio conjunto de datos (ver las diapositivas anteriores)")
    d.texto("Lo que falta", [
        ("•", "<b>Conexión directa con el SGC.</b> Es lo que más aviso daría, en todas las ciudades."),
        ("•", "<b>Activar la red escalable en modo de prueba</b> (rama red-escalable): coherencia y clasificador registrando, sin alertar, para verlos con la señal de cada día."),
        ("•", "<b>Elegir el umbral con un criterio de costos</b> (Minson et al., 2019) y evaluar la corrección con lo medido (De Matteis y Convertito, 2015)."),
        ("•", "<b>Evaluar las otras 27 ciudades</b> con el mismo repaso; Bogotá ya está."),
        ("•", "<b>La zona ciega no tiene arreglo con red:</b> para sismos a menos de ~40 km solo sirve la detección en el sitio (Pd en HEL)."),
        ("•", "El catálogo del SGC bloquea las consultas del sistema desde el 2-dic: el cruce con catálogos y el entrenamiento dependen de USGS/EMSC."),
    ], "Próximos pasos")

    # ------------------------------------------------------------ anexo: todos los sentidos
    ks = ["hoy", "sismometros", "sismometros-clas", "completa-clas"]
    cab = ["Fecha", "M", "Prof. (km)", "Dist. (km)", "MMI medida", "Red de hoy", "113 sism.", "113 sism. + filtros", "184 est. + filtros"]
    an = [70, 36, 54, 54, 60, 112, 112, 120, 120]
    nota = ("Aviso en segundos antes de que la estación de la ciudad cruce MMI 2, con 16 s de retraso de datos. "
            "«Tarde»: hubo alerta, pero después de la sacudida. *Sin alerta, pero con intensidad entre 2 y 2,5: dentro "
            "del margen de ±0,5 (Meier, 2017) no cuenta como sismo perdido.")
    fM = filas_sentidos(CM, 2.0, ks)
    d.tabla(f"Anexo: los {len(fM)} sismos sentidos en Medellín (HEL)", [cab] + fM, an, "Anexo", nota=nota,
            fuente="repaso con señal real")
    fB = filas_sentidos(CB, 2.0, ks)
    por = 25
    for i in range(0, len(fB), por):
        parte = fB[i:i + por]
        d.tabla(f"Anexo: los {len(fB)} sismos sentidos en Bogotá (BOG) · {i // por + 1}/{(len(fB) + por - 1) // por}",
                [cab] + parte, an, "Anexo", nota=nota, fuente="repaso con señal real")
    d.guardar()
    print("->", SALIDA, d.n, "diapositivas")


if __name__ == "__main__":
    main()
