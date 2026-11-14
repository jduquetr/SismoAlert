"""Genera estaciones_sgc.json: todas las estaciones de la red CM del SGC, para el modelo.

La rama SismoAlertMODEL modela cómo respondería la alerta si recibiera en tiempo real toda
la red del Servicio Geológico Colombiano, no solo las pocas que hoy llegan por EarthScope
(config.STATIONS). Este es el primer paso: saber qué estaciones hay, dónde están, qué sensor
tienen y de cuáles se puede bajar señal archivada para repasar sismos pasados.

Fuente: el servicio FDSN del SGC (sismo.sgc.gov.co:8080), nivel de canal. Entran las
estaciones sin fecha de cierre que tienen algún canal vertical abierto. De cada una se anota
el canal vertical de velocidad (banda ancha HH/BH o periodo corto EH; HL y EL son sismómetros
de baja ganancia) y el del acelerógrafo (HN), con su ubicación, muestreo y sensibilidad
(cuentas por m/s o por m/s²).

Que una estación esté en el inventario no garantiza que tenga señal: con --sonda se piden
30 s del archivo en cada fecha dada y se anota qué canales respondieron.

Uso:
  python tools/estaciones_sgc.py
  python tools/estaciones_sgc.py --sonda 2026-08-10T12:35:00 2026-11-10T15:00:00
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402

SGC = "http://sismo.sgc.gov.co:8080"
URL = SGC + "/fdsnws/station/1/query?network=CM&level=channel&format=text"
# Canal vertical preferido de cada clase de sensor, en este orden
VELOCIDAD = ("HH", "BH", "EH", "HL", "EL")
ACELERACION = ("HN",)
SONDA_S = 30


def _km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def _bajar(url, intentos=4):
    """Líneas de una consulta al SGC; el servidor a veces tarda en aceptar la conexión."""
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return r.read().decode("utf-8").splitlines()
        except OSError as err:
            if i == intentos - 1:
                raise
            print(f"  reintento tras {type(err).__name__}", file=sys.stderr)
            time.sleep(10 * (i + 1))


def inventario():
    """{estación: {lat, lon, elev, canales: [(ubicación, canal, unidades, hz, sensibilidad,
    sensor, desde)]}} con los canales verticales que siguen abiertos."""
    lineas = _bajar(URL)
    est, cerradas = {}, set()
    for linea in lineas:
        if linea.startswith("#") or not linea.strip():
            continue
        (_, sta, loc, cha, lat, lon, elev, _, _, _, sensor, escala, _, unidades, hz,
         desde, hasta) = linea.split("|")
        if hasta or not cha.endswith("Z"):
            cerradas.add(sta)
            continue
        e = est.setdefault(sta, {"lat": float(lat), "lon": float(lon), "elev": float(elev),
                                 "canales": []})
        e["canales"].append((loc, cha, unidades.upper(), float(hz), float(escala or 0),
                             sensor.strip(), desde[:10]))
    return est, len(cerradas - set(est))


def _preferido(canales, bandas, unidades):
    for banda in bandas:
        c = sorted(c for c in canales if c[1][:2] == banda and c[2] == unidades)
        if c:
            loc, cha, _, hz, escala, sensor, desde = c[0]
            return {"ubicacion": loc, "canal": cha, "hz": hz, "sensibilidad": escala,
                    "sensor": sensor, "desde": desde}
    return None


def sitios():
    """Nombre del lugar de cada estación (solo viene en el nivel de estación)."""
    filas = [x.split("|") for x in _bajar(URL.replace("level=channel", "level=station"))
             if x and not x.startswith("#")]
    return {f[1]: f[5].strip() for f in filas if not f[7]}


def sondear(fechas):
    """{fecha: {estación: [ubicación.canal, ...]}} con lo que entrega el archivo del SGC."""
    from obspy import UTCDateTime
    from obspy.clients.fdsn import Client
    c = Client(SGC, timeout=300, _discover_services=False, service_mappings={
        "dataselect": SGC + "/fdsnws/dataselect/1", "station": SGC + "/fdsnws/station/1"})
    out = {}
    for fecha in fechas:
        t = UTCDateTime(fecha)
        st = c.get_waveforms("CM", "*", "*", "??Z", t, t + SONDA_S)
        por = {}
        for tr in st:
            por.setdefault(tr.stats.station, set()).add(f"{tr.stats.location}.{tr.stats.channel}")
        out[fecha] = {s: sorted(v) for s, v in por.items()}
        print(f"  archivo en {fecha}: {len(por)} estaciones con señal", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sonda", nargs="*", default=[], metavar="FECHA",
                    help="fechas (UTC) en que se comprueba qué estaciones tienen señal archivada")
    args = ap.parse_args()
    inv, cerradas = inventario()
    nombres = sitios()
    sonda = sondear(args.sonda) if args.sonda else {}
    hoy = {s for s, v in config.STATIONS.items() if v[0] == "CM"}
    estaciones = {}
    for sta, e in sorted(inv.items()):
        vel = _preferido(e["canales"], VELOCIDAD, "M/S")
        acc = _preferido(e["canales"], ACELERACION, "M/S**2")
        if not vel and not acc:
            continue
        estaciones[sta] = {
            "lat": e["lat"], "lon": e["lon"], "elev": e["elev"], "sitio": nombres.get(sta, ""),
            "km_medellin": round(_km(*config.MEDELLIN, e["lat"], e["lon"])),
            "velocidad": vel, "aceleracion": acc,
            # Las que la alerta ya recibe hoy por EarthScope (config.STATIONS)
            "hoy": sta in hoy,
            "archivo": {f: v.get(sta, []) for f, v in sonda.items()},
        }
    out = {"fuente": URL, "red": "CM", "sondas": list(sonda), "estaciones": estaciones}
    path = os.path.join(os.path.dirname(__file__), "..", "estaciones_sgc.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    n_vel = sum(1 for e in estaciones.values() if e["velocidad"])
    n_acc = sum(1 for e in estaciones.values() if e["aceleracion"])
    print(f"{len(estaciones)} estaciones abiertas ({n_vel} con sismómetro, {n_acc} con "
          f"acelerógrafo; {cerradas} cerradas quedan fuera) -> {os.path.normpath(path)}")
    for f in sonda:
        con = [e for e in estaciones.values() if e["archivo"][f]]
        print(f"  con señal archivada en {f}: {len(con)}")


if __name__ == "__main__":
    main()
