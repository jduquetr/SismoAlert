"""Mide con el registro cómo se porta cada estación y deja datos/parametros_estaciones.json.

Hasta ahora estos números se medían una vez y se escribían a mano en config.py (el piso de
"estación callada" se midió con el registro del 25-sep al 21-oct). Con 180 estaciones eso no
es posible: esta herramienta los recalcula con lo que el sistema ya guarda, también para las
estaciones en prueba, y dice cuáles de ellas están listas para activarse.

Por estación, en la ventana de días pedida:
  disponibilidad   fracción de las horas con el sistema en marcha en que llegaron sus datos
                   (datos/latencia.jsonl)
  retraso_s        mediana del retraso de sus paquetes (duración + viaje); viaje_p90_s, el p90
  disparos_dia     disparos por día con datos (disparos.jsonl y disparos-prueba.jsonl)
  sismo            fracción de sus disparos que caen donde se espera la P de un sismo del
                   catálogo (SGC, USGS o EMSC, en datos/sismos-detectados.geojson); el resto
                   es ruido o sismos que ningún catálogo trae
  ruido_dia        disparos_dia · (1 − sismo)
  piso_callada     de las veces que estaba viva y más cerca del sismo que la segunda estación
                   que disparó fuerte (STA/LTA ≥ MIN_RATIO), en cuántas no disparó
                   (casos_callada); es el piso del castigo a las estaciones calladas del ubicador

La P esperada se calcula con el origen del catálogo y la tabla de tiempos del sistema; un
disparo cuenta si cae entre VENTANA_ANTES_S antes y VENTANA_DESPUES_S después.

Uso:
  python tools/parametros_estaciones.py                 # últimos 30 días, datos/
  python tools/parametros_estaciones.py --dias 60 --datos /ruta/datos
  python tools/parametros_estaciones.py --repo          # además la copia del repositorio
"""
import argparse
import bisect
import json
import os
import sys
import time
from collections import defaultdict
from statistics import median

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
import red  # noqa: E402
from traveltime import p_time  # noqa: E402
from ubicador import _distance_km  # noqa: E402

VENTANA_ANTES_S = 5
VENTANA_DESPUES_S = 12
FUENTES_CATALOGO = ("SGC", "USGS", "EMSC")
# Catálogo regional del USGS que completa al del registro
USGS_REGION = (-6.0, 16.0, -86.0, -64.0)
USGS_MIN_MAG = 2.5
# Para sugerir que una estación en prueba pase a activa
SUGERIR_DISPONIBILIDAD = 0.8
SUGERIR_CASOS = 10
SUGERIR_PISO = 0.5


def _t(texto):
    """Segundos desde 1970 de una hora ISO (con o sin Z y fracción)."""
    from obspy import UTCDateTime
    return UTCDateTime(texto).timestamp


def _jsonl(ruta):
    if not os.path.exists(ruta):
        return
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea:
                try:
                    yield json.loads(linea)
                except ValueError:
                    pass


def catalogo_usgs(desde, hasta):
    """[(origen, lat, lon, prof)] del USGS en la región, M ≥ USGS_MIN_MAG. El catálogo del SGC
    tiene muchos más sismos pequeños, pero su API bloquea las IP del sistema (403)."""
    import urllib.request
    from obspy import UTCDateTime
    lat0, lat1, lon0, lon1 = USGS_REGION
    url = ("https://earthquake.usgs.gov/fdsnws/event/1/query?format=text"
           f"&starttime={UTCDateTime(desde).isoformat()[:19]}&endtime={UTCDateTime(hasta).isoformat()[:19]}"
           f"&minlatitude={lat0}&maxlatitude={lat1}&minlongitude={lon0}&maxlongitude={lon1}"
           f"&minmagnitude={USGS_MIN_MAG}")
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            filas = r.read().decode("utf-8").splitlines()
    except OSError as err:
        print(f"  sin catálogo del USGS ({err})", file=sys.stderr)
        return []
    out = []
    for f in filas:
        if f.startswith("#") or not f.strip():
            continue
        c = f.split("|")
        out.append((_t(c[1]), float(c[2]), float(c[3]), float(c[4] or 10)))
    return out


