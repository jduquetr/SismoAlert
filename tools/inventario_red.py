"""Mantiene red.json: metadatos de cada estación y qué servidores SeedLink la transmiten.

- Actualiza ubicación, sensor, sensibilidad y fecha de inicio de las estaciones CM con el
  servicio de estaciones del SGC (sismo.sgc.gov.co:8080).
- Pregunta a cada servidor de red.json ("servidores") qué transmite y anota la fuente en las
  estaciones que encuentra. Nunca quita una fuente: una estación que hoy no aparece puede estar
  caída un rato (ARGC y OCA van y vienen); eso lo mide la disponibilidad en
  tools/parametros_estaciones.py.
- Con --nuevas agrega como "prueba" las estaciones CM del inventario del SGC que aún no están:
  se escuchan (si llegan por una fuente activa) pero no cuentan para la alerta hasta que se
  pasan a "activa" a mano con los parámetros medidos.

No cambia el estado de ninguna estación que ya esté en red.json.

Uso:
  python tools/inventario_red.py             # actualizar y mostrar cambios
  python tools/inventario_red.py --nuevas    # además agregar las estaciones nuevas del SGC
  python tools/inventario_red.py --sin-sgc   # sin consultar al SGC (solo servidores SeedLink)
"""
import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import red  # noqa: E402

SGC = "http://sismo.sgc.gov.co:8080/fdsnws/station/1/query?network=CM&format=text&level="
# Canal vertical preferido: velocidad (banda ancha, periodo corto, baja ganancia) y si no hay,
# acelerógrafo
VELOCIDAD = ("HH", "BH", "EH", "HL", "EL")
ACELERACION = ("HN",)
MEDELLIN = (6.2476, -75.5658)


def _bajar(url, intentos=4):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return [x for x in r.read().decode("utf-8").splitlines()
                        if x.strip() and not x.startswith("#")]
        except OSError as err:
            if i == intentos - 1:
                raise
            print(f"  reintento ({type(err).__name__})", file=sys.stderr)
            time.sleep(10 * (i + 1))


def inventario_sgc():
    """{estación: {lat, lon, elev, sitio, canales: [{ubicacion, canal, unidades, hz,
    sensibilidad, sensor, desde}]}} de los canales verticales abiertos de la red CM."""
    est = {}
    for f in (x.split("|") for x in _bajar(SGC + "channel")):
        (_, sta, loc, cha, lat, lon, elev, _, _, _, sensor, escala, _, unidades, hz,
         desde, hasta) = f
        if hasta or not cha.endswith("Z"):
            continue
        e = est.setdefault(sta, {"lat": float(lat), "lon": float(lon), "elev": float(elev),
                                 "canales": []})
        e["canales"].append({"ubicacion": loc, "canal": cha, "unidades": unidades.upper(),
                             "hz": float(hz), "sensibilidad": float(escala or 0),
                             "sensor": sensor.strip(), "desde": desde[:10]})
    for f in (x.split("|") for x in _bajar(SGC + "station")):
        if f[1] in est and not f[7]:
            est[f[1]]["sitio"] = f[5].strip()
    return est


def _preferido(canales):
    for bandas, unidades in ((VELOCIDAD, "M/S"), (ACELERACION, "M/S**2")):
        for banda in bandas:
            c = sorted((c for c in canales if c["canal"][:2] == banda and c["unidades"] == unidades),
                       key=lambda c: (c["ubicacion"], c["canal"]))
            if c:
                return c[0]
    return None


def transmitidas(servidor, redes):
    """{(red, estación, ubicación, canal)} que transmite un servidor SeedLink."""
    from obspy.clients.seedlink.basic_client import Client
    host, port = servidor.rsplit(":", 1)
    c = Client(host, int(port), timeout=60)
    out = set()
    for net in sorted(redes):
        try:
            for x in c.get_info(network=net, level="channel"):
                out.add(tuple(x[:4]))
        except Exception as err:  # una red que el servidor no tiene da error
            print(f"  {servidor} {net}: {err}", file=sys.stderr)
    return out


