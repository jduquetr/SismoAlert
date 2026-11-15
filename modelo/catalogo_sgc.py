"""Baja el catálogo del SGC (ubicación, profundidad, magnitud, intensidad reportada) por tramos.

La API del SGC (api.sgc.gov.co/biweekly) responde vacío si se le pide más de unas dos semanas,
así que se pide de a 7 días y se junta en datos/catalogo_sgc.json (git lo ignora). Si el
archivo ya existe, solo se piden los días que faltan desde el último sismo guardado.

Uso: python -m modelo.catalogo_sgc [--desde 2026-01-01] [--hasta 2026-11-14]
"""
import argparse
import json
import sys
import time
import urllib.parse
from pathlib import Path

from obspy import UTCDateTime

import sources

ARCHIVO = Path(__file__).parent.parent / "datos" / "catalogo_sgc.json"
URL = "https://api.sgc.gov.co/biweekly/biweekly_earthquakes?"
TRAMO_S = 7 * 86400


def _tramo(t1, t2, intentos=4):
    """Sismos entre dos horas UTC. La API recibe hora de Colombia (UTC−5)."""
    fmt = "%Y-%m-%dT%H:%M:%S"
    q = dict(startdate=(t1 + sources.BOGOTA_OFFSET_S).strftime(fmt),
             enddate=(t2 + sources.BOGOTA_OFFSET_S).strftime(fmt))
    for i in range(intentos):
        try:
            d = sources._get_json(URL + urllib.parse.urlencode(q), timeout=90)
            break
        except Exception as err:
            if i == intentos - 1:
                raise
            print(f"  reintento tras {type(err).__name__}", file=sys.stderr)
            time.sleep(10 * (i + 1))
    out = []
    for f in (d or {}).get("features", []):
        p, (lon, lat, prof) = f["properties"], f["geometry"]["coordinates"]
        if p.get("type") not in (None, "earthquake") or p.get("mag") is None:
            continue
        out.append({"id": f["id"], "hora": p["utcTime"].replace(" ", "T") + "Z",
                    "lat": round(lat, 4), "lon": round(lon, 4), "prof": prof, "mag": p["mag"],
                    "tipo_mag": p.get("magType"), "lugar": p.get("place"),
                    "estaciones": p.get("nst"), "gap": p.get("gap"), "rms": p.get("rms"),
                    "sentido": p.get("felt") or 0, "cdi": p.get("cdi") or 0,
                    "mmi": p.get("mmi"), "estado": p.get("status")})
    return out


def bajar(desde, hasta):
    sismos = {}
    if ARCHIVO.exists():
        sismos = {s["id"]: s for s in json.loads(ARCHIVO.read_text(encoding="utf-8"))}
        if sismos:
            ultimo = UTCDateTime(max(s["hora"] for s in sismos.values()))
            primero = UTCDateTime(min(s["hora"] for s in sismos.values()))
            if primero <= desde + 30 * 86400:  # ya cubre el comienzo: solo lo nuevo
                desde = max(desde, ultimo - 86400)
    t = desde
    while t < hasta:
        t2 = min(t + TRAMO_S, hasta)
        nuevos = _tramo(t, t2)
        for s in nuevos:
            sismos[s["id"]] = s
        print(f"  {str(t)[:10]}: {len(nuevos)} sismos (total {len(sismos)})", file=sys.stderr)
        t = t2
    lista = sorted(sismos.values(), key=lambda s: s["hora"])
    ARCHIVO.parent.mkdir(exist_ok=True)
    ARCHIVO.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    return lista


def cargar():
    return json.loads(ARCHIVO.read_text(encoding="utf-8"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="2026-01-01")
    ap.add_argument("--hasta", default=None)
    a = ap.parse_args()
    lista = bajar(UTCDateTime(a.desde), UTCDateTime(a.hasta) if a.hasta else UTCDateTime())
    print(f"{len(lista)} sismos en {ARCHIVO}")
