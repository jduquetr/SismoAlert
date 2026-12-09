"""Intensidad observada en la red del SGC: lo que de verdad tembló, minutos después del sismo.

La alerta trabaja con las estaciones que llegan por SeedLink (EarthScope). El servicio FDSN del
SGC (sismo.sgc.gov.co:8080) tiene, además, la señal de las ~180 estaciones de la red CM de
red.json, incluidos los acelerógrafos del Valle de Aburrá, pero no en tiempo real: la publica
en bloques de 5 minutos, de 10 s a ~1,5 min después de cerrar cada bloque (medido el
8-oct-2026). Sirve, entonces, para medir después lo que registró cada estación y compararlo
con lo que previó la alerta, no para alertar.

Después de cada detección con ubicación (de la red o de un catálogo), Observada espera a que el
SGC publique la ventana del sismo y la pide en una sola petición para las estaciones CM a menos
de OBSERVADA_MAX_KM del epicentro. En cada estación la medida es la de evaluacion/observado.py
(medir_sitio, aquí para que la alerta no importe el paquete de evaluación): suma vectorial de
las dos horizontales sin la respuesta del sensor, PGA, PGV y MMI de Worden et al. (2012), como
ShakeMap 4, y el ruido antes de la P. Una estación cuenta en el resumen solo si su PGV es al
menos OBSERVADA_SNR_MIN veces la del ruido.

El resultado queda en det["observada_sgc"] y se vuelve a publicar cada vez que el SGC entrega
más estaciones, hasta OBSERVADA_PLAZO_S después del origen.
"""
import logging
import threading
import time

import numpy as np
from obspy import UTCDateTime
from obspy.clients.fdsn import Client
from obspy.clients.fdsn.header import FDSNNoDataException

import config
import intensidad
import red
import sources
from ubicador import TiemposP

log = logging.getLogger("sismos")

SGC_FDSN = "http://sismo.sgc.gov.co:8080"
# Niveles de MMI en los que se anota la hora del primer cruce (evaluación de la alerta)
NIVELES = [round(x, 1) for x in np.arange(1.5, 7.01, 0.5)]
# Catálogos en orden de preferencia para el origen y el epicentro; si no hay, el del ubicador
PREFERENCIA = ("SGC", "USGS", "EMSC")
# Antes del origen se pide este tiempo de señal: da el ruido y el borde del filtro
ANTES_S = 90

_tiempo_p = TiemposP()


def medir_sitio(trs, inv, t0, tp):
    """Medida de una estación: trs, las trazas de sus componentes; inv, el inventario con la
    respuesta; t0, el origen del sismo; tp, segundos de la P desde el origen hasta la estación.

    Devuelve {"mmi", "pga_cms2", "pgv_cms", "ruido_mmi", "ruido_pga_cms2", "ruido_pgv_cms",
    "saturada", "cruces"}; lanza ValueError si faltan las horizontales o la señal antes de la P."""
    horiz = [tr for tr in trs if tr.stats.channel[-1] in "NE12"]
    if len(horiz) < 2:
        raise ValueError("faltan componentes horizontales")
    horiz = horiz[:2]
    saturada = any(np.abs(tr.data).max() > 0.9 * 2 ** 23 for tr in horiz)
    ini = max(tr.stats.starttime for tr in horiz)
    fin = min(tr.stats.endtime for tr in horiz)
    curvas = {}
    for salida in ("ACC", "VEL"):
        comp = []
        for tr in horiz:
            tr = tr.copy()
            tr.detrend("demean")
            tr.taper(0.05)
            tr.remove_response(inventory=inv, output=salida, pre_filt=(0.05, 0.1, 35, 45),
                               water_level=60)
            tr.trim(ini, fin)
            comp.append(tr.data)
        n = min(len(c) for c in comp)
        # Suma vectorial de las dos horizontales, en cm/s² o cm/s
        curvas[salida] = np.hypot(comp[0][:n], comp[1][:n]) * 100
    n = min(len(c) for c in curvas.values())
    t = (ini - t0) + np.arange(n) / horiz[0].stats.sampling_rate
    llega = t >= tp - 5
    antes = (t > t[0] + 10) & ~llega  # sin el borde del filtro
    if not antes.any():
        raise ValueError("no hay señal antes de la P")
    ruido_pga, ruido_pgv = float(curvas["ACC"][antes].max()), float(curvas["VEL"][antes].max())
    ruido = float(intensidad.mmi_observada(ruido_pga, ruido_pgv))
    pga = np.maximum.accumulate(np.where(llega, curvas["ACC"][:n], 0))
    pgv = np.maximum.accumulate(np.where(llega, curvas["VEL"][:n], 0))
    mmi = intensidad.mmi_observada(pga, pgv)
    cruces = {}
    for u in NIVELES:
        i = int(np.argmax(mmi >= u))
        cruces[f"{u:.1f}"] = str(t0 + float(t[i])) if mmi[i] >= u and ruido < u else None
    return {"mmi": round(float(mmi[-1]), 2), "pga_cms2": round(float(pga[-1]), 4),
            "pgv_cms": round(float(pgv[-1]), 5), "ruido_mmi": round(ruido, 2),
            # El ruido en cifras significativas: en calma es de micras por segundo
            "ruido_pga_cms2": float(f"{ruido_pga:.3g}"), "ruido_pgv_cms": float(f"{ruido_pgv:.3g}"),
            "saturada": bool(saturada), "cruces": cruces}


