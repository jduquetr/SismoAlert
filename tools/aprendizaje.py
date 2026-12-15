"""Aprendizaje del clasificador de disparos (clasificador.py) con catálogo y con lo que registra
el sistema en vivo. Cada paso deja un informe en pantalla; ninguno cambia la alerta, salvo
"promover", que reemplaza el modelo (y el servicio lo carga al reiniciar).

Pasos:
  sombra    ¿Acierta el clasificador en vivo? La p_sismo de cada disparo de las detecciones
            frente a su etiqueta (cruce con catálogos, ver etiquetar()).
  pequenos  Riesgo con sismos pequeños: sismos del catálogo de EMSC (que trae los del SGC) de
            M < 3,5 cerca de las estaciones; se busca el disparo en la señal archivada del SGC,
            como lo haría el detector, y se le pasa el clasificador. Con M 3,5-4,5 de control.
  vivo      Ejemplos etiquetados desde el registro en vivo: datos/medidas-disparos.jsonl (desde
            el 10-dic-2026) y, con --rellenar, la señal archivada de los disparos anteriores.
            Con --todos se etiquetan TODOS los disparos del registro de medidas (no solo los de
            las detecciones) con un catálogo regional completo (ver etiquetar_todos()).
  ciclo     Todo junto, para correr cada noche: ejemplos en vivo (--todos), candidato con los
            del repaso + los en vivo, comparación con el actual en los disparos en vivo más
            recientes (que el candidato no vio) y promoción si es mejor. El servicio carga el
            modelo nuevo solo (clasificador.py vigila el archivo). Deja una línea en
            datos/modelos/ciclos.jsonl.
  entrenar  Un modelo candidato con uno o varios conjuntos de ejemplos (los de los repasos de
            tools/clasificador_disparos.py y los de "vivo"), con su ficha: versión, datos,
            sismos usados y validación cruzada agrupada por sismo.
  comparar  Candidato frente al modelo actual, solo en sismos que ninguno de los dos vio al
            entrenar. Dice si el candidato es mejor.
  promover  Si "comparar" lo aprueba (o con --forzar): guarda el modelo actual en
            datos/modelos/, pone el candidato en su lugar y lo anota en datos/modelos/registro.jsonl.

Etiquetas (etiquetar()): un disparo es de sismo si su detección se cruzó con un sismo de
catálogo y cae a menos de RES_MAX_S de la P teórica en esa estación; es ruido si su detección
no tiene sismo de catálogo pasadas 24 h (el cruce tardío ya buscó). El resto (disparos de otro
sismo dentro de la detección, detecciones recientes) queda fuera. Límite conocido: un sismo
pequeño que ningún catálogo trae queda como ruido; "pequenos" mide cuánto pesa eso.

Uso (desde la raíz, con la imagen que trae scikit-learn, p. ej. sismoalert:ml):
  python -m tools.aprendizaje sombra --detecciones datos/sismos-detectados.geojson
  python -m tools.aprendizaje pequenos --desde 2025-12-01 --cache CACHE --salida pequenos.csv
  python -m tools.aprendizaje vivo --detecciones D.geojson --medidas M.jsonl [--rellenar CACHE] --salida vivo.npz
  python -m tools.aprendizaje entrenar A.npz B.npz --modelo candidato.joblib
  python -m tools.aprendizaje comparar --candidato candidato.joblib --ejemplos A.npz B.npz [--grupos-actual A.npz]
  python -m tools.aprendizaje promover --candidato candidato.joblib --ejemplos A.npz B.npz
"""
import argparse
import csv
import datetime as dt
import json
import os
import random
import shutil
import sys

import numpy as np
from obspy import UTCDateTime, read

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
import sources  # noqa: E402
from clasificador import NOMBRES, VENTANA_S, medidas  # noqa: E402
from evaluacion import catalogo  # noqa: E402

RES_MAX_S = 3.0          # como en tools/clasificador_disparos.py
ESPERA_CRUCE_S = 24 * 3600
UMBRALES = (0.3, 0.4, 0.5, 0.6, 0.7)
UMBRAL_MIN, UMBRAL_MAX = 0.2, 0.8  # el candidato puede llevar su propio umbral, dentro de esto
MEJORA_MIN = 0.01                  # sismos conservados de más, con el mismo ruido, para promover
RAIZ = os.path.join(os.path.dirname(__file__), "..")
RED = os.path.join(RAIZ, "red.json")
MODELO_ACTUAL = config.CLASIFICADOR_MODELO
VERSION_INICIAL = "clf-20261207"


# ---------------------------------------------------------------- comunes
def _red():
    return json.load(open(RED, encoding="utf-8"))["estaciones"]


def _detecciones(ruta):
    """Detecciones del registro en vivo (sismos-detectados.geojson), sin pruebas ni fusionadas."""
    out = []
    for f in json.load(open(ruta, encoding="utf-8"))["features"]:
        d = (f.get("properties") or {}).get("deteccion") or {}
        if not d.get("stations") or d.get("fusionada_en") or d.get("test") or str(d.get("id", "")).startswith("PRUEBA"):
            continue
        out.append(d)
    return out


def _evento(det):
    cat = det.get("catalog") or {}
    for fuente in ("SGC", "USGS", "EMSC"):
        if cat.get(fuente):
            e = dict(cat[fuente])
            e["time"] = UTCDateTime(e["time"])
            e["depth"] = e.get("depth") or 10
            return e
    return None


def etiquetar(det, sta, onset, red, ahora):
    """1 (sismo), 0 (ruido) o el motivo por el que no se etiqueta."""
    e = red.get(sta)
    if not e or e.get("lat") is None or e.get("lon") is None:
        return "sin estación"
    ev = _evento(det)
    if ev is not None and (ev.get("lat") is None or ev.get("lon") is None):
        return "catálogo sin epicentro"
    if ev is not None and (ev.get("lat") is None or ev.get("lon") is None):
        return "sismo de catálogo sin ubicación"
    if ev is not None:
        res = UTCDateTime(onset) - (ev["time"] + catalogo.tiempo_p(ev, e["lat"], e["lon"]))
        return 1 if abs(res) <= RES_MAX_S else "disparo ajeno al sismo"
    if ahora - UTCDateTime(det["first_onset"]) < ESPERA_CRUCE_S:
        return "reciente (cruce pendiente)"
    return 0


