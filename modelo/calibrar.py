"""Calibra el modelo con lo que SismoAlert ha observado: retardo del disparo, probabilidad de
que una estación dispare y retraso de los datos.

Cruza el catálogo del SGC (modelo/catalogo_sgc.py) con todos los disparos del servidor
(datos/disparos.jsonl) y con el retraso medido de los paquetes (datos/latencia.jsonl), y
escribe modelo/calibracion.json:

- retardo_disparo_s, sigma_disparo_s: disparo STA/LTA menos P teórica (IASP91, traveltime.py)
  en los disparos fuertes que encajan con un sismo del SGC.
- deteccion: P(disparo fuerte) = logística(a + b·M + c·log10(R hipocentral)), ajustada con
  cada par sismo-estación del periodo de los disparos (estaciones de la red CM con sismómetro).
- latencia_s: por estación, mediana de (llegada al servidor − primera muestra del paquete).
- latencia_paquete: por estación, [duración del paquete, viaje mediano, viaje p90] en s, para
  sortear el retraso alrededor de latencia_s.

Uso: python -m modelo.calibrar [--solo-paquetes]
"""
import bisect
import collections
import json
import math
from pathlib import Path

import numpy as np
from obspy import UTCDateTime

import config
import sources
import traveltime
from modelo import catalogo_sgc

DATOS = Path(__file__).parent.parent / "datos"
SALIDA = Path(__file__).parent / "calibracion.json"
RES_MIN_S, RES_MAX_S = -10, 15   # como evaluacion/catalogo.py
MAG_MIN = 2.0
R_MAX_KM = 1500


def _logistica(X, y, iteraciones=50):
    """Regresión logística por Newton; X ya trae la columna de unos."""
    w = np.zeros(X.shape[1])
    for _ in range(iteraciones):
        p = 1 / (1 + np.exp(-X @ w))
        H = X.T @ (X * (p * (1 - p))[:, None]) + 1e-6 * np.eye(X.shape[1])
        w = w + np.linalg.solve(H, X.T @ (y - p))
    return w


def paquetes():
    """Dispersión del retraso de los datos, para sortearlo (simular.latencia).

    Por estación, medianas horarias de datos/latencia.jsonl: duración del paquete (el disparo
    cae en cualquier punto de él) y viaje típico y p90 del paquete hasta el servidor.
    latencia_paquete_cm: lo mismo para la red CM, para las estaciones que no se han medido.
    """
    por = collections.defaultdict(list)
    for linea in open(DATOS / "latencia.jsonl", encoding="utf-8"):
        x = json.loads(linea)
        if x.get("viaje_s") and x.get("viaje_p90_s") and x.get("duracion_s"):
            por[x["estacion"]].append((x["duracion_s"], x["viaje_s"], x["viaje_p90_s"]))
    paq = {s: [round(float(np.median([f[k] for f in v])), 1) for k in range(3)]
           for s, v in sorted(por.items())}
    cm = [v for s, v in paq.items() if config.STATIONS.get(s, ("",))[0] == "CM"]
    return {"latencia_paquete": paq,
            "latencia_paquete_cm": [round(float(np.median([f[k] for f in cm])), 1) for k in range(3)]}


def calibrar():
    disparos = collections.defaultdict(list)  # estación -> [(t, ratio)]
    for linea in open(DATOS / "disparos.jsonl", encoding="utf-8"):
        d = json.loads(linea)
        disparos[d["station"]].append((UTCDateTime(d["onset"]).timestamp, d["ratio"]))
    for v in disparos.values():
        v.sort()
    t0 = min(v[0][0] for v in disparos.values())
    t1 = max(v[-1][0] for v in disparos.values())
    estaciones = [s for s, v in config.STATIONS.items() if v[0] == "CM" and s in disparos]

    filas, residuos = [], []
    for ev in catalogo_sgc.cargar():
        t = UTCDateTime(ev["hora"]).timestamp
        if not (t0 <= t <= t1 - 600) or ev["mag"] < MAG_MIN:
            continue
        for s in estaciones:
            lat, lon = config.STATIONS[s][3:5]
            d = sources.distance_km(lat, lon, ev["lat"], ev["lon"])
            r = math.hypot(d, ev["prof"] or 0)
            if r > R_MAX_KM:
                continue
            tp = t + traveltime.p_time(d, ev["prof"])
            ts = [x[0] for x in disparos[s]]
            i = bisect.bisect_left(ts, tp + RES_MIN_S)
            fuerte = 0
            while i < len(ts) and ts[i] <= tp + RES_MAX_S:
                if disparos[s][i][1] >= config.MIN_RATIO:
                    fuerte = 1
                    residuos.append(ts[i] - tp)
                    break
                i += 1
            filas.append((ev["mag"], math.log10(max(r, 1)), fuerte, s))

    M = np.array([f[0] for f in filas]); L = np.array([f[1] for f in filas])
    y = np.array([f[2] for f in filas], dtype=float)
    a, b, c = _logistica(np.column_stack([np.ones_like(M), M, L]), y)
    por_estacion = {s: [int(sum(1 for f in filas if f[3] == s)),
                        int(sum(f[2] for f in filas if f[3] == s))] for s in estaciones}

    lat_ = collections.defaultdict(list)
    for linea in open(DATOS / "latencia.jsonl", encoding="utf-8"):
        x = json.loads(linea)
        lat_[x["estacion"]].append(x["retraso_s"])
    latencia = {s: round(float(np.median(v)), 1) for s, v in sorted(lat_.items())}
    cm = [v for s, v in latencia.items() if config.STATIONS.get(s, ("",))[0] == "CM"]

    res = np.array(residuos)
    out = {
        "periodo_disparos": [str(UTCDateTime(t0))[:10], str(UTCDateTime(t1))[:10]],
        "retardo_disparo_s": round(float(np.median(res)), 2),
        "sigma_disparo_s": round(float(1.4826 * np.median(np.abs(res - np.median(res)))), 2),
        "disparos_que_encajan": int(len(res)),
        "deteccion": {"a": round(float(a), 3), "b_mag": round(float(b), 3),
                      "c_log10_r": round(float(c), 3), "pares": int(len(y)),
                      "disparos": int(y.sum()), "por_estacion": por_estacion},
        "latencia_s": latencia,
        "latencia_cm_mediana_s": round(float(np.median(cm)), 1),
        **paquetes(),
    }
    SALIDA.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")

    # comprobación: fracción observada y prevista por casillas de magnitud y distancia
    p = 1 / (1 + np.exp(-(a + b * M + c * L)))
    print("M        R(km)      pares  observado  modelo")
    for m1, m2 in ((2, 3), (3, 4), (4, 5), (5, 8)):
        for r1, r2 in ((0, 100), (100, 200), (200, 400), (400, 800), (800, 1500)):
            k = (M >= m1) & (M < m2) & (10 ** L >= r1) & (10 ** L < r2)
            if k.sum() >= 5:
                print(f"{m1}-{m2}   {r1:5d}-{r2:<5d} {k.sum():6d}   {y[k].mean():6.2f}   {p[k].mean():6.2f}")
    return out


if __name__ == "__main__":
    import sys
    if "--solo-paquetes" in sys.argv:   # agrega la dispersión sin rehacer el resto
        cal = json.loads(SALIDA.read_text(encoding="utf-8"))
        cal.update(paquetes())
        SALIDA.write_text(json.dumps(cal, indent=1, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(paquetes(), indent=1))
    else:
        print(json.dumps(calibrar(), indent=1, ensure_ascii=False))
