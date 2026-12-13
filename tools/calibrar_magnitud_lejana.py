"""Calibra la magnitud de los sismos lejanos con la amplitud de la P en nuestras estaciones.

La magnitud de magnitud.json se calibró con sismos de hasta 1.500 km y se usa solo con las
estaciones a menos de MAGNITUD_MAX_KM (700 km) del epicentro. Para un sismo grande lejano
(el M6,8 de Chiapas del 30-nov-2026, a 1.800-2.400 km de nuestras estaciones) no queda
ninguna, y con la ubicación equivocada daba M4,4. Aquí se ajusta, como en magnitud.json,

    M = a·log10(A) + b·log10(Δ) + c + corrección de la estación,

con A la amplitud máxima del desplazamiento vertical (0,2-5 Hz, magnitud.medir) en los
primeros LEJANA_VENTANA_S segundos desde la P y Δ la distancia epicentral (km), con sismos del
USGS de M>=5 en REGION_LEJANA registrados a LEJANA_MIN_KM-LEJANA_MAX_KM de las estaciones.

1. Pide al USGS los sismos de los últimos DIAS días.
2. Baja de EarthScope la señal de cada estación alrededor de la P teórica (IASP91), con
   caché en --cache para repetir el ajuste sin bajar nada.
3. Ajusta a, b, c por mínimos cuadrados (cada medio grado de magnitud con el mismo peso) y la
   corrección de cada estación como la mediana de sus residuos.
4. Valida con el 25 % más reciente, con la magnitud del sismo como la calcula el sistema
   (mediana de las estaciones) y la ubicación del catálogo.

Escribe magnitud_lejana.json (lo usa magnitud.py). Uso:
    python tools/calibrar_magnitud_lejana.py --cache CARPETA [--dias 730] [--solo-ajustar]
"""
import argparse
import collections
import csv
import io
import json
import os
import sys
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from obspy import UTCDateTime, read
from obspy.clients.fdsn import Client

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
import magnitud  # noqa: E402
from calibrar_magnitud import SNR_MIN, sensibilidades  # noqa: E402
from ubicador import TiemposP, _distance_km  # noqa: E402

ANTES_S, DESPUES_S = 40, 20 + config.LEJANA_VENTANA_S


def eventos_usgs(dias):
    t1 = UTCDateTime()
    r = config.REGION_LEJANA
    q = dict(format="csv", starttime=str((t1 - dias * 86400).date), endtime=str(t1.date),
             minlatitude=r["minlat"], maxlatitude=r["maxlat"], minlongitude=r["minlon"],
             maxlongitude=r["maxlon"], minmagnitude=5, orderby="time-asc")
    url = "https://earthquake.usgs.gov/fdsnws/event/1/query?" + urllib.parse.urlencode(q)
    with urllib.request.urlopen(url, timeout=120) as resp:
        rows = list(csv.DictReader(io.StringIO(resp.read().decode())))
    return [{"id": r["id"], "time": r["time"], "lat": float(r["latitude"]),
             "lon": float(r["longitude"]), "depth": float(r["depth"] or 10),
             "mag": float(r["mag"]), "magType": r["magType"]} for r in rows]


def a_distancia(ev):
    """Estaciones a distancia de calibrar: {estación: distancia epicentral (km)}."""
    out = {}
    for sta, (net, loc, cha, lat, lon) in config.STATIONS.items():
        d = float(_distance_km(ev["lat"], ev["lon"], lat, lon))
        if config.LEJANA_MIN_KM <= d <= config.LEJANA_MAX_KM:
            out[sta] = d
    return out


def descargar(cache, dias):
    cache.mkdir(parents=True, exist_ok=True)
    sens_path = cache / "sensibilidad.json"
    if not sens_path.exists():
        sens_path.write_text(json.dumps(sensibilidades(Client("EARTHSCOPE", timeout=120)), indent=1))
    evs = [e for e in eventos_usgs(dias) if a_distancia(e)]
    (cache / "eventos.json").write_text(json.dumps(evs))
    print(f"{len(evs)} sismos con alguna estación a {config.LEJANA_MIN_KM}-{config.LEJANA_MAX_KM} km",
          flush=True)
    tp = TiemposP()
    local = threading.local()

    def uno(ev):
        path = cache / f"{ev['id']}.mseed"
        if path.exists():
            return
        if not hasattr(local, "c"):
            local.c = Client("EARTHSCOPE", timeout=120)
        t0 = UTCDateTime(ev["time"])
        bulk = []
        for sta, d in a_distancia(ev).items():
            net, loc, cha = config.STATIONS[sta][:3]
            p = t0 + float(tp(d, ev["depth"]))
            bulk.append((net, sta, loc or "--", cha, p - ANTES_S, p + DESPUES_S))
        try:
            st = local.c.get_waveforms_bulk(bulk)
        except Exception:  # sin datos para ese sismo
            st = None
        if st:
            st.write(str(path), format="MSEED")
        else:
            path.write_bytes(b"")

    with ThreadPoolExecutor(6) as ex:
        for i, _ in enumerate(ex.map(uno, evs)):
            if i % 50 == 0:
                print(f"{i}/{len(evs)} sismos", flush=True)