def medir(datos, dias, ahora=None, usgs=True):
    ahora = ahora or time.time()
    desde = ahora - dias * 86400
    est = red.cargar()["estaciones"]
    locales = {s: e for s, e in est.items()
               if e["grupo"] == "local" and e["estado"] in ("activa", "prueba") and e.get("lat") is not None}

    # Horas con datos de cada estación y horas con el sistema en marcha
    horas = defaultdict(set)
    retraso, viaje90 = defaultdict(list), defaultdict(list)
    for x in _jsonl(os.path.join(datos, "latencia.jsonl")):
        h = _t(x["hora"])
        if h < desde or x.get("paquetes", 0) <= 0:
            continue
        horas[x["estacion"]].add(int(h // 3600))
        retraso[x["estacion"]].append(x["retraso_s"])
        viaje90[x["estacion"]].append(x["viaje_p90_s"])
    en_marcha = set().union(*horas.values()) if horas else set()

    # Disparos de todas las estaciones, ordenados por hora
    disparos = defaultdict(list)
    for archivo in ("disparos.jsonl", "disparos-prueba.jsonl"):
        for x in _jsonl(os.path.join(datos, archivo)):
            t = _t(x["onset"])
            if t >= desde - 600:
                disparos[x["station"]].append((t, x["ratio"]))
    for v in disparos.values():
        v.sort()

    def disparo_en(sta, t0, t1):
        """Mayor STA/LTA de los disparos de sta entre t0 y t1 (0 si no hubo)."""
        v = disparos.get(sta, [])
        i = bisect.bisect_left(v, (t0, -1))
        return max((r for t, r in v[i:bisect.bisect_right(v, (t1, 1e9))]), default=0)

    # Sismos de catálogo
    sismos = []
    with open(os.path.join(datos, "sismos-detectados.geojson"), encoding="utf-8") as f:
        for ft in json.load(f)["features"]:
            p = ft["properties"]
            if p.get("source") not in FUENTES_CATALOGO or not p.get("time"):
                continue
            t0 = _t(p["time"])
            if t0 < desde or t0 > ahora:
                continue
            lon, lat = ft["geometry"]["coordinates"][:2]
            sismos.append((t0, lat, lon, p.get("depth") or ft["geometry"]["coordinates"][2] or 10))

    if usgs:
        n0 = len(sismos)
        for ev in catalogo_usgs(desde, ahora):
            if not any(abs(ev[0] - t) < 30 and _distance_km(ev[1], ev[2], la, lo) < 150
                       for t, la, lo, _ in sismos):
                sismos.append(ev)
        print(f"  catálogo regional del USGS: {len(sismos) - n0} sismos más", file=sys.stderr)

    casos, calladas = defaultdict(int), defaultdict(int)
    de_sismo = defaultdict(set)
    for t0, lat, lon, prof in sismos:
        hora = int(t0 // 3600)
        info = []
        for sta, e in locales.items():
            d = _distance_km(lat, lon, e["lat"], e["lon"])
            tp = t0 + p_time(d, prof)
            r = disparo_en(sta, tp - VENTANA_ANTES_S, tp + VENTANA_DESPUES_S)
            viva = hora in horas.get(sta, ()) or (hora - 1) in horas.get(sta, ())
            info.append((d, sta, r, viva, tp))
            if r:
                v = disparos[sta]
                i = bisect.bisect_left(v, (tp - VENTANA_ANTES_S, -1))
                for t, _ in v[i:bisect.bisect_right(v, (tp + VENTANA_DESPUES_S, 1e9))]:
                    de_sismo[sta].add(t)
        fuertes = sorted(d for d, _, r, _, _ in info if r >= config.MIN_RATIO)
        if len(fuertes) < 2:
            continue
        for d, sta, r, viva, _ in info:
            if viva and d < fuertes[1]:
                casos[sta] += 1
                calladas[sta] += not r

    out = {}
    for sta, e in sorted(locales.items()):
        h = len(horas.get(sta, ()))
        n = len([t for t, _ in disparos.get(sta, []) if t >= desde])
        dias_datos = h / 24
        x = {"estado": e["estado"],
             "disponibilidad": round(h / len(en_marcha), 3) if en_marcha else None,
             "retraso_s": round(median(retraso[sta]), 1) if retraso[sta] else None,
             "viaje_p90_s": round(median(viaje90[sta]), 1) if viaje90[sta] else None,
             "disparos_dia": round(n / dias_datos, 1) if dias_datos >= 1 else None,
             "sismo": round(len(de_sismo[sta]) / n, 3) if n else None,
             "casos_callada": casos[sta],
             "piso_callada": round(calladas[sta] / casos[sta], 2) if casos[sta] else None}
        if x["disparos_dia"] is not None and x["sismo"] is not None:
            x["ruido_dia"] = round(x["disparos_dia"] * (1 - x["sismo"]), 1)
        out[sta] = x

    ruido_activas = [x["ruido_dia"] for x in out.values()
                     if x["estado"] == "activa" and x.get("ruido_dia") is not None]
    tope_ruido = 2 * median(ruido_activas) if ruido_activas else None
    for x in out.values():
        if x["estado"] != "prueba":
            continue
        motivos = []
        if (x["disponibilidad"] or 0) < SUGERIR_DISPONIBILIDAD:
            motivos.append("disponibilidad baja")
        if x["casos_callada"] < SUGERIR_CASOS:
            motivos.append("pocos sismos para juzgarla")
        elif x["piso_callada"] > SUGERIR_PISO:
            motivos.append("se queda callada a menudo")
        if tope_ruido is not None and x.get("ruido_dia") is not None and x["ruido_dia"] > tope_ruido:
            motivos.append("mucho ruido")
        x["lista_para_activar"] = not motivos
        if motivos:
            x["falta"] = motivos
    return {"generado": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ahora)),
            "dias": dias, "sismos_catalogo": len(sismos),
            "horas_en_marcha": len(en_marcha), "tope_ruido_dia": tope_ruido,
            "estaciones": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=float, default=30)
    ap.add_argument("--datos", default=os.path.join(os.path.dirname(__file__), "..", "datos"))
    ap.add_argument("--sin-usgs", action="store_true", help="solo los sismos del registro")
    ap.add_argument("--repo", action="store_true", help="escribir también la copia del repositorio")
    args = ap.parse_args()
    r = medir(args.datos, args.dias, usgs=not args.sin_usgs)
    destinos = [os.path.join(args.datos, "parametros_estaciones.json")]
    if args.repo:
        destinos.append(str(red.RAIZ / "parametros_estaciones.json"))
    for d in destinos:
        with open(d, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
            f.write("\n")
    print(f"{r['sismos_catalogo']} sismos de catálogo, {r['horas_en_marcha']} horas en marcha, "
          f"últimos {r['dias']:g} días -> {', '.join(destinos)}")
    print(f"{'estación':9} {'estado':7} {'dispon':>6} {'retraso':>7} {'disp/d':>6} {'sismo':>5} "
          f"{'ruido/d':>7} {'callada':>7} {'casos':>5}")
    sin_datos = [s for s, x in r["estaciones"].items() if not x["disponibilidad"]]
    for s, x in sorted(r["estaciones"].items(), key=lambda kv: (kv[1]["estado"], kv[0])):
        if s in sin_datos and x["estado"] == "prueba":
            continue
        f = lambda v, fmt: format(v, fmt) if v is not None else "-"  # noqa: E731
        extra = ("  LISTA" if x.get("lista_para_activar") else
                 ("  falta: " + ", ".join(x["falta"]) if x.get("falta") else ""))
        print(f"{s:9} {x['estado']:7} {f(x['disponibilidad'], '.2f'):>6} {f(x['retraso_s'], '.1f'):>7} "
              f"{f(x['disparos_dia'], '.1f'):>6} {f(x['sismo'], '.2f'):>5} {f(x.get('ruido_dia'), '.1f'):>7} "
              f"{f(x['piso_callada'], '.2f'):>7} {x['casos_callada']:>5}{extra}")
    n = len([s for s in sin_datos if r["estaciones"][s]["estado"] == "prueba"])
    if n:
        print(f"{n} estaciones en prueba sin datos en la ventana (no llegan por ninguna fuente activa)")


if __name__ == "__main__":
    main()
