"""Corrige el historial: entradas "Reportado por un catálogo" que eran sismos que las
estaciones sí detectaron (el catálogo publicó después de la búsqueda de 30 min).

Para cada entrada solo-catálogo busca una detección de las estaciones cuyo cruce (por llegadas
y ubicación, server.best_match) acepte ese mismo sismo; le pega el catálogo a la detección y
marca la entrada como fusionada. No consulta los catálogos: usa los sismos ya guardados.

Uso: python tools/fusionar_duplicados.py ARCHIVO.geojson [--escribir]
     con --escribir deja ARCHIVO-fusionado.geojson (el original no se toca)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from obspy import UTCDateTime  # noqa: E402

import sources  # noqa: E402
import store  # noqa: E402
from rectificar import to_det  # noqa: E402
from server import PRIORITY_ORDER, best_match, in_window  # noqa: E402


def main():
    entrada = Path(sys.argv[1])
    fc = json.loads(entrada.read_text(encoding="utf-8"))
    feats = {f["id"]: f for f in fc["features"]}
    dets = {i: to_det(f) for i, f in feats.items() if f["properties"].get("deteccion")}
    estaciones = [d for d in dets.values() if d.get("stations") and not d.get("test")]
    cambiadas = set()
    for d in dets.values():
        if d.get("stations") or d.get("fusionada_en"):
            continue
        evs = []
        for name, e in d.get("catalog", {}).items():
            e = dict(e, time=UTCDateTime(e["time"]))
            evs.append((name, e))
        for s in sorted(estaciones, key=lambda s: abs(s["first_onset"] - d["first_onset"])):
            if abs(s["first_onset"] - d["first_onset"]) > 900:
                continue
            pegados = []
            for name, e in evs:
                if in_window(s, e) and (m := best_match(s, [e])):
                    level, dist, hyp = sources.priority(m)
                    s.setdefault("catalog", {})[name] = dict(m, priority=level, distance_km=dist, hypo_km=hyp)
                    pegados.append(name)
            if pegados:
                s["priority"] = max((e["priority"] for e in s["catalog"].values()), key=PRIORITY_ORDER.index)
                d["fusionada_en"] = s["id"]
                cambiadas |= {s["id"], d["id"]}
                print(f"{d['id']} -> {s['id']}  ({'+'.join(pegados)}: "
                      f"M{evs[0][1]['mag']} {evs[0][1]['place']})")
                break
    n = sum(1 for i in cambiadas if not dets[i].get("stations"))
    print(f"\n{n} entradas solo-catálogo fusionadas en detecciones de las estaciones")
    if "--escribir" in sys.argv:
        for i in cambiadas:
            f = store._feature(dets[i])
            f["properties"]["actualizado"] = feats[i]["properties"].get("actualizado")
            feats[i] = f
        fc["features"] = sorted(feats.values(), key=lambda f: f["properties"].get("primera_senal") or "")
        salida = entrada.with_name(entrada.stem + "-fusionado.geojson")
        salida.write_text(json.dumps(fc, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Escrito", salida)


if __name__ == "__main__":
    main()
