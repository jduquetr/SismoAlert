"""Exporta, por sismo y por configuración de red, el resultado de la regla operativa
(magnitud del sistema, bayesiano, p*=0.3) para la ciudad principal. Uso:
python evaluacion/exportar_por_sismo.py <dir_datos> <salida.json> red1 red2 ..."""
import json, pickle, sys
from obspy import UTCDateTime
from evaluacion import evaluar, catalogo, observado, metricas
from evaluacion.catalogo import clave

d, salida, redes = sys.argv[1], sys.argv[2], sys.argv[3:]
cats = catalogo.cargar(f"{d}/cat.pickle")
todos = [e for evs in cats.values() for e in evs]
unicos = catalogo.eventos(cats)
universo = [catalogo.canonico(e, unicos) or e for e in pickle.load(open(f"{d}/sismos.pickle", "rb"))]
obs = json.load(open(f"{d}/obs.json", encoding="utf-8"))
S = observado.MEDELLIN
sitio = observado.sitios()[S]
out = {"sitio": S, "nombre": observado.NOMBRE, "sitio_latlon": sitio[3:5], "sismos": [], "redes": {}}
for e in universo:
    o = observado.de_sitio(obs, e, S) or {}
    pc = None
    try:
        pc = evaluar.Evaluacion([], todos, unicos, [], obs).prediccion_catalogo(e, S)
    except Exception:
        pass
    out["sismos"].append({"id": clave(e), "t": str(e["time"]), "mag": e.get("mag"), "lat": e.get("lat"),
                          "lon": e.get("lon"), "prof": e.get("depth"), "mmi": o.get("mmi"),
                          "ruido": o.get("ruido_mmi"), "mmi_pred_cat": pc[0] if pc else None,
                          "dist_km": catalogo.rhyp(e, *sitio[3:5])})
for r in redes:
    lineas = evaluar.leer_decisiones([f"{d}/decisiones-{r}.jsonl"])
    ev = evaluar.Evaluacion(lineas, todos, unicos, universo, obs)
    fal = {a: {"alta o media": sum(1 for h in ev.falsas.get(a, []) if any(x["nivel"] in ("alta", "media") for x in h))}
           for a in ev.asociadores}
    res = {"falsas": fal.get("bayesiano", {}).get("alta o media"), "por_sismo": {}}
    for e in universo:
        k = clave(e)
        hist = ev.por_evento.get("bayesiano", {}).get(k, [])
        fila = {"detectado": bool(hist),
                "t_det": (hist[0]["emitida"] - e["time"]) if hist else None,
                "mag_sis": next((h["magnitud"]["valor"] for h in reversed(hist) if h.get("magnitud") and h["magnitud"].get("valor") is not None), None),
                "n_est": max((len(h.get("estaciones") or []) for h in hist), default=0)}
        for lat in (16.0, 5.0):
            for u in (2.0, 3.0):
                ev._umbral = u
                t = ev.t_magnitud("bayesiano", e, S, u, 0.3, lat)
                c = metricas.clasificar(observado.de_sitio(obs, e, S), t, u, 0.5)
                fila[f"c{u:g}_{lat:g}"] = None if c is None else [c[0], c[1], c[2]]
            fila[f"t_alerta_{lat:g}"] = None
            ev._umbral = 2.0
            t = ev.t_magnitud("bayesiano", e, S, 2.0, 0.3, lat)
            if t is not None:
                fila[f"t_alerta_{lat:g}"] = t - e["time"]
        res["por_sismo"][k] = fila
    out["redes"][r] = res
    print(r, res["falsas"], file=sys.stderr)
json.dump(out, open(salida, "w", encoding="utf-8"), ensure_ascii=False, default=str)