def _grupo(det):
    ev = _evento(det)
    return f"{ev['source']}:{ev['id']}" if ev else f"det:{det['id']}"


def _tabla(p, y, titulo):
    p, y = np.asarray(p, float), np.asarray(y, int)
    print(f"\n{titulo}: {int((y == 1).sum())} disparos de sismo, {int((y == 0).sum())} de ruido")
    print("  umbral  sismos conservados  ruido descartado")
    for u in UMBRALES:
        s = f"{np.mean(p[y == 1] >= u):6.1%}" if (y == 1).any() else "   -  "
        r = f"{np.mean(p[y == 0] < u):6.1%}" if (y == 0).any() else "   -  "
        print(f"  {u:.1f}     {s}            {r}")


def _cargar_modelo(ruta):
    import joblib
    m = joblib.load(ruta)
    m["modelo"][-1].n_jobs = 1
    return m


def _version(m):
    return (m.get("ficha") or {}).get("version", VERSION_INICIAL)


def _ejemplos(rutas):
    X, y, g, info = [], [], [], []
    vistos = set()
    for r in rutas:
        z = np.load(r, allow_pickle=True)
        for xi, yi, gi, ii in zip(z["X"], z["y"], z["grupo"], z["info"]):
            if str(ii) in vistos:
                continue
            vistos.add(str(ii))
            X.append(xi), y.append(int(yi)), g.append(str(gi)), info.append(str(ii))
    return np.array(X, float), np.array(y), np.array(g), np.array(info)


# ---------------------------------------------------------------- sombra
def sombra(args):
    if args.ejemplos:  # el modelo actual sobre ejemplos ya armados (p. ej. "vivo --rellenar")
        m = _cargar_modelo(args.modelo)
        X, y, g, info = _ejemplos(args.ejemplos)
        p = m["modelo"].predict_proba(X)[:, 1]
        _tabla(p, y, f"Modelo {_version(m)} sobre {len(set(g))} sismos o detecciones de {', '.join(args.ejemplos)}")
        est = np.array([i.split("|")[2] for i in info])
        print("\nPor estación (umbral 0,5): sismo conservados / ruido descartado")
        for s in sorted(set(est)):
            k = est == s
            print(f"  {s:6s} sismo {int(((p >= .5) & k & (y == 1)).sum())}/{int((k & (y == 1)).sum())}"
                  f"   ruido {int(((p < .5) & k & (y == 0)).sum())}/{int((k & (y == 0)).sum())}")
        return
    red, ahora = _red(), UTCDateTime()
    p, y, motivos, filas = [], [], {}, []
    for d in _detecciones(args.detecciones):
        for sta, pk in d["stations"].items():
            if pk.get("p_sismo") is None:
                continue
            et = etiquetar(d, sta, pk["onset"], red, ahora)
            if et in (0, 1):
                p.append(pk["p_sismo"]), y.append(et)
                filas.append((et, pk["p_sismo"], sta, d["id"], (_evento(d) or {}).get("mag")))
            else:
                motivos[et] = motivos.get(et, 0) + 1
    if not p:
        print("No hay disparos con p_sismo y etiqueta todavía.")
        return
    print(f"Disparos con p_sismo en vivo: {len(p) + sum(motivos.values())}; sin etiqueta: {motivos}")
    _tabla(p, y, "Clasificador en vivo (modo sombra)")
    est = sorted({f[2] for f in filas})
    print("\nPor estación (umbral 0,5): sismo conservados / ruido descartado")
    for s in est:
        ps = [f for f in filas if f[2] == s]
        a = [f[1] >= .5 for f in ps if f[0] == 1]
        b = [f[1] < .5 for f in ps if f[0] == 0]
        print(f"  {s:6s} sismo {sum(a)}/{len(a)}   ruido {sum(b)}/{len(b)}")
    malos = sorted([f for f in filas if f[0] == 1 and f[1] < .5], key=lambda f: f[1])[:10]
    if malos:
        print("\nDisparos de sismo que el clasificador habría descartado:")
        for f in malos:
            print(f"  {f[3]} {f[2]:6s} p={f[1]:.2f} M{f[4]}")


# ---------------------------------------------------------------- pequenos
REGION_COL = dict(minlat=-2.0, maxlat=13.0, minlon=-80.0, maxlon=-66.0)
CLASES_M = [(2.0, 2.5), (2.5, 3.0), (3.0, 3.5), (3.5, 4.5)]


def _catalogo_emsc(desde, hasta):
    evs, t = [], desde
    while t < hasta:
        t2 = min(t + 30 * 86400, hasta)
        evs += catalogo.con_reintentos(lambda: sources.emsc(t, t2, REGION_COL, minmag=2.0)) or []
        t = t2
    return [e for e in evs if e.get("mag") is not None]


def _disparo(z, p_teo):
    """Hora del disparo STA/LTA (como detector.py) cerca de la P teórica y su STA/LTA máximo."""
    from obspy.signal.trigger import classic_sta_lta
    tr = z.copy()
    df = tr.stats.sampling_rate
    tr.detrend("demean")
    tr.taper(0.02, side="left")
    tr.filter("bandpass", freqmin=config.BANDPASS[0], freqmax=min(config.BANDPASS[1], 0.4 * df),
              corners=4, zerophase=False)
    cft = classic_sta_lta(tr.data, int(config.STA_S * df), int(config.LTA_S * df))
    t0 = tr.stats.starttime
    i0 = max(int((p_teo - RES_MAX_S - 2 - t0) * df), int(config.LTA_S * df))
    i1 = min(int((p_teo + RES_MAX_S + 2 - t0) * df), len(cft))
    if i1 <= i0:
        return None
    sobre = np.nonzero(cft[i0:i1] >= config.THR_ON)[0]
    if not len(sobre):
        return None
    i = i0 + int(sobre[0])
    onset = t0 + i / df
    pico = float(cft[i:i + int(VENTANA_S * df)].max())
    return onset, pico


