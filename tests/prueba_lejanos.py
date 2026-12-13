"""Pruebas sin red de los sismos lejanos: catálogo, ubicación (lejanos.py) y magnitud.

Uso: python tests/prueba_lejanos.py
Los disparos son la P de IASP91 más un retraso como el de nuestros disparos STA/LTA.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from obspy import UTCDateTime as T  # noqa: E402

import config  # noqa: E402
import lejanos  # noqa: E402
import server  # noqa: E402
import sources  # noqa: E402
import traveltime  # noqa: E402
from ubicador import _distance_km  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def km(a, b):
    return float(_distance_km(a[0], a[1], b[0], b[1]))


def llegadas(lat, lon, depth, origin, estaciones, retraso=2.0):
    coords = {**config.STATIONS, **config.ESTACIONES_LEJANAS}
    return {s: origin + traveltime.p_time(km((lat, lon), coords[s][3:5]), depth) + retraso
            for s in estaciones}


# ---------------------------------------------------------------- A: catálogo
chiapas = {"id": "us6000uei4", "time": T("2026-11-30T13:36:01.655Z"), "lat": 16.4862,
           "lon": -93.5133, "depth": 145.1, "mag": 6.8, "place": "Nuevo México, Mexico"}
check("Chiapas es lejano (fuera de REGION)", sources.lejano(chiapas))
check("un M4 lejano no se busca", not sources.lejano(dict(chiapas, mag=4.0)))
check("un sismo de Colombia no es lejano", not sources.lejano(dict(chiapas, lat=6.8, lon=-73.1)))
check("la P llega más allá de 4.000 km con tabla", 760 <= traveltime.p_time(10000, 0) <= 800,
      f"{traveltime.p_time(10000, 0):.0f}")

det = {"id": "DET20261130133854", "first_onset": T("2026-11-30T13:38:54.64Z"),
       "stations": {"PRV": {"onset": "2026-11-30T13:38:54.64Z", "ratio": 19.4},
                    "SMAR": {"onset": "2026-11-30T13:40:20.44Z", "ratio": 20.4},
                    "HEL": {"onset": "2026-11-30T13:40:29.22Z", "ratio": 14.3},
                    "URI": {"onset": "2026-11-30T13:40:39.61Z", "ratio": 20.2},
                    "RUS": {"onset": "2026-11-30T13:40:50.65Z", "ratio": 26.8}}}
check("Chiapas cae en la ventana de la detección", server.in_window(det, chiapas))
check("Chiapas explica los disparos", server.arrival_misfit(det, chiapas) is not None)

# El M5,2 profundo de Argentina del 28-nov: la regla de alcance lo descarta, pero coincide
# con la ubicación lejana de la detección
arg = {"id": "us-arg", "time": T("2026-11-28T02:25:05.5Z"), "lat": -24.299, "lon": -67.236,
       "depth": 174.6, "mag": 5.2, "place": "San Antonio de los Cobres, Argentina"}
det_arg = {"id": "DET20261128023110", "first_onset": T("2026-11-28T02:31:10Z"),
           "stations": {"HEL": {"onset": "2026-11-28T02:31:10Z", "ratio": 9}}}
check("sin ubicación lejana no se empareja", server.arrival_misfit(det_arg, arg) is None)
det_arg["ubicacion_lejana"] = {"lat": -24.0, "lon": -68.0, "origin": "2026-11-28T02:25:10Z"}
check("con ubicación lejana sí", server.arrival_misfit(det_arg, arg) is not None)
check("pero no otro sismo lejano a otra hora",
      server.arrival_misfit(det_arg, dict(arg, time=arg["time"] - 120)) is None)

llamadas = []


def falso(start, end, region=None, minmag=None):
    llamadas.append((start, region, minmag))
    return [chiapas] if region else []


evs = sources.con_lejanos(falso)(det["first_onset"] - 300, det["first_onset"] + 200)
check("con_lejanos agrega el lejano", [e["id"] for e in evs] == ["us6000uei4"])
check("y lo busca desde LEJANOS_ANTES_S antes",
      abs((det["first_onset"] - llamadas[1][0]) - config.LEJANOS_ANTES_S) < 1)

# ---------------------------------------------------------------- B: ubicación lejana
red = ["PRV", "SMAR", "HEL", "URI", "RUS"]
o = T("2026-11-30T13:36:01")
todas = llegadas(16.49, -93.51, 145, o, red + list(config.ESTACIONES_LEJANAS))
u = lejanos.Lejanos()
for s in config.ESTACIONES_LEJANAS:
    u.disparo(s, todas[s], 20)
# ruido: disparos que no son del sismo
u.disparo("LCO", o + 30, 12)
u.disparo("BBGH", o + 400, 15)
ahora = max(todas.values()) + 30
loc = u.ubicar({s: todas[s] for s in red}, ahora,
               ubicacion_red={"lat": 11.8, "lon": -85.6})
check("ubica el sintético de Chiapas", loc is not None)
if loc:
    err = km((loc["lat"], loc["lon"]), (16.49, -93.51))
    check("a menos de 100 km", err < 100, f"{err:.0f} km")
    check("con origen a ±5 s", abs(T(loc["origin"]) - o) < 5, f"{T(loc['origin']) - o:+.1f} s")
    # LCO y BBGH tienen un disparo de ruido además del del sismo: se toma el del sismo
    check("se elige el disparo del sismo y no el ruido",
          all(abs(loc["residuos_s"].get(s, 99)) < 5 for s in ("LCO", "BBGH")),
          {s: loc["residuos_s"].get(s) for s in ("LCO", "BBGH")})
    check("nombre de la región", "MEXICO" in (loc["region"] or "").upper(), loc["region"])

# Con solo la red (sin disparos lejanos) no hay ubicación lejana
u2 = lejanos.Lejanos()
check("sin estaciones lejanas no inventa", u2.ubicar({s: todas[s] for s in red}, ahora) is None)

# Sismo de Santander que también registran Panamá y Costa Rica: la red ya lo ubica bien
o2 = T("2026-11-28T15:20:57")
sant = llegadas(6.8, -73.1, 150, o2, ["RUS", "HEL", "OCA", "BCIP", "HDC", "DRK0"])
u3 = lejanos.Lejanos()
for s in ("BCIP", "HDC", "DRK0"):
    u3.disparo(s, sant[s], 10)
r3 = u3.ubicar({s: sant[s] for s in ("RUS", "HEL", "OCA")}, max(sant.values()) + 60,
               ubicacion_red={"lat": 6.8, "lon": -73.0})
check("no repite la ubicación de un sismo que la red ya ubica", r3 is None,
      r3 and f"{r3['lat']}, {r3['lon']}")

if failures:
    print(f"\n{len(failures)} pruebas fallaron")
    sys.exit(1)
print("\nTodas las pruebas pasaron")
