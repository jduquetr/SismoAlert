"""Sismos mandados a la simulación desde la página (botón "Ver en la simulación").

Cada vez que se usa el botón en una alerta para Medellín, la detección queda guardada en
datos/simulacion/vivos.json con su origen y magnitud (los del catálogo si ya los hay, si no
los del sistema). La simulación pública lee ese archivo y los muestra junto a los demás
sismos. Solo se guardan detecciones de este servidor con alerta para Medellín: la página
manda el id, nunca los datos del sismo.
"""
import datetime as dt
import json
import os
import threading

import store

CARPETA = store.DATA / "simulacion"
ARCHIVO = CARPETA / "vivos.json"
_lock = threading.Lock()


def _epicentro(d):
    c = d.get("catalog") or {}
    f = c.get("SGC-feed")
    sgc = f if f and f.get("status") == "manual" else c.get("SGC") or f
    if sgc:
        return sgc, "SGC"
    for src in ("USGS", "EMSC"):
        if c.get(src):
            return c[src], src
    return None, None


def _iso(t):
    try:
        x = dt.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
    except ValueError:
        return None
    if x.tzinfo is None:
        x = x.replace(tzinfo=dt.timezone.utc)
    return x.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def caso(d):
    """El sismo de la detección como lo usa la simulación, o None si aún no tiene origen."""
    e, src = _epicentro(d)
    if e:
        o = {"lat": e.get("lat"), "lon": e.get("lon"), "z": e.get("depth"), "t": e.get("time"),
             "m": e.get("mag"), "lugar": e.get("place") or "", "origen": f"catálogo {src}"}
    else:
        u = d.get("ubicacion") or d.get("ubicacion_lejana")
        if not u:
            return None
        o = {"lat": u.get("lat"), "lon": u.get("lon"), "z": u.get("depth"), "t": u.get("origin"),
             "m": (d.get("magnitud") or {}).get("valor"), "lugar": "", "origen": "SismoAlert"}
    try:
        lat, lon, m = float(o["lat"]), float(o["lon"]), float(o["m"])
        z = float(o["z"]) if o["z"] is not None else 30.0
    except (TypeError, ValueError):
        return None
    t = _iso(o["t"])
    if t is None:
        return None
    return {"id": f"vivo-{d['id']}", "det": d["id"], "t": t, "lat": round(lat, 3), "lon": round(lon, 3),
            "z": round(z), "m": round(m, 1), "lugar": o["lugar"] or f"Detección {d['id']} de SismoAlert",
            "fuente": "SismoAlert en vivo", "origen": o["origen"]}


def leer():
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def guardar(d):
    """Guarda (o actualiza) la detección en la lista de la simulación. Devuelve el caso."""
    c = caso(d)
    if c is None:
        return None
    c["guardado"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _lock:
        lista = [x for x in leer() if x.get("det") != d["id"]]
        lista.append(c)
        lista.sort(key=lambda x: x["t"])
        CARPETA.mkdir(parents=True, exist_ok=True)
        tmp = ARCHIVO.with_suffix(".tmp")
        tmp.write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, ARCHIVO)
    return c
