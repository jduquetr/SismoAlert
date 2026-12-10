"""Lo que de verdad tembló en cada sitio: intensidad y hora de cada cruce de umbral.

Los sitios son las estaciones de la red (config.STATIONS); Medellín es HEL (a 8 km). Para
cada sismo se baja la señal de las dos componentes horizontales (fuentes.py: SGC y
EarthScope), se quita la respuesta del sensor y, como Meier (2017), se toma la suma
vectorial de las horizontales. La MMI sale de la velocidad máxima (Worden et al., 2012, como ShakeMap 4) y se anota el
primer instante en que cruza cada nivel, de 1,5 a 7 cada 0,5 (para los umbrales y la
tolerancia de ±0,5).

Los sensores son de banda ancha: con sacudidas fuertes (MMI ≳ 6) pueden saturarse; se marca.
"""
import json
import os
import sys

from obspy import UTCDateTime

import config
from observada import NIVELES, medir_sitio

from .catalogo import clave, tiempo_p
from .fuentes import ClienteMixto

# El sitio principal de la evaluación (por omisión HEL, Medellín). Con
# SISMOALERT_SITIO_PRINCIPAL=BOG y SISMOALERT_SITIOS_EXTRA=BOG se evalúa Bogotá con la estación
# BOG aunque no sea parte de la red que se repasa (sus datos se miden aparte, como observación)
MEDELLIN = os.environ.get("SISMOALERT_SITIO_PRINCIPAL", config.LOCAL_STATION)
NOMBRE = os.environ.get("SISMOALERT_SITIO_NOMBRE", "Medellín")


def sitios():
    """{estación: (red, ubicación, canal vertical, lat, lon)}: las de la red y las de
    SISMOALERT_SITIOS_EXTRA (separadas por comas, del inventario red.json)."""
    out = dict(config.STATIONS)
    extra = [x.strip() for x in os.environ.get("SISMOALERT_SITIOS_EXTRA", "").split(",") if x.strip()]
    if extra:
        import red
        est = red.cargar()["estaciones"]
        for x in extra:
            e = est[x]
            out[x] = (e["red"], e["ubicacion"], e["canal"], e["lat"], e["lon"])
    return out


def fin_ventana(ev):
    """Hasta cuándo mirar: la S más lejana (≈1,8 veces la P) más 150 s de ondas superficiales."""
    tp = max(tiempo_p(ev, *v[3:5]) for v in sitios().values())
    return ev["time"] + min(1.8 * tp + 150, 900)


def _medir_sitio(trs, inv, ev, lat, lon):
    return medir_sitio(trs, inv, ev["time"], tiempo_p(ev, lat, lon))


def observar(ev, client, inv):
    """{sitio: medida o {"error": ...}} para un sismo."""
    t0 = ev["time"]
    bulk = [(net, s, loc or "--", cha[:2] + "?", t0 - 90, fin_ventana(ev))
            for s, (net, loc, cha, *_) in sitios().items()]
    st = client.get_waveforms_bulk(bulk)
    st.merge(method=1, fill_value=0)
    out = {}
    for s, (net, loc, cha, lat, lon) in sitios().items():
        trs = st.select(station=s, channel=cha[:2] + "?")
        try:
            out[s] = _medir_sitio(trs, inv, ev, lat, lon)
        except Exception as err:
            out[s] = {"error": f"{type(err).__name__}: {err}"[:200]}
    return out


def inventario(client):
    inv = None
    for s, (net, loc, cha, *_) in sitios().items():
        try:
            i = client.get_stations(network=net, station=s, location=loc or "--",
                                    channel=cha[:2] + "?", level="response")
            inv = i if inv is None else inv + i
        except Exception as err:
            print(f"  sin respuesta para {s}: {err}", file=sys.stderr)
    return inv


def medir(evs, path, client=None):
    """Mide (o lee de la caché, un JSON {sismo: {sitio: medida}}) la intensidad de cada sismo."""
    cache = json.load(open(path, encoding="utf-8")) if path and os.path.exists(path) else {}
    faltan = [e for e in evs if clave(e) not in cache]
    if faltan:
        client = client or ClienteMixto()
        inv = inventario(client)
        for i, e in enumerate(faltan, 1):
            try:
                cache[clave(e)] = observar(e, client, inv)
            except Exception as err:
                cache[clave(e)] = {"error": f"{type(err).__name__}: {err}"[:200]}
            if i % 10 == 0 or i == len(faltan):
                print(f"  intensidad observada: {i}/{len(faltan)}", file=sys.stderr)
                if path:
                    json.dump(cache, open(path, "w", encoding="utf-8"))
    return cache


def de_sitio(obs, ev, sitio):
    """Medida de un sitio para un sismo, o None si no hay (sin datos o con error)."""
    o = (obs.get(clave(ev)) or {}).get(sitio)
    return o if o and "error" not in o else None


def hora(cruce):
    return UTCDateTime(cruce) if cruce else None
