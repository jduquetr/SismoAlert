"""Alertas de sismos para Medellín.

Escucha estaciones del SGC por el SeedLink público de IRIS, detecta sismos con STA/LTA,
busca el evento en los catálogos del SGC, USGS y EMSC, y envía las alertas a una página
web local con notificaciones del navegador.

Uso: python server.py   y abrir http://127.0.0.1:8765
"""
import json
import logging
import queue
import re
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from obspy import UTCDateTime

import config
import decisiones
import latencia
import lejanos
import magnitud
import sources
import store
import traveltime
import usuarios
from detector import LEVEL_LABELS, Associator, StationTrigger, simultaneous_artifact
from emsc import EmscStream
from observada import Observada
from seedlink import SeedLinkClient
from vigilancia import Vigilancia

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("sismos")
STATIC = Path(__file__).parent / "static"


def to_json(obj):
    if isinstance(obj, UTCDateTime):
        return obj.isoformat() + "Z"
    raise TypeError(type(obj))


class Hub:
    """Estado compartido y difusión de eventos a los navegadores conectados (SSE)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = []
        self.detections = {}  # id -> detección
        self.log = []

    def subscribe(self):
        q = queue.Queue(maxsize=100)
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def publish(self, kind, data):
        msg = f"event: {kind}\ndata: {json.dumps(data, default=to_json, ensure_ascii=False)}\n\n"
        with self.lock:
            for q in list(self.clients):
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    self.clients.remove(q)
                    self._cerrar(q)

    @staticmethod
    def _cerrar(q):
        """Un cliente que no lee a tiempo sale de la lista, pero su conexión seguía abierta y
        recibiendo pings: creía estar al día sin recibir nada más. Se vacía su cola y se le deja
        la marca de cierre (None) para que el manejador corte la conexión; el navegador se
        reconecta solo y vuelve a pedir /state."""
        try:
            while True:
                q.get_nowait()
        except queue.Empty:
            pass
        q.put_nowait(None)

    def note(self, text):
        log.info(text)
        entry = {"t": UTCDateTime(), "text": text}
        with self.lock:
            self.log = (self.log + [entry])[-100:]
        self.publish("log", entry)

    def upsert_detection(self, det, kind):
        with self.lock:
            self.detections[det["id"]] = det
            if len(self.detections) > 30:
                self.detections.pop(next(iter(self.detections)))
        # Primero se publica y después se guarda: store.save reescribe todo el GeoJSON y crece
        # con los meses de operación; la página no debe esperar al disco
        self.publish(kind, det)
        try:
            store.save(det)
        except Exception:
            log.exception("No se pudo guardar %s", det["id"])

    def snapshot(self):
        with self.lock:
            return {"detections": list(self.detections.values())[::-1], "log": self.log[-30:]}


hub = Hub()
triggers = {s: StationTrigger(s) for s in config.STATIONS}
# Estaciones en prueba (red.json): se escuchan y se guardan sus disparos y su retraso, pero
# no entran al asociador
triggers_prueba = {s: StationTrigger(s) for s in config.STATIONS_PRUEBA if s not in config.STATIONS}


# ---------------------------------------------------------------- búsqueda en catálogos
PRIORITY_ORDER = ["silenciosa", "informativa", "crítica"]
catalog_lock = threading.Lock()
active = {}  # detecciones con búsqueda en curso: id -> detección


def emsc_search(start, end, region=None, minmag=None):
    """EMSC desde el caché del websocket; si no está ahí, se consulta su servicio web."""
    return (emsc_stream.search(start, end, region, minmag)
            or sources.emsc(start, end, region, minmag))


_sgc_pausa = {"hasta": 0.0}


def sgc_disponible():
    return config.USE_SGC and time.time() >= _sgc_pausa["hasta"]


def sgc_consulta(start, end):
    """sources.sgc_biweekly, pero si el SGC bloquea la IP (403) se deja de consultar un rato."""
    try:
        return sources.sgc_biweekly(start, end)
    except urllib.error.HTTPError as e:
        if e.code == 403 and time.time() >= _sgc_pausa["hasta"]:
            _sgc_pausa["hasta"] = time.time() + config.SGC_PAUSA_403_S
            hub.note(f"El SGC bloquea esta IP (HTTP 403): no se consultará durante "
                     f"{config.SGC_PAUSA_403_S // 3600} h; los sismos se cruzan con USGS y EMSC")
        raise


def catalog_sources():
    srcs = [("USGS", sources.con_lejanos(sources.usgs)),
            ("EMSC", sources.con_lejanos(emsc_search))]
    if sgc_disponible():
        srcs.insert(0, ("SGC", sgc_consulta))
    if config.USE_SGC_ARCHIVE_FEED:
        srcs.insert(0, ("SGC-feed", sources.sgc_archive))
    return srcs


def in_window(det, ev):
    start, end = detection_window(det)
    if sources.lejano(ev):
        start += config.MATCH_BEFORE_S - config.LEJANOS_ANTES_S
    return start <= ev["time"] <= end


def max_detection_km(mag):
    """Distancia máxima a la que un sismo de esa magnitud puede dar un disparo fuerte.

    Regla generosa ajustada a lo observado: M2 ~100 km, M3 ~250, M4 ~625, M4.8 ~1300
    (el M4.8 de República Dominicana disparó URI a ~1000 km).
    """
    return 100 * 2.5 ** ((mag or 0) - 2)


def detection_window(det):
    """Ventana de origen posible: desde antes del primer disparo hasta el último.

    El final va hasta el último disparo porque el primero puede ser ruido de otra estación
    segundos antes del sismo; arrival_misfit descarta luego los eventos que no encajan.
    """
    onsets = [UTCDateTime(v["onset"]) for v in det.get("stations", {}).values()]
    first = det["first_onset"]
    last = max(onsets + [first])
    return first - config.MATCH_BEFORE_S, last + config.MATCH_AFTER_S


def arrival_misfit(det, ev):
    """Qué tan bien explica el evento los disparos fuertes (segundos), o None si no puede.

    Para cada estación con disparo fuerte, las ondas del evento deben llegar entre la P
    (menos un margen) y la S (más un margen). Basta con que una estación encaje: así un
    disparo de ruido en otra estación, que a veces es el primero de la detección, no hace
    rechazar el sismo real. Y no se empareja un sismo pequeño y lejano de minutos antes.
    Sin disparos fuertes (alerta solo de catálogo) no hay nada que comprobar y devuelve 0.
    """
    u = det.get("ubicacion_lejana")
    if u and sources.lejano(ev):
        dt = abs(ev["time"] - UTCDateTime(u["origin"]))
        if (dt <= config.LEJANOS_MATCH_S and sources.distance_km(u["lat"], u["lon"], ev["lat"],
                                                                 ev["lon"]) <= config.LEJANOS_MATCH_KM):
            return dt
    stations = [(v["onset"], s, v["ratio"]) for s, v in det.get("stations", {}).items()
                if s in config.STATIONS]
    if not stations:
        return 0.0  # alerta solo de catálogo: no hay disparos con qué comparar
    strong = [(t, s) for t, s, r in stations if r >= config.MIN_RATIO]
    if not strong:
        # Sin disparos fuertes se comparan todos: antes se aceptaba cualquier sismo de la
        # ventana y se emparejaban sismos pequeños y lejanos que no pudieron registrarse
        strong = [(t, s) for t, s, _ in stations]
    depth = ev.get("depth") or 0
    max_km = max_detection_km(ev.get("mag"))
    misfits = []
    for onset, sta in strong:
        lat, lon = config.STATIONS[sta][3:5]
        d = sources.distance_km(ev["lat"], ev["lon"], lat, lon)
        if d > max_km:
            continue  # un sismo de esa magnitud no dispara con fuerza a esa distancia
        obs = UTCDateTime(onset) - ev["time"]
        tp, ts = traveltime.p_time(d, depth), traveltime.s_time(d, depth)
        if tp - config.MATCH_TOLERANCE_S <= obs <= ts + config.MATCH_TOLERANCE_S:
            misfits.append(abs(obs - tp))
    return min(misfits) if misfits else None


def location_check(det, ev):
    """Compara el epicentro y la hora de origen del catálogo con los de la red.

    Devuelve (encaja, distancia entre epicentros en km, diferencia de hora de origen en s).
    Si la red no tiene una ubicación útil (una o dos estaciones: incertidumbre mayor que
    CRUCE_INC_MAX_KM) devuelve (True, None, None): solo cuentan los tiempos de llegada.
    """
    u = det.get("ubicacion")
    if (not u or u.get("origin") is None or u.get("incertidumbre_km") is None
            or u["incertidumbre_km"] > config.CRUCE_INC_MAX_KM):
        return True, None, None
    dist = round(sources.distance_km(u["lat"], u["lon"], ev["lat"], ev["lon"]))
    dt = round(float(ev["time"] - UTCDateTime(u["origin"])), 1)
    inc = u["incertidumbre_km"]
    ok = (dist <= max(config.CRUCE_DIST_MIN_KM, config.CRUCE_INC_FACTOR * inc)
          and abs(dt) <= config.CRUCE_ORIGEN_MAX_S)
    return ok, dist, dt


def best_match(det, evs):
    """El evento de catálogo que corresponde a la detección, o None.

    Dos condiciones: los tiempos de llegada a las estaciones deben encajar (arrival_misfit) y,
    si la red ubicó el sismo, el epicentro y la hora de origen deben estar cerca de los suyos
    (location_check). El evento devuelto lleva en "cruce" con qué se emparejó.
    """
    scored = []
    for e in evs:
        m = arrival_misfit(det, e)
        if m is None:
            continue
        ok, dist, dt = location_check(det, e)
        if ok:
            scored.append((m, dist, dt, e))
    if not scored:
        return None
    # El que mejor explica los tiempos; a igualdad, el más cercano al epicentro de la red y
    # luego el de mayor magnitud
    m, dist, dt, e = min(scored, key=lambda x: (round(x[0] / 5), x[1] if x[1] is not None else 0,
                                                -(x[3]["mag"] or 0)))
    return dict(e, cruce={"ajuste_llegadas_s": round(m, 1), "distancia_epicentros_km": dist,
                          "diferencia_origen_s": dt})


def attach(det, name, ev):
    """Asocia un evento de catálogo a una detección y avisa si es nuevo o cambió."""
    level, dist, hyp = sources.priority(ev)
    ev = dict(ev, priority=level, distance_km=dist, hypo_km=hyp)
    with catalog_lock:
        cat = det.setdefault("catalog", {})
        prev = cat.get(name)
        if (prev and prev["id"] == ev["id"] and prev["mag"] == ev["mag"]
                and prev["status"] == ev["status"]):
            return
        if prev and prev["id"] == ev["id"]:
            ev["felt_reports"] = prev.get("felt_reports")
        cat[name] = ev
        det["priority"] = max((e["priority"] for e in cat.values()), key=PRIORITY_ORDER.index)
    verb = "actualiza" if prev else "confirma"
    c = ev.get("cruce") or {}
    extra = (f"; epicentro a {c['distancia_epicentros_km']} km del de la red, origen "
             f"{c['diferencia_origen_s']:+.0f} s" if c.get("distancia_epicentros_km") is not None else "")
    hub.note(f"{name} {verb} {det['id']}: M{ev['mag']} {ev['place']}, "
             f"a {dist} km de Medellín ({level}){extra}")
    hub.upsert_detection(det, "catalog")
    if det.get("stations"):
        fusionar_duplicados(det)


def fusionar_duplicados(det):
    """Si el sismo ya estaba como "Reportado por un catálogo" (las estaciones no lo
    detectaron), esa entrada sobra: se marca como fusionada en la detección de las estaciones."""
    ids = {(n, e["id"]) for n, e in det.get("catalog", {}).items()}
    with hub.lock:
        candidatas = [d for d in hub.detections.values()
                      if not d.get("stations") and not d.get("fusionada_en") and d is not det]
    for d in candidatas:
        if ids & {(n, e["id"]) for n, e in d.get("catalog", {}).items()} or \
                any(d["id"] == f"EMSC-{e['id']}" for n, e in det["catalog"].items() if n == "EMSC"):
            d["fusionada_en"] = det["id"]
            hub.note(f"{d['id']} era el mismo sismo que {det['id']}: las estaciones sí lo detectaron")
            hub.upsert_detection(d, "update")


def refresh_felt_reports(det):
    ev = det.get("catalog", {}).get("EMSC")
    if not ev:
        return
    try:
        n = sources.emsc_felt_reports(ev["id"])
    except Exception as e:
        log.warning("Error consultando reportes de EMSC: %s", e)
        return
    if n != ev.get("felt_reports"):
        ev["felt_reports"] = n
        det["felt_reports"] = n
        if n:
            hub.note(f"{det['id']}: {n} personas reportaron en EMSC haberlo sentido")
        hub.upsert_detection(det, "catalog")


def search_catalogs(det):
    """Consulta los catálogos periódicamente hasta encontrar el sismo en todos."""
    deadline = time.time() + config.SEARCH_DURATION_S
    det.setdefault("catalog", {})
    det["search"] = "buscando"
    active[det["id"]] = det
    try:
        while time.time() < deadline:
            # Se recalcula en cada vuelta porque pueden sumarse estaciones a la detección
            start, end = detection_window(det)
            for name, fn in catalog_sources():
                try:
                    evs = fn(start, end)
                except Exception as e:
                    log.warning("Error consultando %s: %s", name, e)
                    continue
                ev = best_match(det, evs)
                if ev:
                    attach(det, name, ev)
            refresh_felt_reports(det)
            if all(n in det["catalog"] for n, _ in catalog_sources()):
                # Seguir un rato más por si cambian magnitudes, pero con menos frecuencia
                time.sleep(config.SEARCH_INTERVAL_S * 5)
            else:
                time.sleep(config.SEARCH_INTERVAL_S)
    finally:
        active.pop(det["id"], None)
    # Estado final, para que la página no siga mostrando "Buscando…" indefinidamente
    det["search"] = "terminada"
    if det["catalog"]:
        hub.note(f"Fin de la búsqueda en catálogos para {det['id']}")
    else:
        hub.note(f"{det['id']}: sin coincidencia en SGC, USGS ni EMSC tras "
                 f"{config.SEARCH_DURATION_S // 60} min (probable falsa alarma o sismo muy pequeño)")
    hub.upsert_detection(det, "update")


# Intensidad observada en la red del SGC, minutos después (observada.py)
observada = (Observada(publicar=lambda det: hub.upsert_detection(det, "update"), nota=hub.note)
             if config.OBSERVADA_SGC else None)


def on_detection(det):
    hub.note(f"DETECCIÓN {det['id']} [{det['level']}]: {det['message']}")
    decisiones.registrar(det, "nueva")
    hub.upsert_detection(det, "detection")
    threading.Thread(target=search_catalogs, args=(det,), daemon=True).start()
    if observada:
        observada.lanzar(det)


def on_update(det):
    hub.note(f"{det['id']} [{det['level']}]: estaciones {', '.join(det['stations'])}")
    reason = simultaneous_artifact(det)
    if reason and not det.get("discarded"):
        det["discarded"] = reason
        usuarios.cancelar(det)
        hub.note(f"{det['id']} descartada: {reason}")
    decisiones.registrar(det, "actualizacion")
    hub.upsert_detection(det, "update")


def detecciones_para_cruce(segundos, incluir_activas=False):
    """Detecciones de las estaciones de los últimos `segundos`, para buscarles catálogo."""
    ahora = UTCDateTime()
    with hub.lock:
        dets = list(hub.detections.values())
    vistos = {d["id"] for d in dets}
    # Las de memoria (hub) son los mismos objetos que actualiza el asociador; del archivo
    # se agregan las que ya salieron de la lista en memoria
    dets += [d for d in store.load_recent(limit=500) if d["id"] not in vistos]
    out = []
    for d in dets:
        if not d.get("stations") or d.get("test"):
            continue
        if d["id"] in active and not incluir_activas:
            continue
        if ahora - UTCDateTime(d["first_onset"]) <= segundos:
            out.append(active.get(d["id"], d))
    return out


def cruce_tardio():
    """Busca en los catálogos las detecciones recientes que se quedaron sin todos ellos."""
    dets = [d for d in detecciones_para_cruce(config.CRUCE_TARDIO_HORAS * 3600)
            if not all(n in d.get("catalog", {}) for n, _ in catalog_sources())]
    if not dets:
        return
    ventanas = [detection_window(d) for d in dets]
    start = min(w[0] for w in ventanas) - config.LEJANOS_ANTES_S
    end = max(w[1] for w in ventanas)
    for name, fn in catalog_sources():
        try:
            evs = fn(start, end)
        except Exception as e:
            log.warning("Cruce tardío: error consultando %s: %s", name, e)
            continue
        for det in dets:
            if name in det.get("catalog", {}):
                continue
            ev = best_match(det, [e for e in evs if in_window(det, e)])
            if ev:
                det.setdefault("catalog", {})
                attach(det, name, ev)


def cruce_tardio_loop():
    while True:
        time.sleep(config.CRUCE_TARDIO_CADA_S)
        try:
            cruce_tardio()
        except Exception:
            log.exception("Error en el cruce tardío con los catálogos")


def on_emsc_event(ev, action):
    """Evento empujado por el websocket de EMSC."""
    matched = False
    for det in detecciones_para_cruce(config.CRUCE_TARDIO_HORAS * 3600, incluir_activas=True):
        if in_window(det, ev):
            m = best_match(det, [ev])
            if m:
                attach(det, "EMSC", m)
                matched = True
    if matched or action != "create":
        return
    level, dist, _ = sources.priority(ev)
    if level == "silenciosa" or not sources.en_region(ev):
        return  # los lejanos solo se emparejan con detecciones, no alertan por sí solos
    # Sismo relevante que las estaciones no detectaron: alertar igual
    det = {
        "id": f"EMSC-{ev['id']}",
        "first_onset": ev["time"],
        "detected_at": UTCDateTime(),
        "stations": {},
        "level": "catálogo",
        "message": (f"{LEVEL_LABELS['catálogo']}: el EMSC publicó un M{ev['mag']} en {ev['place']}, "
                    f"a {dist} km de Medellín; las estaciones no lo detectaron"),
    }
    on_detection(det)


emsc_stream = EmscStream(on_emsc_event, note=hub.note)


def alive_stations():
    """Estaciones que enviaron datos en los últimos 2 minutos."""
    now = time.time()
    return [s for s, t in triggers.items() if t.last_packet and now - t.last_packet < 120]


def amplitudes(sta):
    """Amplitudes máximas del último disparo de una estación (para la magnitud)."""
    t = triggers.get(sta)
    return (t.onset, t.amps) if t and t.onset is not None else None


def make_associator():
    if config.ASOCIADOR == "bayesiano":
        from asociador import BayesAssociator
        log.info("Asociador bayesiano (JAPON.md)")
        return BayesAssociator(on_detection, on_update, alive=alive_stations, amps=amplitudes,
                               hasta=lambda s: triggers[s].last_sample if s in triggers else None)
    return Associator(on_detection, on_update)


assoc = make_associator()
# Todos los disparos, también los que no llegan a detección: con ellos se puede volver a
# pasar un periodo por cualquiera de los dos asociadores (tools/evaluar_asociador.py)
PICKS_LOG = store.DATA / "disparos.jsonl"
PICKS_PRUEBA_LOG = store.DATA / "disparos-prueba.jsonl"


def log_pick(sta, onset, ratio, archivo=None):
    try:
        store.DATA.mkdir(parents=True, exist_ok=True)
        with (archivo or PICKS_LOG).open("a", encoding="utf-8") as f:
            f.write(json.dumps({"station": sta, "onset": str(onset),
                                "ratio": round(float(ratio), 1)}) + "\n")
    except OSError:
        log.exception("No se pudo guardar el disparo de %s", sta)


def refresh_loop():
    """La magnitud y la sacudida siguen subiendo tras los disparos: recalcular la magnitud y
    la intensidad prevista en Medellín cada REFRESCO_S."""
    while True:
        time.sleep(config.REFRESCO_S)
        try:
            assoc.refresh()
        except Exception:
            log.exception("Error al recalcular la magnitud")


# ---------------------------------------------------------------------------- SeedLink
lat = latencia.Latencia()


def lejanas_activas():
    return config.ESTACIONES_LEJANAS if config.USAR_LEJANAS else {}


# Estaciones lejanas: su propio STA/LTA; los disparos van a lejanos.py, no al asociador
triggers_lejanas = {s: StationTrigger(s) for s in lejanas_activas() if s not in config.STATIONS}
ubicador_lejano = lejanos.Lejanos(lejanas={s: v for s, v in lejanas_activas().items()
                                           if s in triggers_lejanas})
magnitud_lejana = magnitud.MagnitudLejana()


def on_trace_lejana(trace, trig):
    sta = trace.stats.station
    try:
        onset = trig.add(trace)
    except Exception:
        log.exception("Error procesando %s", sta)
        return
    if onset:
        ubicador_lejano.disparo(sta, onset, trig.peak_ratio)
    elif trig.triggered and trig.onset is not None:
        ubicador_lejano.pico(sta, trig.onset, trig.peak_ratio)


def lejanas_vivas():
    now = time.time()
    return [s for s, t in triggers_lejanas.items() if t.last_packet and now - t.last_packet < 120]


def ubicar_lejano(det):
    """Ubicación (y magnitud) del sismo con las estaciones lejanas, si es un sismo lejano.
    Devuelve True si cambió."""
    picks = {s: UTCDateTime(v["onset"]) for s, v in det.get("stations", {}).items()
             if v["ratio"] >= config.MIN_RATIO and s in config.STATIONS}
    if not picks:
        return False
    loc = ubicador_lejano.ubicar(picks, UTCDateTime(), lejanas_vivas(), det.get("ubicacion"))
    mag = None
    if loc:
        amps = {}
        for s, t in picks.items():
            a = amplitudes(s)
            if a and abs(a[0] - t) < 1:
                amps[s] = a
        mag = magnitud_lejana.estimar(amps, type("L", (), loc), UTCDateTime())
        if mag:
            loc["magnitud"] = mag
    prev = det.get("ubicacion_lejana")
    clave = (lambda u: u and (u["lat"], u["lon"], u["depth"], tuple(u["lejanas"]),
                              (u.get("magnitud") or {}).get("valor")))
    if clave(prev) == clave(loc):
        return False
    if loc is None and prev:
        return False  # una vez ubicado lejos no se retira (los disparos viejos salen del búfer)
    det["ubicacion_lejana"] = loc
    m = f"M≈{mag['valor']} " if mag else ""
    hub.note(f"{det['id']}: sismo lejano {m}en {loc['region'] or ''} ({loc['lat']}, {loc['lon']}), "
             f"a {loc['distancia_medellin_km']} km de Medellín; estaciones lejanas "
             f"{', '.join(loc['lejanas'])}")
    return True


def lejanos_loop():
    """Vuelve a ubicar con las estaciones lejanas las detecciones recientes: sus disparos
    siguen llegando (en un sismo de Chile, Colombia lo registra antes que México)."""
    vistos = {}
    inicio, avisadas = time.time(), None
    while True:
        time.sleep(config.LEJANOS_CADA_S)
        ahora = UTCDateTime()
        # Cuántas estaciones lejanas mandan datos: al arrancar y cuando cambia en 5 o más
        vivas = len(lejanas_vivas())
        if time.time() - inicio > 90 and (avisadas is None or abs(vivas - avisadas) >= 5):
            hub.note(f"Estaciones lejanas con datos: {vivas} de {len(triggers_lejanas)}")
            avisadas = vivas
        with hub.lock:
            dets = [d for d in hub.detections.values()
                    if d.get("stations") and not d.get("test")
                    and ahora - UTCDateTime(d["first_onset"]) <= config.LEJANOS_SEGUIR_S]
        for det in dets:
            try:
                n = ubicador_lejano.candidatos(UTCDateTime(det["first_onset"]) - config.LEJANOS_ANTES_S, ahora)
                clave = (tuple(det["stations"]), sum(len(v) for v in n.values()),
                         int((ahora - UTCDateTime(det["first_onset"])) // 30))
                if vistos.get(det["id"]) == clave:
                    continue
                vistos[det["id"]] = clave
                if ubicar_lejano(det):
                    hub.upsert_detection(det, "update")
            except Exception:
                log.exception("Error al ubicar %s con las estaciones lejanas", det.get("id"))


def on_trace_prueba(trace, trig):
    """Estación en prueba: se mide su retraso y se guardan sus disparos, sin alertar."""
    sta = trace.stats.station
    if not trace.stats.channel.endswith("Z"):
        return
    lat.paquete(sta, trace.stats.starttime.timestamp, trace.stats.endtime.timestamp, time.time())
    was, was_peak = (trig.onset, trig.peak_ratio) if trig.triggered else (None, 0)
    try:
        onset = trig.add(trace)
    except Exception:
        log.exception("Error procesando %s", sta)
        return
    if was and (onset or not trig.triggered):
        log_pick(sta, was, trig.peak_ratio if trig.onset == was else was_peak, PICKS_PRUEBA_LOG)
    if onset and not trig.triggered:
        log_pick(sta, onset, trig.peak_ratio, PICKS_PRUEBA_LOG)


# Con varias fuentes, cada una llega por su propio hilo: las trazas se procesan de a una
_traza_lock = threading.Lock()


def on_trace(trace):
    with _traza_lock:
        _on_trace(trace)


def _on_trace(trace):
    sta = trace.stats.station
    trig = triggers.get(sta)
    if not trig:
        trig = triggers_prueba.get(sta)
        if trig:
            on_trace_prueba(trace, trig)
            return
        trig = triggers_lejanas.get(sta)
        if trig and trace.stats.channel.endswith("Z"):
            on_trace_lejana(trace, trig)
        return
    if trace.stats.channel.endswith("Z"):
        lat.paquete(sta, trace.stats.starttime.timestamp, trace.stats.endtime.timestamp,
                    time.time())
    was, was_peak = (trig.onset, trig.peak_ratio) if trig.triggered else (None, 0)
    try:
        onset = trig.add(trace)
    except Exception:
        log.exception("Error procesando %s", sta)
        return
    if was and (onset or not trig.triggered):  # el disparo anterior terminó
        log_pick(sta, was, trig.peak_ratio if trig.onset == was else was_peak)
    if onset and not trig.triggered:
        log_pick(sta, onset, trig.peak_ratio)  # empezó y terminó en el mismo paquete
    # Un error del asociador no debe subir al hilo del SeedLink: la reconexión vaciaría el
    # STA/LTA de todas las estaciones de esa fuente y el sistema quedaría ciego decenas de
    # segundos, justo durante un sismo
    try:
        if onset:
            log.info("Disparo %s %s (STA/LTA %.1f)", sta, onset, trig.peak_ratio)
            assoc.trigger(sta, onset, trig.peak_ratio)
        elif trig.triggered:
            assoc.peak(sta, trig.peak_ratio)
    except Exception:
        log.exception("Error del asociador con el disparo de %s", sta)


def streams_por_fuente():
    """{fuente: [(red, estación, selector)]}: cada estación se pide a un solo servidor."""
    out = {}

    def poner(sta, stream):
        fuente = config.FUENTE_DE.get(sta)
        if fuente in config.SERVIDORES:
            out.setdefault(fuente, []).append(stream)
    # Las tres componentes: la vertical dispara, las horizontales miden la sacudida
    for sta, (net, loc, cha, *_) in config.STATIONS.items():
        poner(sta, (net, sta, loc + cha[:2] + "?"))
    # De las de prueba y las lejanas solo la vertical
    for sta, (net, loc, cha, *_) in config.STATIONS_PRUEBA.items():
        if sta in triggers_prueba:
            poner(sta, (net, sta, loc + cha))
    for sta, (net, loc, cha, *_) in lejanas_activas().items():
        poner(sta, (net, sta, loc + cha))
    return out


def seedlink_loop(fuente, servidor, streams):
    delay = 5
    while True:
        hub.note(f"Conectando a {servidor} ({fuente}, {len(streams)} canales)")
        connected_at = time.time()
        try:
            SeedLinkClient(servidor, streams, on_trace).run()
        except Exception as e:
            hub.note(f"SeedLink {fuente} desconectado: {e}. Reintento en {delay} s")
        # Si la conexión duró, volver a empezar con espera corta
        delay = 5 if time.time() - connected_at > 300 else min(delay * 2, 300)
        time.sleep(delay)


# ------------------------------------------------- sismicidad de fondo del catálogo del SGC
_sgc_cache = {"at": 0.0, "generated": None, "rows": []}  # últimos SGC_BACKGROUND_MAX_DAYS días
_sgc_lock = threading.Lock()
SGC_FIELDS = ["lon", "lat", "depth", "mag", "time", "place", "status", "id"]


def refresh_sgc_background():
    """Consulta al SGC los últimos SGC_BACKGROUND_MAX_DAYS días (ventanas de 14 días, lo que
    admite la API biweekly) y los deja en memoria en formato compacto."""
    end = UTCDateTime()
    t = end - config.SGC_BACKGROUND_MAX_DAYS * 86400
    events = {}
    while t < end:
        t2 = min(t + 14 * 86400, end)
        for ev in sgc_consulta(t, t2):
            events[ev["id"]] = ev
        t = t2
    rows = sorted(([round(ev["lon"], 3), round(ev["lat"], 3), ev["depth"], ev["mag"],
                    ev["time"].isoformat()[:19] + "Z", ev["place"], ev["status"], ev["id"]]
                   for ev in events.values()), key=lambda r: r[4])
    with _sgc_lock:
        _sgc_cache.update(at=time.time(), generated=UTCDateTime(), rows=rows)
    log.info("Catálogo del SGC actualizado: %d sismos en %d días", len(rows), config.SGC_BACKGROUND_MAX_DAYS)


def sgc_background_loop():
    if not config.USE_SGC:
        log.info("SGC desactivado (config.USE_SGC): el mapa lo consultará desde el navegador")
        return
    while True:
        if sgc_disponible():
            try:
                refresh_sgc_background()
            except Exception as e:
                log.warning("No se pudo actualizar el catálogo del SGC: %s", e)
        time.sleep(config.SGC_BACKGROUND_REFRESH_S)


def sgc_background(days):
    """Sismos del catálogo del SGC de los últimos `days` días, desde la copia en memoria."""
    days = max(1, min(config.SGC_BACKGROUND_MAX_DAYS, int(days)))
    with _sgc_lock:
        empty = not _sgc_cache["generated"]
        failed_recently = time.time() - _sgc_cache.get("failed_at", 0) < 300
    if empty:
        # Primera vez, si la página pide antes que el hilo. Si acaba de fallar (p. ej. el SGC
        # bloquea esta IP), no reintentar con cada visita: el hilo lo reintenta a su ritmo.
        if failed_recently:
            raise RuntimeError("el catálogo del SGC no respondió hace poco; se reintentará")
        try:
            refresh_sgc_background()
        except Exception:
            with _sgc_lock:
                _sgc_cache["failed_at"] = time.time()
            raise
    with _sgc_lock:
        since = (UTCDateTime() - days * 86400).isoformat()[:19] + "Z"
        rows = [r for r in _sgc_cache["rows"] if r[4] >= since]
        return {"days": days, "generated": _sgc_cache["generated"],
                "refresh_s": config.SGC_BACKGROUND_REFRESH_S, "count": len(rows),
                "fields": SGC_FIELDS, "events": rows}


# ----------------------------------------------------------- avisos de GDACS (sismos grandes)
_gdacs = {"generated": None, "events": [], "seen": {}}  # seen: id -> nivel de alerta
_gdacs_lock = threading.Lock()


def gdacs_relevant(ev):
    """¿Avisar de este sismo? Alerta naranja/roja en el mundo, o cualquiera en la región."""
    r = config.REGION
    in_region = r["minlat"] <= ev["lat"] <= r["maxlat"] and r["minlon"] <= ev["lon"] <= r["maxlon"]
    return ev.get("alert") in config.GDACS_NOTIFY_LEVELS or in_region


def gdacs_loop():
    first = True
    while True:
        try:
            events = sources.gdacs(config.GDACS_DAYS)
            new = []
            with _gdacs_lock:
                for ev in events:
                    old = _gdacs["seen"].get(ev["id"])
                    if not first and old != ev["alert"]:  # nuevo, o cambió su nivel de alerta
                        new.append(ev)
                    _gdacs["seen"][ev["id"]] = ev["alert"]
                _gdacs.update(generated=UTCDateTime(), events=events)
            for ev in new:
                if gdacs_relevant(ev):
                    hub.note(f"GDACS: alerta {ev['alert']} · M{ev['mag']} {ev['name']} ({ev['time'][:16]} UTC)")
                    hub.publish("gdacs", ev)
            first = False
        except Exception as e:
            log.warning("No se pudo consultar GDACS: %s", e)
        time.sleep(config.GDACS_REFRESH_S)


def estado_usuarios():
    """Lo que muestra el visor de usuarios (/usuarios): perfiles, estado del servicio, márgenes
    por sitio y fuente con el retraso medido ahora, y la decisión en sombra de cada detección."""
    vivas = alive_stations()
    lats = lat.actuales()
    with hub.lock:
        dets = list(hub.detections.values())[::-1]
    campos = ("id", "first_onset", "detected_at", "level", "message", "ubicacion", "magnitud",
              "discarded", "test", "usuarios", "medellin")
    return {"sombra": True, "pruebas": config.PERMITIR_PRUEBAS,
            "aviso": ("Prototipo de investigación para pruebas con usuarios institucionales. "
                      "No es una alerta pública ni oficial; la información oficial es la del SGC "
                      "y, en Medellín, la del DAGRD."),
            "salud": usuarios.salud(vivas, lats, len(config.STATIONS)),
            "latencias": {s: lats.get(s) for s in config.STATIONS},
            "vivas": vivas, "latencia_defecto_s": config.LATENCIA_DEFECTO_S,
            "perfiles": [usuarios.publico(p) for p in usuarios.PERFILES],
            "margenes": {p["id"]: usuarios.margenes(p["sitio"], lats, vivas) for p in usuarios.PERFILES},
            "detecciones": [{k: d.get(k) for k in campos}
                            | {"catalogo": {n: {"mag": e.get("mag"), "place": e.get("place")}
                                            for n, e in (d.get("catalog") or {}).items()}}
                            for d in dets if d.get("stations")]}


def station_info():
    """Estado de cada estación junto con su red y ubicación (para la lista y el mapa)."""
    out = []
    for sta, (net, loc, cha, lat, lon) in config.STATIONS.items():
        out.append(dict(triggers[sta].status(), network=net, channel=f"{loc}.{cha}".lstrip("."),
                        caida=sta in vigilancia.caidas,
                        lat=lat, lon=lon, group=config.STATION_GROUPS.get(sta)))
    return out


vigilancia = Vigilancia()


def status_loop():
    while True:
        hub.publish("stations", station_info())
        for sta, cambio, edad in vigilancia.revisar({s: t.last_packet for s, t in triggers.items()}):
            if cambio == "caida":
                hub.note(f"Estación {sta} sin datos hace {edad // 60} min")
            else:
                hub.note(f"Estación {sta} volvió a mandar datos")
            hub.publish("estacion", {"station": sta, "estado": cambio, "edad_s": edad})
        time.sleep(5)


# ------------------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", cors=False):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if cors:
            self._cors_headers()
        self.end_headers()
        self.wfile.write(data)

    def _cors_headers(self):
        """Deja leer el GeoJSON solo a las páginas del visor (config.VISOR_ORIGINS)."""
        origin = self.headers.get("Origin") or ""
        if re.match(config.VISOR_ORIGINS, origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            # Chrome pide este permiso cuando una página pública llama a 127.0.0.1
            self.send_header("Access-Control-Allow-Private-Network", "true")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/sismos-detectados.geojson":
            # Antes de la primera detección real el archivo no existe: colección vacía.
            body = (store.GEOJSON.read_bytes() if store.GEOJSON.exists()
                    else '{"type": "FeatureCollection", "features": []}')
            self._send(200, body, "application/geo+json; charset=utf-8", cors=True)
        elif path == "/gdacs":
            with _gdacs_lock:
                data = {"generated": _gdacs["generated"], "days": config.GDACS_DAYS,
                        "notify_levels": config.GDACS_NOTIFY_LEVELS, "events": _gdacs["events"]}
            self._send(200, json.dumps(data, default=to_json, ensure_ascii=False))
        elif path == "/usuarios":
            # La sección de usuarios vive en la página principal
            self.send_response(302)
            self.send_header("Location", "/#usuarios")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/usuarios/estado":
            self._send(200, json.dumps(estado_usuarios(), default=to_json, ensure_ascii=False))
        elif path == "/fallas-gem.json":
            self._send(200, (STATIC / "fallas-gem.json").read_bytes(), "application/json; charset=utf-8")
        elif path == "/tiempos.js":
            self._send(200, (STATIC / "tiempos.js").read_bytes(), "text/javascript; charset=utf-8")
        elif path == "/sgc-sismos":
            days = parse_qs(urlparse(self.path).query).get("dias", ["30"])[0]
            if not config.USE_SGC:
                # La página lo consulta entonces directamente desde el navegador
                self._send(200, json.dumps({"available": False, "reason": "SGC desactivado en este servidor"}))
                return
            try:
                data = sgc_background(days)
            except Exception as e:
                log.warning("No se pudo consultar el catálogo del SGC: %s", e)
                self._send(502, json.dumps({"error": f"No se pudo consultar el SGC: {e}"}))
                return
            self._send(200, json.dumps(data, default=to_json, ensure_ascii=False))
        elif path == "/state":
            snap = hub.snapshot()
            snap["stations"] = station_info()
            snap["medellin"] = config.MEDELLIN
            snap["pruebas"] = config.PERMITIR_PRUEBAS
            self._send(200, json.dumps(snap, default=to_json, ensure_ascii=False))
        elif path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q = hub.subscribe()
            try:
                self.wfile.write(b": conectado\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                    except queue.Empty:
                        msg = ": ping\n\n"
                    if msg is None:
                        break  # expulsado por no leer a tiempo (Hub._cerrar)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                hub.unsubscribe(q)
        else:
            self._send(404, '{"error": "no encontrado"}')

    def do_POST(self):
        url = urlparse(self.path)
        if url.path == "/test":
            # Simula una detección. Con ?t=<hora UTC> busca un sismo pasado en los catálogos.
            # El cuerpo puede traer las estaciones: {"HEL": {"onset": ..., "ratio": ...}, ...}
            if not config.PERMITIR_PRUEBAS:
                self._send(403, '{"error": "pruebas apagadas en este servidor (SISMOALERT_PRUEBAS=1)"}')
                return
            qs = parse_qs(url.query)
            t = UTCDateTime(qs["t"][0]) if "t" in qs else UTCDateTime()
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            det = {
                "id": f"PRUEBA{t.strftime('%Y%m%d%H%M%S')}-{UTCDateTime().strftime('%H%M%S')}",
                "first_onset": t,
                "detected_at": UTCDateTime(),
                "test": True,
                "stations": body.get("stations") or {
                    "HEL": {"onset": str(t), "ratio": 20.0},
                    "RUS": {"onset": str(t + 20), "ratio": 12.0}},
            }
            Associator._set_level(det)
            on_detection(det)
            self._send(200, json.dumps({"ok": True, "id": det["id"]}))
        else:
            self._send(404, '{"error": "no encontrado"}')


def main():
    # Recuperar las detecciones guardadas para que la lista no se pierda al reiniciar
    saved = store.load_recent()
    with hub.lock:
        hub.detections = {d["id"]: d for d in saved}
    if saved:
        log.info("Cargadas %d detecciones guardadas en %s", len(saved), store.GEOJSON)
    for fuente, streams in streams_por_fuente().items():
        threading.Thread(target=seedlink_loop, args=(fuente, config.SERVIDORES[fuente], streams),
                         daemon=True).start()
    if hasattr(assoc, "refresh"):
        threading.Thread(target=refresh_loop, daemon=True).start()
    if triggers_lejanas:
        threading.Thread(target=lejanos_loop, daemon=True).start()
    emsc_stream.start()
    threading.Thread(target=sgc_background_loop, daemon=True).start()
    threading.Thread(target=cruce_tardio_loop, daemon=True).start()
    threading.Thread(target=gdacs_loop, daemon=True).start()
    threading.Thread(target=status_loop, daemon=True).start()
    server = ThreadingHTTPServer((config.HTTP_HOST, config.HTTP_PORT), Handler)
    server.daemon_threads = True
    hub.note(f"Página de alertas en http://{config.HTTP_HOST}:{config.HTTP_PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
