"""Simula el aviso que tendría Medellín si SismoAlert recibiera toda la red del SGC.

Para cada sismo del catálogo del SGC (ubicación, profundidad y magnitud ya revisadas) calcula
cuándo llegaría la onda P a cada estación (modelo regional del SGC, modelo/ondas.py),
cuándo dispararía la estación (retardo y probabilidad medidos en SismoAlert,
modelo/calibracion.json), cuándo llegaría el dato al servidor (retraso de los paquetes) y en
qué momento habría alerta. Lo compara con la llegada de las ondas P y S a Medellín.

Redes:
- actual:        las 11 estaciones que SismoAlert recibe hoy (config.STATIONS).
- sgc_telemetria: estaciones del SGC con señal en el archivo al día siguiente (las que parecen
                  transmitir en tiempo real; estaciones_sgc.json, sonda más reciente).
- sgc_completa:  las 180 estaciones abiertas de la red CM.
- sgc_sismometros: la red completa sin las estaciones que solo tienen acelerógrafo (las que
                  tienen sismómetro; si tienen los dos, se usa el sismómetro).
Retraso de los datos:
- publico: el medido hoy por la ruta SGC -> EarthScope -> servidor (por estación; las que no
           se han medido, la mediana de la red CM).
- directo: LATENCIA_DIRECTA_S, lo que es usual con conexión directa a la red (supuesto).

Regla de alerta (la del servidor): 3 estaciones con disparo fuerte, o 2 si una es la de
Medellín (HEL), más VENTANA_S de señal para medir la magnitud y PROCESO_S de cálculo.

Cada sismo se repite SORTEOS veces (Monte Carlo) sorteando:
- el error de la magnitud (normal, SIGMA_MAG), que cambia la probabilidad de disparo;
- qué estaciones disparan (cada una con su probabilidad de detección, por
  CLASIFICADOR_CONSERVA: el clasificador sismo/ruido descarta algunos disparos de sismo);
- el error del instante del disparo (calibracion.json);
- el retraso de los datos de cada estación (latencia()).
Se reportan la mediana y los percentiles 10 y 90 del aviso, y la probabilidad de aviso positivo.

Uso: python -m modelo.simular [--mag-min 3.0]
"""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

import config
import intensidad
import sources
from modelo import catalogo_sgc, ondas

AQUI = Path(__file__).parent
RESULTADOS = AQUI / "resultados"
LATENCIA_DIRECTA_S = 2.0   # supuesto: paquetes de 1 s y ~1 s de transmisión
VENTANA_S = 3.0            # señal tras el disparo para estimar la magnitud
PROCESO_S = 1.0            # config.REFRESCO_S
MMI_ACELEROGRAFO = 2.5     # un acelerógrafo solo dispara si la sacudida prevista llega a esto
SORTEOS = 400
SIGMA_MAG = 0.2            # supuesto: incertidumbre de la magnitud del catálogo
# Disparos de sismo que conserva el clasificador sismo/ruido (clasificador.py, umbral 0,5):
# validación cruzada agrupada por sismo, 4.321 disparos de sismo (diciembre de 2026)
CLASIFICADOR_CONSERVA = 0.93
REDES = ("actual", "sgc_telemetria", "sgc_completa", "sgc_sismometros")
RETRASOS = ("publico", "directo")


def redes(cal):
    """nombre -> lista de (código, lat, lon, tiene sismómetro, retraso público s,
    [duración del paquete, viaje mediano, viaje p90] o None)."""
    lat_cm = cal["latencia_cm_mediana_s"]
    medida = cal["latencia_s"]
    inv = json.loads((AQUI.parent / "estaciones_sgc.json").read_text(encoding="utf-8"))["estaciones"]
    reciente = max(next(iter(inv.values()))["archivo"])
    paq, paq_cm = cal.get("latencia_paquete", {}), cal.get("latencia_paquete_cm")
    out = {"actual": [(s, v[3], v[4], True, medida.get(s, lat_cm), paq.get(s, paq_cm))
                      for s, v in config.STATIONS.items()],
           "sgc_telemetria": [], "sgc_completa": [], "sgc_sismometros": []}
    for s, v in inv.items():
        fila = (s, v["lat"], v["lon"], bool(v.get("velocidad")), medida.get(s, lat_cm),
                paq.get(s, paq_cm))
        out["sgc_completa"].append(fila)
        if v.get("velocidad"):
            out["sgc_sismometros"].append(fila)
        if v["archivo"].get(reciente) or v["hoy"]:
            out["sgc_telemetria"].append(fila)
    return out


