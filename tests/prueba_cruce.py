"""Pruebas sin red del cruce con los catálogos: por hora y ubicación, cruce tardío y duplicados.

Uso: python tests/prueba_cruce.py
Caso real: el M4,6 de Bagadó del 1-dic-2026 (130 km de Medellín, 112 km de profundidad). HEL y
RUS lo registraron, pero el EMSC lo publicó a los 53 min, cuando la búsqueda de 30 min ya había
terminado, y quedó además como "las estaciones no lo detectaron".
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from obspy import UTCDateTime as T  # noqa: E402

import server  # noqa: E402
import store  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


tmp = tempfile.mkdtemp()
store.DATA = Path(tmp)
store.GEOJSON = Path(tmp) / "sismos-detectados.geojson"
store._records = None

ahora = T()
origen = ahora - 3600  # hace una hora: la búsqueda de 30 min ya terminó
bagado = {"source": "EMSC", "id": "20261201_0000226", "time": origen, "lat": 5.348, "lon": -76.313,
          "depth": 111.6, "mag": 4.6, "magtype": "mb", "place": "COLOMBIA", "status": "M", "url": ""}


def deteccion(ubic):
    return {"id": "DET-BAGADO", "first_onset": origen + 23.5, "detected_at": origen + 34,
            "level": "alta", "message": "", "catalog": {}, "search": "terminada",
            "stations": {"PRV": {"onset": str(origen - 99), "ratio": 6.4},     # ruido, antes
                         "HEL": {"onset": str(origen + 23.5), "ratio": 30.0},
                         "RUS": {"onset": str(origen + 51.2), "ratio": 28.9}},
            "ubicacion": ubic}


# --- ubicación de la red mala (como la real: Honduras, 599 km): solo cuentan las llegadas
det = deteccion({"lat": 16.6, "lon": -86.0, "depth": 5, "origin": str(origen - 183),
                 "incertidumbre_km": 599})
m = server.best_match(det, [bagado])
check("con ubicación poco confiable cruza por las llegadas", m is not None)
check("el evento cruzado dice con qué se emparejó", m and m["cruce"]["ajuste_llegadas_s"] < 3, m and m.get("cruce"))

# --- ubicación buena y cercana: cruza y da la distancia entre epicentros
det_ok = deteccion({"lat": 5.6, "lon": -76.1, "depth": 100, "origin": str(origen + 2),
                    "incertidumbre_km": 40})
m = server.best_match(det_ok, [bagado])
check("con ubicación buena y cercana cruza", m is not None)
check("distancia entre epicentros ~37 km y origen -2 s",
      m and 30 <= m["cruce"]["distancia_epicentros_km"] <= 45 and m["cruce"]["diferencia_origen_s"] == -2.0,
      m and m.get("cruce"))

# --- ubicación buena pero en otro lado: el catálogo no es este sismo
det_lejos = deteccion({"lat": 9.5, "lon": -73.0, "depth": 10, "origin": str(origen),
                       "incertidumbre_km": 30})
check("con ubicación buena a 590 km no cruza", server.best_match(det_lejos, [bagado]) is None)
det_hora = deteccion({"lat": 5.4, "lon": -76.3, "depth": 100, "origin": str(origen + 120),
                      "incertidumbre_km": 30})
check("con origen 2 min distinto no cruza", server.best_match(det_hora, [bagado]) is None)

# --- cruce tardío por el websocket del EMSC y fusión del duplicado
det = deteccion({"lat": 16.6, "lon": -86.0, "depth": 5, "origin": str(origen - 183),
                 "incertidumbre_km": 599})
solo_cat = {"id": "EMSC-20261201_0000226", "first_onset": origen, "detected_at": origen + 3180,
            "stations": {}, "level": "catálogo", "message": "las estaciones no lo detectaron",
            "catalog": {"EMSC": dict(bagado, priority="informativa", distance_km=130, hypo_km=172)}}
server.hub.detections = {det["id"]: det, solo_cat["id"]: solo_cat}
server.active.clear()
server.on_emsc_event(dict(bagado), "create")
check("el EMSC tardío se pega a la detección cuya búsqueda ya terminó", "EMSC" in det["catalog"])
check("la entrada solo-catálogo queda fusionada", solo_cat.get("fusionada_en") == det["id"])
check("no se crea otra entrada solo-catálogo",
      not [d for d in server.hub.detections.values() if not d.get("stations") and not d.get("fusionada_en")])

# --- barrido periódico con USGS (sin red: catálogo simulado)
det2 = deteccion({"lat": 16.6, "lon": -86.0, "depth": 5, "origin": str(origen - 183),
                  "incertidumbre_km": 599})
det2["id"] = "DET-BAGADO-2"
server.hub.detections = {det2["id"]: det2}
usgs = dict(bagado, source="USGS", id="us6000ueu0")
server.catalog_sources = lambda: [("USGS", lambda a, b: [usgs])]
server.cruce_tardio()
check("el barrido tardío encuentra el sismo en el USGS", det2["catalog"].get("USGS", {}).get("id") == "us6000ueu0")

# --- pausa del SGC tras un 403
import urllib.error  # noqa: E402
def bloqueado(a, b):
    raise urllib.error.HTTPError("https://api.sgc.gov.co", 403, "Forbidden", {}, None)
server.sources.sgc_biweekly = bloqueado
server.config.USE_SGC = True
try:
    server.sgc_consulta(ahora - 60, ahora)
except urllib.error.HTTPError:
    pass
check("tras un 403 el SGC queda en pausa", not server.sgc_disponible())

print()
print("Todas las pruebas pasaron" if not failures else f"{len(failures)} pruebas fallaron")
sys.exit(1 if failures else 0)
