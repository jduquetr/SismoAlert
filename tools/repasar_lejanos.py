"""Repasa la ubicación y la magnitud lejanas (lejanos.py, magnitud.MagnitudLejana) de
detecciones pasadas, con la señal real de las estaciones lejanas bajada de EarthScope.

Toma de decisiones.jsonl los disparos de cada detección (su última línea), baja la señal
vertical de las estaciones lejanas y de las de la red, la pasa por el mismo STA/LTA que en
vivo (detector.StationTrigger, en paquetes de 10 s), ubica a la hora de la última línea y
compara con el sismo del USGS si se da (--usgs).

Uso:
    python tools/repasar_lejanos.py --decisiones datos/decisiones.jsonl \
        --det DET20261130133854 [--usgs us6000uei4] [--cache CARPETA]
"""
import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

from obspy import Stream, UTCDateTime, read
from obspy.clients.fdsn import Client

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
import lejanos  # noqa: E402
import magnitud  # noqa: E402
from detector import StationTrigger  # noqa: E402
from ubicador import _distance_km  # noqa: E402

PAQUETE_S = 10


def ultima_linea(path, det_id):
    linea = None
    with open(path, encoding="utf-8") as f:
        for l in f:
            if det_id in l:
                d = json.loads(l)
                if d.get("id") == det_id:
                    linea = d
    return linea


def usgs(eid):
    url = f"https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&eventid={eid}"
    with urllib.request.urlopen(url, timeout=60) as r:
        f = json.loads(r.read())
    lon, lat, depth = f["geometry"]["coordinates"]
    p = f["properties"]
    return {"lat": lat, "lon": lon, "depth": depth, "mag": p["mag"], "place": p["place"],
            "time": UTCDateTime(p["time"] / 1000)}


def senal(cache, t0, t1, estaciones):
    path = cache / f"{t0.strftime('%Y%m%dT%H%M%S')}.mseed"
    if path.exists():
        return read(str(path))
    c = Client("EARTHSCOPE", timeout=180)
    bulk = [(net, sta, loc or "--", cha, t0, t1) for sta, (net, loc, cha, *_) in estaciones.items()]
    st = Stream()
    for i in range(0, len(bulk), 10):
        try:
            st += c.get_waveforms_bulk(bulk[i:i + 10])
        except Exception as e:
            print("sin datos:", [b[1] for b in bulk[i:i + 10]], e)
    cache.mkdir(parents=True, exist_ok=True)
    st.write(str(path), format="MSEED")
    return st


def disparar(st, sta):
    """Disparos [(onset, ratio máx)] y el StationTrigger, pasando la señal en paquetes."""
    tr = st.select(station=sta)
    if not len(tr):
        return [], None
    tr = tr.merge(method=1, fill_value="interpolate")[0]
    trig = StationTrigger(sta)
    picks = []
    t = tr.stats.starttime
    while t < tr.stats.endtime:
        trozo = tr.slice(t, t + PAQUETE_S - tr.stats.delta)
        t += PAQUETE_S
        if not trozo.stats.npts:
            continue
        onset = trig.add(trozo.copy())
        if onset:
            picks.append([onset, trig.peak_ratio])
        elif trig.triggered and picks and picks[-1][0] == trig.onset:
            picks[-1][1] = max(picks[-1][1], trig.peak_ratio)
    return picks, (trig, tr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisiones", required=True)
    ap.add_argument("--det", required=True, nargs="+")
    ap.add_argument("--usgs", nargs="*", default=[])
    ap.add_argument("--geojson", help="sismos-detectados.geojson: compara con el catálogo de cada detección")
    ap.add_argument("--cache", type=Path, default=Path(os.environ.get("TEMP", "/tmp")) / "repaso_lejanos")
    a = ap.parse_args()
    mag = magnitud.MagnitudLejana()
    catalogo = {}
    if a.geojson:
        for f in json.load(open(a.geojson, encoding="utf-8"))["features"]:
            c = (f["properties"].get("deteccion") or {}).get("catalog") or {}
            if c:
                e = c.get("USGS") or c.get("SGC") or next(iter(c.values()))
                catalogo[f["id"]] = {"lat": e["lat"], "lon": e["lon"], "depth": e["depth"],
                                     "mag": e["mag"], "place": e["place"], "time": UTCDateTime(e["time"])}
    resumen = []
    for k, det_id in enumerate(a.det):
        d = ultima_linea(a.decisiones, det_id)
        if not d:
            print(det_id, "no está en", a.decisiones)
            continue
        red = {s: UTCDateTime(v["onset"]) for s, v in d["estaciones"].items()
               if v["ratio"] >= config.MIN_RATIO and s in config.STATIONS}
        ahora = UTCDateTime(d["emitida"])
        primero = min(red.values())
        t0, t1 = primero - config.LEJANOS_ANTES_S - 120, ahora + 60
        st = senal(a.cache, t0, t1, {**config.ESTACIONES_LEJANAS, **config.STATIONS})
        u = lejanos.Lejanos()
        vivas = []
        for sta in config.ESTACIONES_LEJANAS:
            picks, _ = disparar(st, sta)
            if st.select(station=sta):
                vivas.append(sta)
            for onset, ratio in picks:
                if onset <= ahora:
                    u.disparo(sta, onset, ratio)
        loc = u.ubicar(red, ahora, vivas, d.get("ubicacion"))
        print(f"\n== {det_id}: red {', '.join(red)}; {len(vivas)} estaciones lejanas con señal")
        print("   red (ubicador):", {k2: d["ubicacion"][k2] for k2 in ("lat", "lon", "depth")} if d.get("ubicacion") else None,
              "M", (d.get("magnitud") or {}).get("valor"))
        if loc:
            amps = {}
            for sta, t in red.items():
                tr = st.select(station=sta)
                if len(tr):
                    tr = tr.merge(method=1, fill_value="interpolate")[0]
                    amps[sta] = (t, magnitud.medir(tr, t))
            m = mag.estimar(amps, type("L", (), loc), ahora + 10 ** 6) if mag.ok else None
            print(f"   lejana: ({loc['lat']}, {loc['lon']}) {loc['depth']} km, ±{loc['incertidumbre_km']} km, "
                  f"{loc['region']}, origen {loc['origin']}; lejanas {loc['lejanas']}")
            print("   residuos:", loc["residuos_s"])
            print("   magnitud lejana:", m)
            if m:
                loc["magnitud"] = m
        else:
            print("   sin ubicación lejana")
        e = usgs(a.usgs[k]) if k < len(a.usgs) and a.usgs[k] else catalogo.get(det_id)
        fila = [det_id, "sí" if loc else "no", None, None, e and e["mag"], e and e["place"]]
        if e:
            print(f"   catálogo: M{e['mag']} {e['place']} ({e['lat']}, {e['lon']}) {e['depth']} km, {e['time']}")
            if d.get("ubicacion"):
                fila[2] = round(float(_distance_km(e["lat"], e["lon"], d["ubicacion"]["lat"], d["ubicacion"]["lon"])))
            if loc:
                err = float(_distance_km(e["lat"], e["lon"], loc["lat"], loc["lon"]))
                fila[3] = round(err)
                print(f"   error de la ubicación lejana: {err:.0f} km; origen {UTCDateTime(loc['origin']) - e['time']:+.1f} s")
        resumen.append(fila)
    print("\nid | ubicación lejana | error red (km) | error lejana (km) | M catálogo | lugar")
    for f in resumen:
        print(" | ".join(str(x) for x in f))


if __name__ == "__main__":
    main()