def _dist(lat, lon, lats, lons):
    r = np.radians
    h = (np.sin(r(lats - lat) / 2) ** 2
         + math.cos(r(lat)) * np.cos(r(lats)) * np.sin(r(lons - lon) / 2) ** 2)
    return 2 * 6371 * np.arcsin(np.sqrt(h))


class Red:
    def __init__(self, filas):
        self.codigos = [f[0] for f in filas]
        self.lat = np.array([f[1] for f in filas]); self.lon = np.array([f[2] for f in filas])
        self.sismometro = np.array([f[3] for f in filas])
        self.publico = np.array([f[4] for f in filas])
        paq = np.array([f[5] or (0, 1, 1) for f in filas], dtype=float)
        self.paquete, self.viaje = paq[:, 0], paq[:, 1]
        self.sigma_viaje = np.log(paq[:, 2] / paq[:, 1]) / 1.2816   # lognormal con ese p90
        self.local = self.codigos.index(config.LOCAL_STATION) if config.LOCAL_STATION in self.codigos else None


def _mmi(mag, r):
    """intensidad.mmi_aww12 para matrices (mag: sorteos x 1, r: estaciones)."""
    c = intensidad.AWW12
    rm = c["m1"] + c["m2"] * np.exp(mag - 5)
    mmi = c["c0"] + c["c1"] * mag + c["c2"] * np.log(np.sqrt(r ** 2 + rm ** 2))
    return mmi + np.where(r > 50, c["c4"] * np.log(np.maximum(r, 50) / 50), 0)


def latencia(red, ret, rng, k):
    """Retraso de los datos sorteado (k sorteos x estaciones), con mediana = el medido.

    publico: el disparo cae en cualquier punto del paquete (uniforme en su duración) y el viaje
    del paquete al servidor es lognormal con la mediana y el p90 medidos por estación.
    directo: LATENCIA_DIRECTA_S con paquetes de 1 s.
    """
    n = len(red.codigos)
    u = rng.random((k, n)) - 0.5
    if ret == "directo":
        return LATENCIA_DIRECTA_S - u
    z = rng.standard_normal((k, n))
    return red.publico - u * red.paquete + red.viaje * (np.exp(red.sigma_viaje * z) - 1)


def simular_sismo(ev, red, cal, rng):
    """Por tipo de retraso: hora de la alerta en cada sorteo (inf = sin alerta)."""
    d = _dist(ev["lat"], ev["lon"], red.lat, red.lon)
    prof = ev["prof"] or 0
    r = np.maximum(np.hypot(d, prof), 1)
    tp = ondas.P(d, prof)
    det = cal["deteccion"]
    mag = ev["mag"] + rng.normal(0, SIGMA_MAG, (SORTEOS, 1))
    p = 1 / (1 + np.exp(-(det["a"] + det["b_mag"] * mag + det["c_log10_r"] * np.log10(r))))
    p = np.where(red.sismometro, p, (_mmi(mag, r) >= MMI_ACELEROGRAFO).astype(float))
    p = p * CLASIFICADOR_CONSERVA
    n = len(d)
    dispara = rng.random((SORTEOS, n)) < p
    t = tp + cal["retardo_disparo_s"] + rng.normal(0, cal["sigma_disparo_s"], (SORTEOS, n))
    out = {}
    for nombre in RETRASOS:
        tl = np.where(dispara, t + latencia(red, nombre, rng, SORTEOS), np.inf)
        orden = np.sort(tl, axis=1)
        t3 = orden[:, 2] if n >= 3 else np.full(SORTEOS, np.inf)
        if red.local is not None:
            t3 = np.minimum(t3, np.maximum(orden[:, 1], tl[:, red.local]))
        out[nombre] = t3 + VENTANA_S + PROCESO_S
    cerca = int(np.argmin(d))
    return out, red.codigos[cerca], float(d[cerca])


