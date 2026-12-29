"""¿Qué ganaría la alerta con toda la red del SGC? Repaso con señal real y el código en vivo.

La página de simulación lo estima con un modelo sintético. Aquí se responde con la alerta de
verdad (detector, asociador, ubicador, magnitud y PLUM, como caja negra en repaso.py),
alimentada con la señal archivada del SGC de las ~180 estaciones del inventario (red.json),
y se compara con la misma alerta alimentada solo con las estaciones de hoy.

1. red: escribe red-completa.json, una copia de red.json donde todas las estaciones locales
   en prueba pasan a activas y llegan por la fuente "sgc". El repaso la usa con
     SISMOALERT_RED=red-completa.json SISMOALERT_FUENTES=sgc,earthscope
   (las que no tengan señal archivada en la fecha de cada sismo simplemente no participan).
   Con --solo-velocidad quedan fuera los acelerógrafos: en la primera prueba, los urbanos
   (MAN1C, ARMEC, CPOP6...) armaban detecciones de ruido entre estaciones lejanas.
2. lote: escoge los sismos con las intensidades ya medidas en HEL para la calibración
   (tools/calibrar_intensidad.py: catálogo del USGS desde 2011, M ≥ 3,5 a menos de 1.000 km):
   todos los sentidos en HEL (MMI ≥ 2 sobre el ruido), los no sentidos a los que la ecuación
   les daba MMI ≥ 1,5 y una muestra del resto del mismo tamaño que los sentidos, como
   lote_historico.py. Luego mide con observado.py la hora de cada cruce de umbral en los
   sitios de hoy, que es lo que necesita el evaluador.

Uso (desde la raíz del repositorio):
  python -m evaluacion.red_completa red
  python -m evaluacion.red_completa lote --cat CAT_HEL.json --obs-cal OBS_HEL.json --salida lote/
  python -m evaluacion.repaso senal lote/sismos.pickle --salida lote/decisiones-hoy.jsonl
  SISMOALERT_RED=red-completa.json SISMOALERT_FUENTES=sgc,earthscope \\
      python -m evaluacion.repaso senal lote/sismos.pickle --salida lote/decisiones-completa.jsonl
  python -m evaluacion.evaluar --decisiones lote/decisiones-hoy.jsonl --catalogos lote/cat.pickle \\
      --universo lote/sismos.pickle --obs lote/obs.json --sin-medir
"""
import argparse
import copy
import json
import os
import pickle
import random
import sys

from obspy import UTCDateTime

import config
import intensidad
import red

from . import catalogo, observado

MMI_SENTIDO = 2.0
MMI_DUDOSO = 1.5
SERVIDOR_ARCHIVO = "sismo.sgc.gov.co:8080 (archivo FDSN, solo para el repaso)"


def red_completa(salida, solo_velocidad=False):
    d = copy.deepcopy(red.cargar())
    d["descripcion"] = ("Red completa del SGC para el repaso (evaluacion/red_completa.py): "
                        "todas las locales en prueba pasan a activas. No usar en vivo.")
    d["servidores"]["sgc"] = SERVIDOR_ARCHIVO
    n = 0
    for e in d["estaciones"].values():
        if e["grupo"] == "local" and e["estado"] == "prueba" and e["red"] == "CM":
            if solo_velocidad and e.get("unidades") != "M/S":
                continue
            e["estado"] = "activa"
            n += 1
        if e["red"] == "CM" and "sgc" not in e["fuentes"]:
            e["fuentes"].append("sgc")
    with open(salida, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    activas = sum(e["estado"] == "activa" and e["grupo"] == "local" for e in d["estaciones"].values())
    print(f"{salida}: {activas} estaciones locales activas ({n} pasaron de prueba)")


def _evento(x):
    e = dict(x)
    e["time"] = UTCDateTime(e["time"])
    e.setdefault("depth", 10)
    return e


def lote(cat_path, obs_cal_path, salida, semilla=1, n_muestra=None):
    cat = [_evento(x) for x in json.load(open(cat_path, encoding="utf-8"))]
    obs_cal = json.load(open(obs_cal_path, encoding="utf-8"))
    hel = observado.sitios()[observado.MEDELLIN][3:5]  # HEL, o el sitio principal (p. ej. BOG)

    def medida(e):
        o = obs_cal.get(catalogo.clave(e)) or {}
        if "mmi" not in o or o.get("ruido_mmi", 0) >= MMI_SENTIDO:
            return None
        return o["mmi"]

    def prevista(e):
        z = e.get("depth") or 10
        return intensidad.mmi_sitio(observado.MEDELLIN, e["mag"], catalogo.rhyp(e, *hel), z)[0]

    medidos = [e for e in cat if medida(e) is not None]
    sentidos = [e for e in medidos if medida(e) >= MMI_SENTIDO]
    dudosos = [e for e in medidos if medida(e) < MMI_SENTIDO and prevista(e) >= MMI_DUDOSO]
    resto = [e for e in medidos if e not in sentidos and e not in dudosos]
    n = len(sentidos) if n_muestra is None else n_muestra
    muestra = random.Random(semilla).sample(resto, min(n, len(resto)))
    sel = sorted(sentidos + dudosos + muestra, key=lambda e: e["time"])
    print(f"{len(cat)} sismos del catálogo, {len(medidos)} medidos en HEL: sentidos {len(sentidos)}, "
          f"no sentidos con MMI prevista ≥ {MMI_DUDOSO:g} {len(dudosos)}, muestra {len(muestra)}",
          file=sys.stderr)
    os.makedirs(salida, exist_ok=True)
    pickle.dump(sel, open(os.path.join(salida, "sismos.pickle"), "wb"))
    pickle.dump({"USGS": cat, "SGC": []}, open(os.path.join(salida, "cat.pickle"), "wb"))
    observado.medir(sel, os.path.join(salida, "obs.json"))
    print(f"{len(sel)} sismos -> {salida}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paso", choices=("red", "lote"))
    ap.add_argument("--cat")
    ap.add_argument("--obs-cal")
    ap.add_argument("--salida")
    ap.add_argument("--muestra", type=int, help="lote: sismos no sentidos al azar (por omisión, tantos como sentidos)")
    ap.add_argument("--solo-velocidad", action="store_true",
                    help="red: solo sismómetros; los acelerógrafos urbanos disparan mucho con ruido")
    args = ap.parse_args()
    if args.paso == "red":
        red_completa(args.salida or str(red.RAIZ / "red-completa.json"), args.solo_velocidad)
    else:
        lote(args.cat, args.obs_cal, args.salida, n_muestra=args.muestra)


if __name__ == "__main__":
    main()