def pequenos(args):
    from evaluacion.fuentes import ClienteMixto
    red = {k: e for k, e in _red().items() if e.get("red") == "CM" and e.get("grupo") == "local"
           and e.get("sensibilidad") and e.get("estado") != "excluida" and e["canal"][:2] != "HN"}
    m = _cargar_modelo(args.modelo)
    desde, hasta = UTCDateTime(args.desde), UTCDateTime(args.hasta) if args.hasta else UTCDateTime()
    evs = _catalogo_emsc(desde, hasta)
    print(f"{len(evs)} sismos de EMSC M ≥ 2 en Colombia ({desde.date} a {hasta.date})", file=sys.stderr)
    rnd = random.Random(1)
    elegidos = []
    for lo, hi in CLASES_M:
        c = [e for e in evs if lo <= e["mag"] < hi and (e.get("depth") or 10) <= 200]
        c = [e for e in c if any(sources.distance_km(e["lat"], e["lon"], s["lat"], s["lon"]) <= args.km for s in red.values())]
        elegidos += rnd.sample(c, min(args.n, len(c)))
    cliente = ClienteMixto()
    filas = []
    for k, ev in enumerate(elegidos):
        ev["time"] = UTCDateTime(ev["time"])
        ev["depth"] = ev.get("depth") or 10
        cerca = sorted((sources.distance_km(ev["lat"], ev["lon"], s["lat"], s["lon"]), sta)
                       for sta, s in red.items())
        cerca = [(d, s) for d, s in cerca if d <= args.km][:args.estaciones]
        carpeta = os.path.join(args.cache, f"{ev['source']}_{ev['id']}".replace(":", "_"))
        os.makedirs(carpeta, exist_ok=True)
        falta = []
        for d, sta in cerca:
            if not os.path.exists(os.path.join(carpeta, sta + ".mseed")):
                e = red[sta]
                tp = ev["time"] + catalogo.tiempo_p(ev, e["lat"], e["lon"])
                falta.append(("CM", sta, e.get("ubicacion") or "*", e["canal"][:2] + "?", tp - 100, tp + 20))
        if falta:
            try:
                st = cliente.get_waveforms_bulk(falta)
            except Exception as err:
                print(f"  {ev['id']}: {type(err).__name__}", file=sys.stderr)
                st = None
            for b in falta:
                sub = st.select(station=b[1]) if st else []
                if sub:
                    sub.write(os.path.join(carpeta, b[1] + ".mseed"), format="MSEED")
                else:
                    open(os.path.join(carpeta, b[1] + ".vacio"), "w").close()
        for d, sta in cerca:
            f = os.path.join(carpeta, sta + ".mseed")
            fila = {"sismo": f"{ev['source']}:{ev['id']}", "hora": str(ev["time"])[:19], "M": ev["mag"],
                    "prof_km": ev["depth"], "estacion": sta, "dist_km": round(d), "disparo": "",
                    "p_sismo": ""}
            if not os.path.exists(f):
                fila["disparo"] = "sin señal"
                filas.append(fila)
                continue
            e = red[sta]
            try:
                st = read(f)
                st.merge(method=1, fill_value="interpolate")
                z = st.select(component="Z")
                if not z:
                    fila["disparo"] = "sin vertical"
                    filas.append(fila)
                    continue
                tp = ev["time"] + catalogo.tiempo_p(ev, e["lat"], e["lon"])
                dis = _disparo(z[0], tp)
                if dis is None:
                    fila["disparo"] = "no"
                else:
                    onset, pico = dis
                    hs = [t for t in st if t.stats.channel[-1] in "EN12"]
                    v = medidas(z[0], hs, onset, e["sensibilidad"], e.get("unidades") == "M/S**2", pico)
                    fila["disparo"] = "sí"
                    if v is not None:
                        fila["p_sismo"] = round(float(m["modelo"].predict_proba(np.array([v]))[0, 1]), 3)
            except Exception as err:
                fila["disparo"] = f"error {type(err).__name__}"
            filas.append(fila)
        if k % 20 == 0:
            print(f"  {k}/{len(elegidos)} sismos", file=sys.stderr)
    with open(args.salida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    _informe_pequenos(filas, _version(m))


def _informe_pequenos(filas, version):
    print(f"\nSismos pequeños: ¿el clasificador {version} conserva sus disparos? (umbral 0,5)")
    print("  magnitud   sismos  pares est.  con señal  disparó   con p   p≥0,5   p mediana")
    for lo, hi in CLASES_M:
        fs = [f for f in filas if lo <= f["M"] < hi]
        con = [f for f in fs if f["disparo"] not in ("sin señal", "sin vertical") and not f["disparo"].startswith("error")]
        dis = [f for f in con if f["disparo"] == "sí"]
        ps = [f["p_sismo"] for f in dis if f["p_sismo"] != ""]
        nota = " (control)" if lo >= 3.5 else ""
        print(f"  {lo:.1f}-{hi:.1f}{nota:10s} {len({f['sismo'] for f in fs}):4d}  {len(fs):8d}  {len(con):9d}  "
              f"{len(dis):7d}  {len(ps):6d}  {np.mean(np.array(ps) >= .5) if ps else float('nan'):6.1%}"
              f"  {np.median(ps) if ps else float('nan'):6.2f}")
    print("\n  por distancia (M < 3,5):")
    for lo, hi in ((0, 30), (30, 60), (60, 100), (100, 150)):
        ps = [f["p_sismo"] for f in filas if f["M"] < 3.5 and lo <= f["dist_km"] < hi and f["p_sismo"] != ""]
        if ps:
            print(f"  {lo:3d}-{hi:3d} km  n={len(ps):4d}  p≥0,5 {np.mean(np.array(ps) >= .5):6.1%}  mediana {np.median(ps):.2f}")


# ---------------------------------------------------------------- vivo: todos los disparos
VENTANA_ONDAS_S = (-30.0, 600.0)  # desde la P: P, S y ondas superficiales de un sismo regional
VENTANA_GRANDE_S = 1800.0         # M ≥ 6: las ondas siguen llegando media hora
AISLADO_S = 30.0                  # disparos en otras estaciones a menos de esto: ¿sismo pequeño?
MIN_OTRAS = 2                     # ... si son al menos tantas (con una sola es casi siempre azar)
MADURO_S = 6 * 3600               # los catálogos tardan: solo disparos de hace más de 6 h


def catalogo_regional(desde, hasta, detecciones=None):
    """Sismos del USGS (a 2.000 km de Medellín, M ≥ 2,5) y de EMSC (Colombia y alrededores,
    M ≥ 2) más los grandes del mundo (USGS M ≥ 6), más los de catálogo que ya guardó el sistema."""
    evs = []
    try:
        evs += catalogo.usgs_historico(desde, hasta, 2.5, 2000)
    except Exception as err:
        print(f"  USGS regional: {type(err).__name__}", file=sys.stderr)
    try:
        evs += _catalogo_emsc(desde, hasta)
    except Exception as err:
        print(f"  EMSC: {type(err).__name__}", file=sys.stderr)
    try:
        q = f"https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&starttime={str(desde)[:19]}&endtime={str(hasta)[:19]}&minmagnitude=6"
        for f in (sources._get_json(q, timeout=120) or {}).get("features", []):
            p, (lon, lat, z) = f["properties"], f["geometry"]["coordinates"]
            evs.append(sources._event("USGS", f["id"], p["time"] / 1000, lat, lon, z, p["mag"],
                                      p.get("magType"), p.get("place"), p.get("status"), p.get("url")))
    except Exception as err:
        print(f"  USGS mundial: {type(err).__name__}", file=sys.stderr)
    if detecciones:
        for f in json.load(open(detecciones, encoding="utf-8"))["features"]:
            p = f.get("properties") or {}
            if p.get("source") in ("USGS", "EMSC", "SGC") and p.get("time"):
                lon, lat, z = (f.get("geometry") or {}).get("coordinates", [None, None, None])
                if lat is not None:
                    evs.append({"source": p["source"], "id": p.get("id"), "time": UTCDateTime(p["time"]),
                                "lat": lat, "lon": lon, "depth": z, "mag": p.get("mag")})
    for e in evs:
        e["time"] = UTCDateTime(e["time"])
        e["depth"] = e.get("depth") or 10
    return [e for e in evs if e.get("lat") is not None and e.get("lon") is not None]


def ruido_dificil(detecciones, red, ahora):
    """{(estación, hora del disparo hasta décimas): grupo} de los disparos de detecciones en
    vivo sin sismo de catálogo pasadas 24 h."""
    out = {}
    if not detecciones:
        return out
    for d in _detecciones(detecciones):
        for sta, pk in d["stations"].items():
            if etiquetar(d, sta, pk["onset"], red, ahora) == 0:
                out[(sta, pk["onset"][:21])] = f"det:{d['id']}"
    return out


def etiquetar_todos(regs, evs, red, ahora, dificil=None):
    """[(etiqueta, grupo)] para cada disparo del registro de medidas.

    1 (sismo): cae a menos de RES_MAX_S de la P teórica de un sismo del catálogo en esa
    estación. 0 (ruido): ningún sismo del catálogo tenía ondas pasando por la estación
    (VENTANA_ONDAS_S desde su P; media hora si M ≥ 6) y no dispararon MIN_OTRAS estaciones más a
    menos de AISLADO_S (un grupo de disparos sin catálogo puede ser un sismo pequeño). Aparte,
    los disparos de una detección en vivo que pasadas 24 h no tiene sismo de catálogo son ruido
    aunque no estén aislados (ruido "difícil": el que coincide entre estaciones y arma
    detecciones falsas). El resto queda fuera, con su motivo; también los de hace menos de
    MADURO_S.
    """
    evs = sorted(evs, key=lambda e: e["time"])
    tiempos = np.array([float(e["time"]) for e in evs]) if evs else np.array([])
    onsets = sorted((float(UTCDateTime(r["onset"])), r["station"]) for r in regs)
    t_on = np.array([o for o, _ in onsets])
    out = []
    for r in regs:
        e = red.get(r["station"])
        t = UTCDateTime(r["onset"])
        if not e or e.get("lat") is None or e.get("lon") is None:
            out.append(("sin estación", None))
            continue
        if ahora - t < MADURO_S:
            out.append(("reciente", None))
            continue
        i0 = np.searchsorted(tiempos, float(t) - 4000)
        i1 = np.searchsorted(tiempos, float(t) + 5)
        et, grupo = None, None
        for ev in evs[i0:i1]:
            res = t - (ev["time"] + catalogo.tiempo_p(ev, e["lat"], e["lon"]))
            if abs(res) <= RES_MAX_S:
                et, grupo = 1, f"{ev['source']}:{ev['id']}"
                break
            fin = VENTANA_GRANDE_S if (ev.get("mag") or 0) >= 6 else VENTANA_ONDAS_S[1]
            if VENTANA_ONDAS_S[0] <= res <= fin:
                et = "ondas de un sismo"
        if et is None and dificil and (r["station"], r["onset"][:21]) in dificil:
            et, grupo = 0, dificil[(r["station"], r["onset"][:21])]
        if et is None:
            j0, j1 = np.searchsorted(t_on, float(t) - AISLADO_S), np.searchsorted(t_on, float(t) + AISLADO_S)
            otras = {s for _, s in onsets[j0:j1]} - {r["station"]}
            if len(otras) >= MIN_OTRAS:
                et = "no aislado"
            else:
                et, grupo = 0, f"ruido:{r['station']}:{t.strftime('%Y%m%d')}"
        out.append((et, grupo))
    return out


def vivo_todos(args):
    red, ahora = _red(), UTCDateTime()
    regs = []
    for ruta in args.medidas or []:
        for l in open(ruta, encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("medidas") and r.get("station"):
                regs.append(r)
    if not regs:
        print("El registro de medidas está vacío.")
        return None
    desde = min(UTCDateTime(r["onset"]) for r in regs) - 3600
    evs = catalogo_regional(desde, ahora, args.detecciones)
    print(f"{len(regs)} disparos en el registro de medidas; {len(evs)} sismos de catálogo para etiquetarlos",
          file=sys.stderr)
    etiquetas = etiquetar_todos(regs, evs, red, ahora, ruido_dificil(args.detecciones, red, ahora))
    X, y, g, info, horas, motivos = [], [], [], [], [], {}
    for r, (et, grupo) in zip(regs, etiquetas):
        if et not in (0, 1):
            motivos[et] = motivos.get(et, 0) + 1
            continue
        X.append([np.nan if x is None else x for x in r["medidas"]]), y.append(et), g.append(grupo)
        info.append(f"vivo|{r['station']}|{r['station']}|{r['onset']}")
        horas.append(float(UTCDateTime(r["onset"])))
    y = np.array(y)
    print(f"Etiquetados: {int((y == 1).sum())} de sismo, {int((y == 0).sum())} de ruido; fuera: {motivos}")
    if not len(y):
        return None
    np.savez_compressed(args.salida, X=np.array(X, float), y=y, grupo=np.array(g), info=np.array(info),
                        hora=np.array(horas), nombres=np.array(NOMBRES))
    print(f"-> {args.salida}")
    return args.salida


# ---------------------------------------------------------------- historia
def historia(args):
    """Ejemplos de los disparos en vivo anteriores al registro de medidas (datos/disparos.jsonl,
    desde oct-2026): se etiquetan como en etiquetar_todos() y se calculan sus medidas con la
    señal archivada del SGC (las mismas estaciones que llegan por EarthScope). Se usan todos los
    de sismo y una muestra de --ruido de ruido (la mitad del ruido difícil, si hay)."""
    from evaluacion.fuentes import ClienteMixto
    red, ahora = _red(), UTCDateTime()
    regs = []
    desde = UTCDateTime(args.desde) if args.desde else None
    hasta = UTCDateTime(args.hasta) if args.hasta else None
    for l in open(args.disparos, encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if not r.get("station") or not r.get("onset"):
            continue
        t = UTCDateTime(r["onset"])
        if (desde and t < desde) or (hasta and t >= hasta):
            continue
        regs.append(r)
    print(f"{len(regs)} disparos en {args.disparos}", file=sys.stderr)
    t0 = min(UTCDateTime(r["onset"]) for r in regs) - 3600
    t1 = max(UTCDateTime(r["onset"]) for r in regs) + 60
    evs = catalogo_regional(t0, t1, args.detecciones)
    dif = ruido_dificil(args.detecciones, red, ahora)
    et = etiquetar_todos(regs, evs, red, ahora, dif)
    sismo = [(r, g) for r, (e, g) in zip(regs, et) if e == 1]
    ruido_d = [(r, g) for r, (e, g) in zip(regs, et) if e == 0 and g.startswith("det:")]
    ruido_f = [(r, g) for r, (e, g) in zip(regs, et) if e == 0 and not g.startswith("det:")]
    rnd = random.Random(1)
    n_d = min(len(ruido_d), args.ruido // 2)
    ruido = rnd.sample(ruido_d, n_d) + rnd.sample(ruido_f, min(len(ruido_f), args.ruido - n_d))
    print(f"Etiquetados: {len(sismo)} de sismo, {len(ruido_d)} de ruido difícil, {len(ruido_f)} de ruido aislado; "
          f"se usan {len(sismo)} + {len(ruido)}", file=sys.stderr)
    cliente = ClienteMixto()
    X, y, g, info, horas = [], [], [], [], []
    for k, ((r, grupo), lab) in enumerate([(x, 1) for x in sismo] + [(x, 0) for x in ruido]):
        e = red.get(r["station"])
        if not e or not e.get("sensibilidad"):
            continue
        pk = {"onset": r["onset"], "ratio": r.get("ratio", 5)}
        v = _rellenar(cliente, e, r["station"], pk, args.cache)
        if v is None:
            continue
        X.append(v), y.append(lab), g.append(grupo)
        info.append(f"historia|{r['station']}|{r['station']}|{r['onset']}")
        horas.append(float(UTCDateTime(r["onset"])))
        if k % 200 == 0:
            print(f"  {k}: {sum(y)} de sismo, {len(y) - sum(y)} de ruido con medidas", file=sys.stderr)
    y = np.array(y)
    np.savez_compressed(args.salida, X=np.array(X, float), y=y, grupo=np.array(g), info=np.array(info),
                        hora=np.array(horas), nombres=np.array(NOMBRES))
    print(f"{int((y == 1).sum())} de sismo y {int((y == 0).sum())} de ruido con medidas -> {args.salida}")


# ---------------------------------------------------------------- vivo
def vivo(args):
    if getattr(args, "todos", False):
        return vivo_todos(args)
    red, ahora = _red(), UTCDateTime()
    medidas_vivo = {}
    for ruta in args.medidas or []:
        for l in open(ruta, encoding="utf-8"):
            r = json.loads(l)
            medidas_vivo[(r["station"], r["onset"][:21])] = r
    X, y, g, info, sentido = [], [], [], [], []
    motivos, rellenados, sin_medidas = {}, 0, 0
    desde = UTCDateTime(args.desde) if args.desde else None
    cliente = None
    for d in _detecciones(args.detecciones):
        if desde and UTCDateTime(d["first_onset"]) < desde:
            continue
        obs = ((d.get("medellin") or {}).get("observada") or {}).get("mmi")
        for sta, pk in d["stations"].items():
            et = etiquetar(d, sta, pk["onset"], red, ahora)
            if et not in (0, 1):
                motivos[et] = motivos.get(et, 0) + 1
                continue
            r = medidas_vivo.get((sta, pk["onset"][:21]))
            v = [np.nan if x is None else x for x in r["medidas"]] if r else None
            if v is None and args.rellenar:
                if cliente is None:
                    from evaluacion.fuentes import ClienteMixto
                    cliente = ClienteMixto()
                v = _rellenar(cliente, red[sta], sta, pk, args.rellenar)
                rellenados += v is not None
            if v is None:
                sin_medidas += 1
                continue
            X.append(v), y.append(et), g.append(_grupo(d)), info.append(f"vivo|{d['id']}|{sta}|{pk['onset']}")
            sentido.append(bool(obs is not None and obs >= 2))
    print(f"Disparos sin etiqueta: {motivos}; sin medidas: {sin_medidas}; rellenados con la señal archivada: {rellenados}")
    if not X:
        print("Sin ejemplos todavía.")
        return
    y = np.array(y)
    np.savez_compressed(args.salida, X=np.array(X, float), y=y, grupo=np.array(g), info=np.array(info),
                        sentido=np.array(sentido), nombres=np.array(NOMBRES))
    print(f"{len(y)} ejemplos en vivo: {int(y.sum())} de sismo ({sum(sentido)} de detecciones sentidas en HEL), "
          f"{int((y == 0).sum())} de ruido, {len(set(g))} grupos -> {args.salida}")


def _rellenar(cliente, e, sta, pk, cache):
    onset = UTCDateTime(pk["onset"])
    f = os.path.join(cache, f"{sta}_{onset.strftime('%Y%m%dT%H%M%S')}.mseed")
    try:
        if not os.path.exists(f):
            if os.path.exists(f + ".vacio"):
                return None
            st = cliente.get_waveforms_bulk([(e["red"], sta, e.get("ubicacion") or "*", e["canal"][:2] + "?",
                                              onset - 60, onset + 10)])
            if not st:
                open(f + ".vacio", "w").close()
                return None
            os.makedirs(cache, exist_ok=True)
            st.write(f, format="MSEED")
        st = read(f)
        st.merge(method=1, fill_value="interpolate")
        z = st.select(component="Z")
        hs = [t for t in st if t.stats.channel[-1] in "EN12"]
        return medidas(z[0], hs, onset, e["sensibilidad"], e.get("unidades") == "M/S**2", pk["ratio"]) if z else None
    except Exception as err:
        print(f"  {sta} {pk['onset']}: {type(err).__name__}", file=sys.stderr)
        return None


# ---------------------------------------------------------------- entrenar
def _modelo_nuevo():
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    return make_pipeline(SimpleImputer(strategy="median"),
                         RandomForestClassifier(n_estimators=300, min_samples_leaf=3, class_weight="balanced",
                                                n_jobs=-1, random_state=1))


def entrenar(args):
    import joblib
    from sklearn.model_selection import GroupKFold, cross_val_predict
    X, y, g, info = _ejemplos(args.ejemplos)
    print(f"{len(y)} disparos ({int(y.sum())} de sismo) de {len(set(g))} sismos o detecciones")
    p = cross_val_predict(_modelo_nuevo(), X, y, groups=g, cv=GroupKFold(5), method="predict_proba")[:, 1]
    _tabla(p, y, "Validación cruzada agrupada por sismo (5 partes)")
    modelo = _modelo_nuevo()
    modelo.fit(X, y)
    modelo[-1].n_jobs = 1
    imp = modelo[-1].feature_importances_
    print("Medidas más útiles:", ", ".join(f"{NOMBRES[i]} {imp[i]:.2f}" for i in np.argsort(imp)[::-1][:6]))
    ahora = dt.datetime.now(dt.timezone.utc)
    conjuntos = []
    for r in args.ejemplos:
        z = np.load(r, allow_pickle=True)
        conjuntos.append({"archivo": os.path.basename(r), "n": int(len(z["y"])), "sismo": int(z["y"].sum())})
    ficha = {"version": "clf-" + ahora.strftime("%Y%m%d-%H%M"), "fecha": ahora.isoformat(timespec="seconds"),
             "conjuntos": conjuntos, "n": int(len(y)), "sismo": int(y.sum()), "umbral": config.CLASIFICADOR_UMBRAL,
             "validacion": {f"{u:.1f}": {"sismos_conservados": round(float(np.mean(p[y == 1] >= u)), 4),
                                         "ruido_descartado": round(float(np.mean(p[y == 0] < u)), 4)} for u in UMBRALES},
             "grupos": sorted(set(g))}
    joblib.dump({"modelo": modelo, "nombres": NOMBRES, "ventana_s": VENTANA_S, "ficha": ficha}, args.modelo)
    np.savez_compressed(args.modelo + ".cv.npz", info=info, p=p, y=y, grupo=g)
    sin_grupos = {k: v for k, v in ficha.items() if k != "grupos"}
    json.dump(sin_grupos, open(args.modelo + ".ficha.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"candidato {ficha['version']} -> {args.modelo}")


# ---------------------------------------------------------------- comparar / promover
def _umbral_de(m):
    u = (m.get("ficha") or {}).get("umbral")
    return float(u) if u is not None else config.CLASIFICADOR_UMBRAL


def _igualar(pa, pc, y, ua):
    """Compara dos modelos con el MISMO ruido descartado, no con el mismo umbral: el actual
    con su umbral ua; el candidato con el umbral más bajo que descarta al menos ese ruido.
    Devuelve (sa, ra, uc, sc, rc) = sismos conservados y ruido descartado de cada uno."""
    pa, pc, y = np.asarray(pa, float), np.asarray(pc, float), np.asarray(y, int)
    sa, ra = float(np.mean(pa[y == 1] >= ua)), float(np.mean(pa[y == 0] < ua))
    uc = UMBRAL_MAX
    for u in np.round(np.arange(UMBRAL_MIN, UMBRAL_MAX + 1e-9, 0.01), 2):
        if np.mean(pc[y == 0] < u) >= ra:
            uc = float(u)
            break
    return sa, ra, uc, float(np.mean(pc[y == 1] >= uc)), float(np.mean(pc[y == 0] < uc))


def _grupos_entrenamiento(m, ruta_npz):
    f = m.get("ficha") or {}
    if f.get("grupos"):
        return set(f["grupos"])
    if ruta_npz:
        return set(map(str, np.load(ruta_npz, allow_pickle=True)["grupo"]))
    return None


def comparar(args):
    cand, act = _cargar_modelo(args.candidato), _cargar_modelo(args.actual)
    X, y, g, info = _ejemplos(args.ejemplos)
    ga = _grupos_entrenamiento(act, args.grupos_actual)
    if ga is None:
        sys.exit("No se sabe con qué sismos se entrenó el modelo actual: pase --grupos-actual")
    fuera = np.array([x not in ga for x in g])
    if not fuera.any():
        sys.exit("Todos los ejemplos los vio el modelo actual al entrenar: no hay con qué comparar")
    cv = np.load(args.candidato + ".cv.npz", allow_pickle=True)
    p_cv = dict(zip(map(str, cv["info"]), cv["p"]))
    gc = set((cand.get("ficha") or {}).get("grupos") or [])
    Xf, yf, gf, inf = X[fuera], y[fuera], g[fuera], info[fuera]
    pc = np.array([p_cv[i] if i in p_cv else (np.nan if gg in gc else None) for i, gg in zip(inf, gf)], dtype=object)
    sin = np.array([v is None for v in pc])
    if sin.any():
        pc[sin] = cand["modelo"].predict_proba(Xf[sin])[:, 1]
    pc = pc.astype(float)
    pa = act["modelo"].predict_proba(Xf)[:, 1]
    ok = ~np.isnan(pc)
    print(f"Comparación en {ok.sum()} disparos de {len(set(gf[ok]))} sismos que el modelo actual no vio "
          f"(el candidato, por validación cruzada o porque tampoco los vio)")
    _tabla(pa[ok], yf[ok], f"Actual ({_version(act)})")
    _tabla(pc[ok], yf[ok], f"Candidato ({_version(cand)})")
    ua = _umbral_de(act)
    sa, ra, uc, sc, rc = _igualar(pa[ok], pc[ok], yf[ok], ua)
    mejor = sc >= sa + MEJORA_MIN and rc >= ra
    print(f"\nCon el mismo ruido descartado: actual (umbral {ua:.2f}) {sa:.1%} / {ra:.1%}, "
          f"candidato (umbral {uc:.2f}) {sc:.1%} / {rc:.1%} "
          f"(sismos conservados / ruido descartado) -> {'MEJOR' if mejor else 'no es mejor'}")
    return mejor, uc


def promover(args):
    import joblib
    mejor, uc = comparar(args) if not args.forzar else (True, None)
    if not mejor:
        sys.exit("No se promueve: el candidato no es mejor (use --forzar para hacerlo igual)")
    cand = _cargar_modelo(args.candidato)
    if uc is not None:
        cand.setdefault("ficha", {})["umbral"] = uc
    carpeta = os.path.join(os.path.dirname(args.actual), "modelos")
    os.makedirs(carpeta, exist_ok=True)
    if os.path.exists(args.actual):
        act = _cargar_modelo(args.actual)
        shutil.copy2(args.actual, os.path.join(carpeta, _version(act) + ".joblib"))
    tmp = args.actual + ".tmp"
    joblib.dump(cand, tmp)
    os.replace(tmp, args.actual)  # el servicio lo nota y lo carga
    f = dict(cand.get("ficha") or {})
    f.pop("grupos", None)
    f["promovido"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with open(os.path.join(carpeta, "registro.jsonl"), "a", encoding="utf-8") as r:
        r.write(json.dumps(f, ensure_ascii=False) + "\n")
    print(f"{f.get('version')} (umbral {f.get('umbral')}) -> {args.actual}. El servicio lo carga solo.")


# ---------------------------------------------------------------- ciclo
PESO_VIVO = 3          # cada disparo en vivo pesa como tres del repaso: es el ruido de verdad
PRUEBA_FRACCION = 0.3  # de cada clase, los disparos en vivo más recientes se guardan para comparar
MIN_PRUEBA = (5, 100)  # mínimo de disparos de sismo y de ruido para decidir


def ciclo(args):
    """Ejemplos en vivo, candidato, comparación en los más recientes y promoción si es mejor."""
    import joblib
    os.makedirs(args.trabajo, exist_ok=True)
    ahora = dt.datetime.now(dt.timezone.utc)
    reg = {"fecha": ahora.isoformat(timespec="seconds")}
    a = argparse.Namespace(medidas=[args.medidas], detecciones=args.detecciones, todos=True,
                           salida=os.path.join(args.trabajo, "vivo.npz"))
    if vivo_todos(a) is None:
        reg["resultado"] = "sin ejemplos en vivo"
        return _anotar_ciclo(args, reg)
    v = dict(np.load(a.salida, allow_pickle=True))
    if args.historia and os.path.exists(args.historia):
        # los disparos en vivo de antes del registro de medidas (paso "historia"): mismo trato
        h = np.load(args.historia, allow_pickle=True)
        nuevos = v["hora"] > h["hora"].max()
        v = {k: np.concatenate([h[k], v[k][nuevos]]) for k in ("X", "y", "hora")}
        reg["historia"] = int(len(h["y"]))
    # prueba: el 30 % más reciente de CADA clase (los sismos llegan a rachas; si se corta por
    # fecha sin más, una semana tranquila deja la prueba sin sismos)
    ent, pru = [], []
    for c in (0, 1):
        i = np.flatnonzero(v["y"] == c)
        i = i[np.argsort(v["hora"][i])]
        corte = int(len(i) * (1 - PRUEBA_FRACCION))
        ent.append(i[:corte]); pru.append(i[corte:])
    ent, pru = np.concatenate(ent), np.concatenate(pru)
    yp = v["y"][pru]
    reg.update(vivo_sismo=int((v["y"] == 1).sum()), vivo_ruido=int((v["y"] == 0).sum()),
               prueba_sismo=int((yp == 1).sum()), prueba_ruido=int((yp == 0).sum()))
    Xb, yb, gb, _ = _ejemplos(args.base)
    X = np.vstack([Xb, v["X"][ent]])
    y = np.concatenate([yb, v["y"][ent]])
    w = np.concatenate([np.ones(len(yb)), np.full(len(ent), PESO_VIVO)])
    modelo = _modelo_nuevo()
    modelo.fit(X, y, randomforestclassifier__sample_weight=w)
    modelo[-1].n_jobs = 1
    act = _cargar_modelo(args.actual)
    pa = act["modelo"].predict_proba(v["X"][pru])[:, 1]
    pc = modelo.predict_proba(v["X"][pru])[:, 1]
    ua = _umbral_de(act)
    suficientes = (yp == 1).sum() >= MIN_PRUEBA[0] and (yp == 0).sum() >= MIN_PRUEBA[1]
    if (yp == 1).any() and (yp == 0).any():
        sa, ra, uc, sc, rc = _igualar(pa, pc, yp, ua)
    else:
        sa = ra = sc = rc = float("nan"); uc = ua
    _tabla(pa, yp, f"Actual ({_version(act)}) en los {len(pru)} disparos en vivo más recientes")
    _tabla(pc, yp, "Candidato en los mismos disparos (no los vio al entrenar)")
    version = "clf-" + ahora.strftime("%Y%m%d-%H%M")
    reg.update(version_actual=_version(act), candidato=version,
               actual={"umbral": ua, "sismos_conservados": round(sa, 4), "ruido_descartado": round(ra, 4)},
               nuevo={"umbral": uc, "sismos_conservados": round(sc, 4), "ruido_descartado": round(rc, 4)})
    mejor = bool(suficientes and sc >= sa + MEJORA_MIN and rc >= ra)
    reg["resultado"] = ("promovido" if mejor and not args.solo_comparar else
                        "mejor (no se promueve: --solo-comparar)" if mejor else
                        "faltan datos para decidir" if not suficientes else "no es mejor")
    print(f"\nCon el mismo ruido descartado: actual (umbral {ua:.2f}) {sa:.1%} / {ra:.1%}, "
          f"candidato (umbral {uc:.2f}) {sc:.1%} / {rc:.1%} "
          f"(sismos conservados / ruido descartado) -> {reg['resultado']}")
    if mejor and not args.solo_comparar:
        # el candidato definitivo se entrena con todo lo que hay, también los de prueba
        Xt = np.vstack([Xb, v["X"]])
        yt = np.concatenate([yb, v["y"]])
        wt = np.concatenate([np.ones(len(yb)), np.full(len(v["y"]), PESO_VIVO)])
        final = _modelo_nuevo()
        final.fit(Xt, yt, randomforestclassifier__sample_weight=wt)
        final[-1].n_jobs = 1
        ficha = {"version": version, "fecha": reg["fecha"], "n": int(len(yt)), "sismo": int(yt.sum()),
                 "vivo": int(len(v["y"])), "peso_vivo": PESO_VIVO, "umbral": uc,
                 "comparacion": {k: reg[k] for k in ("actual", "nuevo", "prueba_sismo", "prueba_ruido")}}
        cand = os.path.join(args.trabajo, version + ".joblib")
        joblib.dump({"modelo": final, "nombres": NOMBRES, "ventana_s": VENTANA_S, "ficha": ficha}, cand)
        carpeta = os.path.join(os.path.dirname(args.actual), "modelos")
        os.makedirs(carpeta, exist_ok=True)
        shutil.copy2(args.actual, os.path.join(carpeta, _version(act) + ".joblib"))
        tmp = args.actual + ".tmp"
        shutil.copy2(cand, tmp)
        os.replace(tmp, args.actual)  # el servicio lo nota y lo carga
        with open(os.path.join(carpeta, "registro.jsonl"), "a", encoding="utf-8") as r:
            r.write(json.dumps(dict(ficha, promovido=reg["fecha"]), ensure_ascii=False) + "\n")
    return _anotar_ciclo(args, reg)


def _anotar_ciclo(args, reg):
    carpeta = os.path.join(os.path.dirname(args.actual), "modelos")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, "ciclos.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(reg, ensure_ascii=False) + "\n")
    return reg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="paso", required=True)
    a = sub.add_parser("sombra")
    a.add_argument("--detecciones")
    a.add_argument("--ejemplos", nargs="*", help="evaluar el modelo sobre estos ejemplos (.npz)")
    a.add_argument("--modelo", default=MODELO_ACTUAL)
    a = sub.add_parser("pequenos")
    a.add_argument("--desde", required=True)
    a.add_argument("--hasta")
    a.add_argument("--cache", required=True)
    a.add_argument("--salida", required=True)
    a.add_argument("--modelo", default=MODELO_ACTUAL)
    a.add_argument("--n", type=int, default=40, help="sismos por clase de magnitud")
    a.add_argument("--km", type=float, default=100, help="distancia máxima a la estación")
    a.add_argument("--estaciones", type=int, default=6, help="estaciones más cercanas por sismo")
    a = sub.add_parser("vivo")
    a.add_argument("--detecciones", required=True)
    a.add_argument("--medidas", nargs="*")
    a.add_argument("--rellenar", metavar="CACHE", help="bajar la señal de los disparos sin medidas")
    a.add_argument("--desde")
    a.add_argument("--salida", required=True)
    a.add_argument("--todos", action="store_true", help="etiquetar todos los disparos del registro de medidas")
    a = sub.add_parser("entrenar")
    a.add_argument("ejemplos", nargs="+")
    a.add_argument("--modelo", required=True)
    for nombre in ("comparar", "promover"):
        a = sub.add_parser(nombre)
        a.add_argument("--candidato", required=True)
        a.add_argument("--actual", default=MODELO_ACTUAL)
        a.add_argument("--ejemplos", nargs="+", required=True)
        a.add_argument("--grupos-actual", help="ejemplos con que se entrenó el modelo actual (si no trae ficha)")
        if nombre == "promover":
            a.add_argument("--forzar", action="store_true")
    a = sub.add_parser("historia")
    a.add_argument("--disparos", default=os.path.join(RAIZ, "datos", "disparos.jsonl"))
    a.add_argument("--detecciones", default=os.path.join(RAIZ, "datos", "sismos-detectados.geojson"))
    a.add_argument("--desde")
    a.add_argument("--hasta")
    a.add_argument("--ruido", type=int, default=3000, help="disparos de ruido a usar")
    a.add_argument("--cache", required=True)
    a.add_argument("--salida", required=True)
    a = sub.add_parser("ciclo")
    a.add_argument("--medidas", default=os.path.join(RAIZ, "datos", "medidas-disparos.jsonl"))
    a.add_argument("--detecciones", default=os.path.join(RAIZ, "datos", "sismos-detectados.geojson"))
    a.add_argument("--base", nargs="+", required=True, help="ejemplos del repaso (.npz)")
    a.add_argument("--actual", default=MODELO_ACTUAL)
    a.add_argument("--trabajo", default=os.path.join(RAIZ, "datos", "aprendizaje"))
    a.add_argument("--historia", default=os.path.join(RAIZ, "datos", "aprendizaje", "historia.npz"),
                   help="disparos en vivo de antes del registro de medidas (paso historia)")
    a.add_argument("--solo-comparar", action="store_true", help="no promover aunque sea mejor")
    args = ap.parse_args()
    {"historia": historia, "ciclo": ciclo, "sombra": sombra, "pequenos": pequenos, "vivo": vivo, "entrenar": entrenar,
     "comparar": comparar, "promover": promover}[args.paso](args)


if __name__ == "__main__":
    main()