def _km(lat1, lon1, lat2, lon2):
    from math import asin, cos, radians, sin, sqrt
    p1, p2 = radians(lat1), radians(lat2)
    h = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(h))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nuevas", action="store_true", help="agregar las estaciones CM que faltan")
    ap.add_argument("--sin-sgc", action="store_true", help="no consultar el inventario del SGC")
    args = ap.parse_args()
    datos = red.cargar()
    est = datos["estaciones"]
    cambios = []

    if not args.sin_sgc:
        sgc = inventario_sgc()
        print(f"Inventario del SGC: {len(sgc)} estaciones CM con canal vertical abierto")
        for sta, s in sgc.items():
            e = est.get(sta)
            if e is None:
                if not args.nuevas:
                    continue
                c = _preferido(s["canales"])
                if c is None:
                    continue
                e = est[sta] = {"red": "CM", "ubicacion": c["ubicacion"], "canal": c["canal"],
                                "grupo": "local", "estado": "prueba", "fuentes": ["sgc"],
                                "motivo": "nueva en el inventario del SGC"}
                cambios.append(f"+ {sta} ({s.get('sitio', '')}) en prueba")
            elif e["red"] != "CM":
                continue
            c = next((c for c in s["canales"] if c["ubicacion"] == e["ubicacion"]
                      and c["canal"] == e["canal"]), None)
            if c is None:
                cambios.append(f"! {sta}: el SGC ya no tiene abierto {e['ubicacion']}.{e['canal']}")
                continue
            nuevo = {"lat": s["lat"], "lon": s["lon"], "elev": s["elev"],
                     "sitio": s.get("sitio", e.get("sitio", "")), "unidades": c["unidades"],
                     "hz": c["hz"], "sensibilidad": c["sensibilidad"], "sensor": c["sensor"],
                     "desde": c["desde"], "km_medellin": round(_km(*MEDELLIN, s["lat"], s["lon"]))}
            for k, v in nuevo.items():
                if k in ("lat", "lon") and k in e and abs(e[k] - v) < 0.001:
                    continue
                if e.get(k) != v:
                    if k not in ("km_medellin",) and k in e:
                        cambios.append(f"~ {sta} {k}: {e.get(k)} -> {v}")
                    e[k] = v
            if "sgc" not in e["fuentes"]:
                e["fuentes"].append("sgc")

    for fuente, servidor in datos.get("servidores", {}).items():
        if not servidor:
            print(f"Fuente {fuente}: sin dirección todavía")
            continue
        redes = {e["red"] for e in est.values()}
        hay = transmitidas(servidor, redes)
        print(f"Fuente {fuente} ({servidor}): {len({(n, s) for n, s, *_ in hay})} estaciones")
        for sta, e in est.items():
            esta = (e["red"], sta, e["ubicacion"], e["canal"]) in hay
            if esta and fuente not in e["fuentes"]:
                e["fuentes"].append(fuente)
                cambios.append(f"+ {sta} llega por {fuente}")
            elif not esta and fuente in e["fuentes"] and e["estado"] == "activa":
                cambios.append(f"? {sta} ({e['estado']}) no aparece hoy en {fuente}")
        if args.nuevas:
            for n, s, l, c in sorted(hay):
                if n == "CM" and s not in est and c.endswith("Z"):
                    cambios.append(f"? {s}: {fuente} la transmite pero el SGC no la tiene abierta")

    datos["actualizado"] = time.strftime("%Y-%m-%d")
    with open(red.ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for c in cambios:
        print(c)
    n = {}
    for e in est.values():
        n[(e["grupo"], e["estado"])] = n.get((e["grupo"], e["estado"]), 0) + 1
    print("Estaciones:", ", ".join(f"{g} {s}: {k}" for (g, s), k in sorted(n.items())))


if __name__ == "__main__":
    main()