def fin_ventana(tp):
    """Segundos desde el origen hasta los que se mide: la S (≈1,8 veces la P) más 150 s de
    ondas superficiales, como evaluacion/observado.py."""
    return min(1.8 * tp + 150, 900)


def referencia(det):
    """Origen y epicentro con que se mide: el del catálogo preferido que ya confirmó la
    detección o, si ninguno, el del ubicador. None si la detección no tiene ninguno."""
    cat = det.get("catalog") or {}
    for nombre in PREFERENCIA:
        ev = cat.get(nombre)
        if ev and ev.get("lat") is not None and ev.get("time"):
            return {"fuente": nombre, "id": ev.get("id"), "time": UTCDateTime(ev["time"]),
                    "lat": ev["lat"], "lon": ev["lon"], "depth": ev.get("depth") or 10}
    u = det.get("ubicacion")
    if u and u.get("origin"):
        return {"fuente": "red", "id": None, "time": UTCDateTime(u["origin"]),
                "lat": u["lat"], "lon": u["lon"], "depth": u.get("depth") or 10}
    return None


def estaciones(ref, max_km=None):
    """{estación: dict(red.json, km, tp)} de las CM que publica el SGC a menos de max_km del
    epicentro, de la más cercana a la más lejana (como mucho OBSERVADA_MAX_ESTACIONES)."""
    max_km = max_km or config.OBSERVADA_MAX_KM
    out = []
    for s, e in red.cargar()["estaciones"].items():
        if e["red"] != "CM" or "sgc" not in e.get("fuentes", []) or e["estado"] == "excluida":
            continue
        km = sources.distance_km(ref["lat"], ref["lon"], e["lat"], e["lon"])
        if km <= max_km:
            out.append((km, s, e))
    out.sort(key=lambda x: x[0])
    return {s: dict(e, km=round(km), tp=float(_tiempo_p(km, ref["depth"])))
            for km, s, e in out[:config.OBSERVADA_MAX_ESTACIONES]}


def snr(m):
    """PGV de la estación sobre la del ruido antes de la P (la MMI del ruido se recorta en 1 y
    no sirve para compararlas). Sin ruido medido (un hueco rellenado con ceros) no se puede
    juzgar y vale 0."""
    return m["pgv_cms"] / m["ruido_pgv_cms"] if m["ruido_pgv_cms"] > 0 else 0.0


