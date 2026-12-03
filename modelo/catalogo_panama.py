"""Sismos de Panamá del USGS, que el catálogo del SGC no publica (solo trae los pequeños de la
frontera; ni el Mw7,7 del 9-oct-2026 ni sus réplicas).

Baja los sismos del USGS con epicentro en Panamá o su costa (place contiene "Panama") desde
MAG_MIN, en el mismo periodo del catálogo del SGC, y los guarda en datos/catalogo_panama.json
con el formato de modelo/catalogo_sgc.py (fuente "USGS").

Uso: python -m modelo.catalogo_panama [--desde 2026-03-01]
"""
import argparse
import json
import urllib.parse
from pathlib import Path

from obspy import UTCDateTime

import sources

ARCHIVO = Path(__file__).parent.parent / "datos" / "catalogo_panama.json"
MAG_MIN = 4.5
REGION = dict(minlatitude=3.0, maxlatitude=11.5, minlongitude=-84.0, maxlongitude=-76.8)


def _lugar(place):
    """'10 km WSW of Pitaloza Arriba, Panama' -> 'Pitaloza Arriba, Panamá'."""
    p = (place or "").split(" of ")[-1].strip()
    p = p.replace("Panama", "Panamá")
    return "Sur de Panamá" if p.lower() in ("panamá", "south of panamá") else p[0].upper() + p[1:]


def bajar(desde, hasta):
    q = dict(format="geojson", starttime=str(desde)[:19], endtime=str(hasta)[:19],
             minmagnitude=MAG_MIN, orderby="time-asc", **REGION)
    d = sources._get_json("https://earthquake.usgs.gov/fdsnws/event/1/query?" + urllib.parse.urlencode(q),
                          timeout=120)
    out = []
    for f in (d or {}).get("features", []):
        p, (lon, lat, prof) = f["properties"], f["geometry"]["coordinates"]
        if "panama" not in (p.get("place") or "").lower() or p.get("type") != "earthquake":
            continue
        out.append({"id": f["id"], "hora": str(UTCDateTime(p["time"] / 1000))[:19] + "Z",
                    "lat": round(lat, 4), "lon": round(lon, 4), "prof": prof, "mag": p["mag"],
                    "tipo_mag": p.get("magType"), "lugar": _lugar(p.get("place")),
                    "sentido": p.get("felt") or 0, "fuente": "USGS", "url": p.get("url")})
    ARCHIVO.parent.mkdir(exist_ok=True)
    ARCHIVO.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def cargar():
    return json.loads(ARCHIVO.read_text(encoding="utf-8")) if ARCHIVO.exists() else []


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="2026-03-01")
    a = ap.parse_args()
    lista = bajar(UTCDateTime(a.desde), UTCDateTime())
    print(f"{len(lista)} sismos de Panamá en {ARCHIVO}")
    for s in sorted(lista, key=lambda s: -s["mag"])[:10]:
        print(" ", s["hora"], s["mag"], s["tipo_mag"], s["lugar"])
