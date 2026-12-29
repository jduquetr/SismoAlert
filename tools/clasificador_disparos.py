"""Clasificador de disparos: ¿un disparo del STA/LTA es un sismo o ruido? (Meier et al., 2019)

Con la red del SGC, el ruido que coincide en estaciones distintas arma diez veces más
detecciones sin sismo que con la red de hoy (evaluacion/red_completa.py). Meier et al. (2019)
lo resuelven en cada estación, antes del asociador: con unos segundos de señal tras el disparo,
un clasificador separa los disparos de sismo de los de ruido. Aquí, un bosque aleatorio con
medidas parecidas a las de su tabla 1.

1. datos: ejemplos de los repasos (evaluacion/repaso.py) y la señal en caché (REPASO_CACHE).
   Sismo: disparo de una detección emparejada con el catálogo que cae a menos de RES_MAX_S de
   la P teórica. Ruido: disparo de una detección sin sismo de catálogo. (Una detección sin
   catálogo puede ser un sismo pequeño que el USGS no trae: el ruido queda algo contaminado.)
2. entrenar: bosque aleatorio con validación cruzada agrupada por sismo repasado (no aprende
   del mismo sismo con el que se evalúa); guarda el modelo y muestra la precisión.

Medidas (3 s desde el disparo, en velocidad; los acelerógrafos se integran):
  por banda de frecuencia (8 octavas, 0,25-32 Hz) en la vertical: log10 de la amplitud máxima
  y de su razón con el ruido de antes del disparo; razón horizontal/vertical en 3 bandas;
  razón entre el primer segundo y los dos siguientes (inicio impulsivo o gradual); si es
  acelerógrafo; el STA/LTA del disparo.

Uso (desde la raíz, con la imagen que trae scikit-learn):
  python -m tools.clasificador_disparos datos --decisiones D.jsonl --catalogos cat.pickle \
      --red red-completa.json --cache CACHE --salida ejemplos.npz
  python -m tools.clasificador_disparos entrenar ejemplos.npz --modelo clasificador.joblib
"""
import argparse
import json
import os
import sys

import numpy as np
from obspy import UTCDateTime, read

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from evaluacion import catalogo, evaluar  # noqa: E402

from clasificador import NOMBRES, medidas  # noqa: E402

RES_MAX_S = 3.0


def datos(args):
    red = json.load(open(args.red, encoding="utf-8"))["estaciones"]
    cats = catalogo.cargar(args.catalogos)
    todos = catalogo.eventos(cats)
    lineas = []
    for l in open(args.decisiones, encoding="utf-8"):
        d = json.loads(l)
        if d.get("asociador") != "bayesiano":
            continue
        d["emitida"] = UTCDateTime(d["emitida"])
        d["primer_disparo"] = UTCDateTime(d["primer_disparo"])
        lineas.append(d)
    X, y, grupo, info = [], [], [], []
    vistos = set()
    hist = evaluar.historias(lineas)
    print(f"{len(hist)} detecciones", file=sys.stderr)
    for k, (_, h) in enumerate(hist.items()):
        d = h[-1]
        ev = catalogo.emparejar(d, todos)
        rep = d.get("sismo_repasado", "")
        carpeta = os.path.join(args.cache, rep.replace(":", "_"))
        for sta, p in d["estaciones"].items():
            e = red.get(sta)
            if not e or not e.get("sensibilidad") or (rep, sta, p["onset"]) in vistos:
                continue
            onset = UTCDateTime(p["onset"])
            if ev is not None:
                res = onset - (ev["time"] + catalogo.tiempo_p(ev, e["lat"], e["lon"]))
                if abs(res) > RES_MAX_S:
                    continue
                etiqueta = 1
            else:
                etiqueta = 0
            f = os.path.join(carpeta, sta + ".mseed")
            if not os.path.exists(f):
                continue
            vistos.add((rep, sta, p["onset"]))
            try:
                st = read(f)
                st.merge(method=1, fill_value="interpolate")
                z = st.select(component="Z")
                hs = [t for t in st if t.stats.channel[-1] in "EN12"]
                v = (medidas(z[0], hs, onset, e["sensibilidad"], e.get("unidades") == "M/S**2",
                             p["ratio"]) if z else None)
            except Exception as err:
                print(f"  {rep} {sta}: {type(err).__name__}", file=sys.stderr)
                continue
            if v is None:
                continue
            X.append(v), y.append(etiqueta), grupo.append(rep), info.append(f"{rep}|{sta}|{p['onset']}")
        if k % 200 == 0:
            print(f"  {k}/{len(hist)}: {sum(y)} sismo, {len(y) - sum(y)} ruido", file=sys.stderr)
    np.savez_compressed(args.salida, X=np.array(X, dtype=float), y=np.array(y), grupo=np.array(grupo),
                        info=np.array(info), nombres=np.array(NOMBRES))
    print(f"{len(y)} disparos: {sum(y)} de sismo, {len(y) - sum(y)} de ruido -> {args.salida}")


def entrenar(args):
    import joblib
    from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.model_selection import GroupKFold, cross_val_predict
    from sklearn.pipeline import make_pipeline
    z = np.load(args.ejemplos)
    X, y, g = z["X"], z["y"], z["grupo"]
    print(f"{len(y)} disparos ({y.sum()} de sismo) de {len(set(g))} sismos repasados")
    modelo = make_pipeline(SimpleImputer(strategy="median"),
                           RandomForestClassifier(n_estimators=300, min_samples_leaf=3,
                                                  class_weight="balanced", n_jobs=-1, random_state=1))
    p = cross_val_predict(modelo, X, y, groups=g, cv=GroupKFold(5), method="predict_proba")[:, 1]
    print("Validación cruzada agrupada por sismo (5 partes):")
    print("  umbral  sismos conservados  ruido descartado")
    for u in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
        print(f"  {u:.1f}     {np.mean(p[y == 1] >= u):6.1%}            {np.mean(p[y == 0] < u):6.1%}")
    acc = X[:, NOMBRES.index("acelerografo")] == 1
    for nombre, m in (("sismómetros", ~acc), ("acelerógrafos", acc)):
        if m.any() and (y[m] == 1).any() and (y[m] == 0).any():
            print(f"  {nombre} (umbral 0,5): sismos {np.mean(p[m & (y == 1)] >= .5):.1%} conservados, "
                  f"ruido {np.mean(p[m & (y == 0)] < .5):.1%} descartado (n={m.sum()})")
    modelo.fit(X, y)
    imp = modelo[-1].feature_importances_
    print("Medidas más útiles:", ", ".join(f"{NOMBRES[i]} {imp[i]:.2f}" for i in np.argsort(imp)[::-1][:8]))
    joblib.dump({"modelo": modelo, "nombres": NOMBRES, "ventana_s": VENTANA_S}, args.modelo)
    np.save(args.modelo + ".prob_cv.npy", p)
    print("modelo ->", args.modelo)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="paso", required=True)
    a = sub.add_parser("datos")
    a.add_argument("--decisiones", required=True)
    a.add_argument("--catalogos", required=True)
    a.add_argument("--red", required=True)
    a.add_argument("--cache", required=True)
    a.add_argument("--salida", required=True)
    b = sub.add_parser("entrenar")
    b.add_argument("ejemplos")
    b.add_argument("--modelo", required=True)
    args = ap.parse_args()
    datos(args) if args.paso == "datos" else entrenar(args)


if __name__ == "__main__":
    main()