def resumen(medidas, sitios, ref, sin_datos=()):
    """det["observada_sgc"]: la medida de cada estación y los máximos de la red y del Valle
    de Aburrá, contando solo las estaciones donde el sismo sobresale del ruido (PGV al menos
    OBSERVADA_SNR_MIN veces la del ruido antes de la P)."""
    claras = {s: m for s, m in medidas.items() if snr(m) >= config.OBSERVADA_SNR_MIN}
    out = {"referencia": {k: ref[k] for k in ("fuente", "id", "time", "lat", "lon", "depth")},
           "medida": UTCDateTime(), "pedidas": len(sitios), "medidas": len(medidas),
           "sin_datos": sorted(sin_datos), "sobre_ruido": len(claras),
           "estaciones": {s: {**{k: m[k] for k in ("mmi", "pga_cms2", "pgv_cms", "ruido_mmi",
                                                    "saturada")}, "snr": round(snr(m), 1),
                              "km": sitios[s]["km"], "lat": sitios[s]["lat"],
                              "lon": sitios[s]["lon"], "sobre_ruido": s in claras}
                          for s, m in medidas.items()}}

    def maximo(cuales):
        s = max(cuales, key=lambda s: (claras[s]["mmi"], claras[s]["pga_cms2"]))
        return {"estacion": s, "mmi": claras[s]["mmi"], "pga_cms2": claras[s]["pga_cms2"],
                "pgv_cms": claras[s]["pgv_cms"], "km": sitios[s]["km"]}

    if claras:
        out["maximo"] = maximo(claras)
        valle = [s for s in claras if sources.distance_km(
            *config.MEDELLIN, sitios[s]["lat"], sitios[s]["lon"]) <= config.OBSERVADA_VALLE_KM]
        if valle:
            out["valle_aburra"] = dict(maximo(valle), estaciones=len(valle))
    return out