def medir(cache):
    tp = TiemposP()
    w = config.LEJANA_VENTANA_S
    rows = []
    for ev in json.loads((cache / "eventos.json").read_text()):
        path = cache / f"{ev['id']}.mseed"
        if not path.exists() or not path.stat().st_size:
            continue
        t0 = UTCDateTime(ev["time"])
        st = read(str(path))
        st.merge(method=1, fill_value="interpolate")
        dist = a_distancia(ev)
        for tr in st:
            sta = tr.stats.station
            if sta not in dist:
                continue
            p = t0 + float(tp(dist[sta], ev["depth"]))
            if tr.stats.starttime > p - 30 or tr.stats.endtime < p + w:
                continue
            rows.append({"id": ev["id"], "mag": ev["mag"], "lat": ev["lat"], "lon": ev["lon"],
                         "depth": ev["depth"], "sta": sta, "dist": dist[sta], "p": p,
                         "amps": magnitud.medir(tr, p, (w,))})
    return rows


def utiles(rows):
    w = config.LEJANA_VENTANA_S
    return [r for r in rows if r["amps"]["desp"].get(w, 0) >= SNR_MIN * r["amps"]["ruido"]["desp"] > 0]


def ajustar(rows, sens):
    w = config.LEJANA_VENTANA_S
    ok = utiles(rows)
    X = np.array([[np.log10(r["amps"]["desp"][w] / sens[r["sta"]]), np.log10(r["dist"]), 1]
                  for r in ok])
    y = np.array([r["mag"] for r in ok])
    nbin = collections.Counter(int(m * 2) for m in y)
    sw = np.sqrt([1 / nbin[int(m * 2)] for m in y])
    coef, *_ = np.linalg.lstsq(X * sw[:, None], y * sw, rcond=None)
    res = y - X @ coef
    corr = {}
    for sta in config.STATIONS:
        rs = [e for e, r in zip(res, ok) if r["sta"] == sta]
        if len(rs) >= 5:
            corr[sta] = round(float(np.median(rs)), 2)
    res_c = np.array([e - corr.get(r["sta"], 0) for e, r in zip(res, ok)])
    return {"medidas": len(ok), "sismos": len({r["id"] for r in ok}),
            "a": round(float(coef[0]), 3), "b": round(float(coef[1]), 3),
            "c": round(float(coef[2]), 3), "sigma": round(float(res_c.std()), 2),
            "correccion": corr}


def bloque(rows, sens):
    return {"ventana_s": config.LEJANA_VENTANA_S, "min_km": config.LEJANA_MIN_KM,
            "max_km": config.LEJANA_MAX_KM, "sensibilidad": sens, **ajustar(rows, sens)}


def validar(rows, sens, frac=0.75):
    """[(magnitud de catálogo, error)] del 25 % más reciente, ajustando con el resto."""
    ids = list(dict.fromkeys(r["id"] for r in rows))
    corte = set(ids[:int(len(ids) * frac)])
    tmp = Path(os.environ.get("TEMP", "/tmp")) / "magnitud_lejana_validacion.json"
    tmp.write_text(json.dumps(bloque([r for r in rows if r["id"] in corte], sens)))
    m = magnitud.MagnitudLejana(tmp)
    out = []
    for ev in ids[int(len(ids) * frac):]:
        rs = [r for r in utiles(rows) if r["id"] == ev]
        if not rs:
            continue
        amps = {r["sta"]: (r["p"], r["amps"]) for r in rs}
        loc = type("Loc", (), {"lat": rs[0]["lat"], "lon": rs[0]["lon"], "depth": rs[0]["depth"]})
        est = m.estimar(amps, loc, max(r["p"] for r in rs) + 10 ** 6)
        if est:
            out.append((rs[0]["mag"], est["valor"] - rs[0]["mag"]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True, type=Path)
    ap.add_argument("--dias", type=int, default=730)
    ap.add_argument("--solo-ajustar", action="store_true")
    a = ap.parse_args()
    if not a.solo_ajustar:
        descargar(a.cache, a.dias)
    sens = json.loads((a.cache / "sensibilidad.json").read_text())
    rows = medir(a.cache)
    out = {"fuente": f"USGS M>=5 en REGION_LEJANA, {a.dias} días hasta {UTCDateTime().date}; "
                     "señal de EarthScope", **bloque(rows, sens)}
    print(f"desp {out['ventana_s']} s, {out['min_km']}-{out['max_km']} km: "
          f"M = {out['a']:.2f}·log10(A) + {out['b']:.2f}·log10(Δ) + {out['c']:.2f}"
          f"  ({out['medidas']} medidas de {out['sismos']} sismos, sigma {out['sigma']})")
    res = validar(rows, sens)
    mags, errs = np.array([m for m, _ in res]), np.array([e for _, e in res])
    val = {"sismos": len(errs), "sesgo": round(float(errs.mean()), 2),
           "desviacion": round(float(errs.std()), 2),
           "dentro_05": round(float((abs(errs) <= 0.5).mean()), 2), "por_magnitud": {}}
    for lo, hi in ((5, 5.5), (5.5, 6), (6, 6.5), (6.5, 7), (7, 10)):
        k = (mags >= lo) & (mags < hi)
        if k.any():
            val["por_magnitud"][f"M{lo}-{hi}"] = {"sismos": int(k.sum()),
                                                  "sesgo": round(float(errs[k].mean()), 2)}
    out["validacion"] = val
    print("validación (último 25 %):", json.dumps(val, ensure_ascii=False))
    path = Path(__file__).parent.parent / "magnitud_lejana.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"-> {path.resolve()}")


if __name__ == "__main__":
    main()