def correr(mag_min):
    cal = json.loads((AQUI / "calibracion.json").read_text(encoding="utf-8"))
    rs = {k: Red(v) for k, v in redes(cal).items()}
    rng = np.random.default_rng(2026)
    filas = []
    for ev in catalogo_sgc.cargar():
        if ev["mag"] < mag_min:
            continue
        prof = ev["prof"] or 0
        dm = sources.distance_km(*config.MEDELLIN, ev["lat"], ev["lon"])
        rm = math.hypot(dm, prof)
        mmi, sigma = intensidad.mmi_medellin(ev["mag"], max(rm, 1), prof)
        fila = {"id": ev["id"], "hora": ev["hora"], "lat": ev["lat"], "lon": ev["lon"],
                "prof_km": prof, "mag": ev["mag"], "lugar": _texto(ev.get("lugar")),
                "km_medellin": round(dm), "mmi_medellin": round(mmi, 1),
                "prob_sentido": round(intensidad.prob_excedencia(mmi, sigma, config.ALERTA_MMI), 2),
                "reportes_sentido": ev.get("sentido") or 0,
                "p_medellin_s": round(ondas.p_time(dm, prof), 1),
                "s_medellin_s": round(ondas.s_time(dm, prof), 1)}
        for red in REDES:
            res, cerca, dcerca = simular_sismo(ev, rs[red], cal, rng)
            fila[f"{red}_cercana"] = cerca
            fila[f"{red}_cercana_km"] = round(dcerca)
            for ret in RETRASOS:
                alerta = res[ret]
                ok = np.isfinite(alerta)
                prob, t = float(ok.mean()), (float(np.median(alerta[ok])) if ok.any() else None)
                k = f"{red}_{ret}"
                fila[f"{k}_prob"] = round(prob, 2)
                fila[f"{k}_alerta_s"] = None if t is None else round(t, 1)
                fila[f"{k}_aviso_p_s"] = None if t is None else round(fila["p_medellin_s"] - t, 1)
                fila[f"{k}_aviso_s_s"] = None if t is None else round(fila["s_medellin_s"] - t, 1)
                # sobre todos los sorteos (sin alerta = sin aviso): rango y prob. de aviso
                aviso = fila["s_medellin_s"] - alerta
                for q in (10, 50, 90):
                    x = float(np.percentile(aviso, q, method="nearest"))
                    fila[f"{k}_aviso_s_p{q}"] = round(x, 1) if np.isfinite(x) else None
                fila[f"{k}_prob_aviso"] = round(float((aviso > 0).mean()), 2)
        filas.append(fila)
    RESULTADOS.mkdir(exist_ok=True)
    with open(RESULTADOS / "simulacion.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader(); w.writerows(filas)
    resumen = {"sismos": len(filas), "mag_min": mag_min,
               "periodo": [filas[0]["hora"][:10], filas[-1]["hora"][:10]],
               "estaciones": {k: len(v.codigos) for k, v in rs.items()},
               "supuestos": {"latencia_directa_s": LATENCIA_DIRECTA_S, "ventana_s": VENTANA_S,
                             "proceso_s": PROCESO_S, "mmi_acelerografo": MMI_ACELEROGRAFO,
                             "sorteos": SORTEOS, "sigma_mag": SIGMA_MAG},
               "grupos": {}}
    grupos = {"posibles_sentidos_en_medellin (prob. de MMI>=2 de 0,30 o más)":
                  [f for f in filas if f["prob_sentido"] >= config.ALERTA_PROB_MAGNITUD],
              "M>=4": [f for f in filas if f["mag"] >= 4],
              "todos": filas}
    for g, fs in grupos.items():
        resumen["grupos"][g] = {"sismos": len(fs), "escenarios": {}}
        print(f"\n== {g}: {len(fs)} sismos")
        print("red             retraso  alertados  aviso P  aviso S  antes de P  antes de S  prob. aviso S")
        for red in REDES:
            for ret in RETRASOS:
                k = f"{red}_{ret}"
                al = [f for f in fs if f[f"{k}_prob"] >= 0.5]
                ap = [f[f"{k}_aviso_p_s"] for f in al]
                av = [f[f"{k}_aviso_s_s"] for f in al]
                e = {"alertados": len(al),
                     "aviso_p_mediana_s": round(float(np.median(ap)), 1) if al else None,
                     "aviso_s_mediana_s": round(float(np.median(av)), 1) if al else None,
                     "alerta_antes_de_p": sum(1 for x in ap if x > 0),
                     "alerta_antes_de_s": sum(1 for x in av if x > 0),
                     "prob_aviso_s_media": round(float(np.mean([f[f"{k}_prob_aviso"] for f in fs])), 2)
                     if fs else None}
                resumen["grupos"][g]["escenarios"][k] = e
                print(f"{red:15s} {ret:8s} {e['alertados']:9d}  {e['aviso_p_mediana_s']!s:>7s}  "
                      f"{e['aviso_s_mediana_s']!s:>7s}  {e['alerta_antes_de_p']:10d}  "
                      f"{e['alerta_antes_de_s']:10d}  {e['prob_aviso_s_media']!s:>13s}")
    (RESULTADOS / "resumen.json").write_text(json.dumps(resumen, indent=1, ensure_ascii=False),
                                             encoding="utf-8")
    return filas


def _texto(s):
    """La API del SGC a veces manda los nombres con la codificación rota."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeError, AttributeError):
        return s


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mag-min", type=float, default=3.0)
    correr(ap.parse_args().mag_min)