class Observada:
    """Mide en el SGC la intensidad de cada detección, una a la vez."""

    def __init__(self, publicar, nota=None, cliente=None):
        self.publicar = publicar  # publicar(det): guarda la detección y la envía a la página
        self.nota = nota or log.info
        self._cliente = cliente
        self._inv = {}  # estación -> (inventario con respuesta, cuándo se pidió)
        self._turno = threading.Semaphore(1)  # una petición grande al SGC a la vez

    @property
    def cliente(self):
        if self._cliente is None:
            self._cliente = Client(SGC_FDSN, timeout=180, _discover_services=False,
                                   service_mappings={
                                       "dataselect": SGC_FDSN + "/fdsnws/dataselect/1",
                                       "station": SGC_FDSN + "/fdsnws/station/1"})
        return self._cliente

    def inventario(self, sitios):
        """Respuesta de los sensores de las estaciones, guardada un día."""
        ahora = time.time()
        faltan = [s for s in sitios if ahora - self._inv.get(s, (None, 0))[1] > 86400]
        if faltan:
            hoy = UTCDateTime()
            bulk = [("CM", s, sitios[s]["ubicacion"] or "--", sitios[s]["canal"][:2] + "?",
                     hoy - 60, hoy) for s in faltan]  # solo la época vigente del sensor
            inv = self.cliente.get_stations_bulk(bulk, level="response")
            for s in faltan:
                sel = inv.select(station=s)
                if len(sel):
                    self._inv[s] = (sel, ahora)
        out = None
        for s in sitios:
            if s in self._inv:
                out = self._inv[s][0] if out is None else out + self._inv[s][0]
        return out

    def medir(self, ref, sitios):
        """(medidas, pendientes, sin_datos): {estación: medida} de las estaciones cuya señal ya
        cubre toda su ventana, las que tienen señal pero aún no hasta el final y las que no
        tienen ninguna. Varias estaciones del inventario del SGC (p. ej. MEDEC, en Medellín)
        figuran con canales abiertos pero su FDSN no entrega datos (204)."""
        t0 = ref["time"]
        fin = max(fin_ventana(v["tp"]) for v in sitios.values())
        bulk = [("CM", s, v["ubicacion"] or "--", v["canal"][:2] + "?", t0 - ANTES_S, t0 + fin)
                for s, v in sitios.items()]
        try:
            st = self.cliente.get_waveforms_bulk(bulk)
        except FDSNNoDataException:
            return {}, set(), set(sitios)
        con_datos = {s for s in sitios if st.select(station=s)}
        inv = self.inventario({s: sitios[s] for s in con_datos}) if con_datos else None
        out, pendientes = {}, set()
        for s in sorted(con_datos):
            v = sitios[s]
            trs = st.select(station=s, channel=v["canal"][:2] + "?")
            if max(tr.stats.endtime for tr in trs) < t0 + fin_ventana(v["tp"]) - 1:
                pendientes.add(s)  # el SGC aún no publica el final de la ventana
                continue
            trs.merge(method=1, fill_value=0)
            try:
                out[s] = medir_sitio(trs, inv, t0, v["tp"])
            except Exception as err:
                log.debug("Observada: %s no se pudo medir (%s)", s, err)
        return out, pendientes, set(sitios) - con_datos

    def seguir(self, det):
        """Espera la señal de la detección en el SGC y publica la medida cada vez que crece."""
        # Desde ahora y no desde el origen: una prueba con un sismo pasado (POST /test?t=...)
        # también se mide, con el archivo del SGC
        plazo = UTCDateTime() + config.OBSERVADA_PLAZO_S
        # La ubicación de la red o la confirmación de un catálogo pueden tardar
        while (ref := referencia(det)) is None or det.get("discarded"):
            if UTCDateTime() + 30 > plazo:
                return
            time.sleep(30)
        # Lo más pronto que puede estar todo: el fin de la ventana más un bloque de 5 min
        espera = ref["time"] + fin_ventana(_tiempo_p(config.OBSERVADA_MAX_KM, ref["depth"])) + 300
        time.sleep(max(0.0, espera - UTCDateTime()))
        medidas, estable = {}, False
        while True:
            ref = referencia(det) or ref  # un catálogo pudo confirmar mientras tanto
            sitios = estaciones(ref)
            if not sitios:
                return
            try:
                with self._turno:
                    nuevas, pendientes, sin_datos = self.medir(ref, sitios)
            except Exception as err:
                log.warning("Observada: no se pudo pedir la señal de %s al SGC (%s)", det["id"], err)
                nuevas, pendientes, sin_datos = {}, {None}, set()
            antes = det.get("observada_sgc", {}).get("referencia", {}).get("fuente")
            crecio = len(nuevas) > len(medidas)
            if nuevas and (crecio or ref["fuente"] != antes):
                medidas = nuevas
                det["observada_sgc"] = r = resumen(medidas, sitios, ref, sin_datos)
                self.nota(texto(det["id"], r, det.get("medellin")))
                self.publicar(det)
            # Termina cuando nada queda a medio publicar y dos pedidas seguidas dan lo mismo
            # (una estación sin datos puede ser un bloque que el SGC aún no publica)
            if medidas and not pendientes and not crecio and estable:
                return
            estable = bool(medidas) and not pendientes and not crecio
            if UTCDateTime() + config.OBSERVADA_REINTENTO_S > plazo:
                return
            time.sleep(config.OBSERVADA_REINTENTO_S)

    def lanzar(self, det):
        threading.Thread(target=self.seguir, args=(det,), daemon=True).start()


def texto(det_id, r, prevision=None):
    """Una línea para el registro de la página."""
    partes = [f"{det_id}: red del SGC, {r['medidas']} estaciones medidas "
              f"({len(r['sin_datos'])} sin datos en el SGC), {r['sobre_ruido']} sobre el ruido"]
    if r.get("maximo"):
        m = r["maximo"]
        partes.append(f"máx. MMI {m['mmi']:.1f} en {m['estacion']} ({m['km']} km, "
                      f"PGA {m['pga_cms2']:.3g} cm/s²)")
    if r.get("valle_aburra"):
        v = r["valle_aburra"]
        partes.append(f"Valle de Aburrá MMI {v['mmi']:.1f} ({v['estacion']})")
        if prevision and prevision.get("mmi") is not None:
            partes[-1] += f", prevista {prevision['mmi']:.1f}"
    return "; ".join(partes)
