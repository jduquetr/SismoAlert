"""Tablas del informe (Medellín y Bogotá) desde la exportación por sismo, con la red y las fuentes
bien configuradas al evaluar. Escribe tabla.json y tabla_bog.json junto a este archivo."""
import json
import sys
from pathlib import Path

AQUI = Path(__file__).parent
sys.path.insert(0, str(AQUI.parent))
import graficos as g  # noqa: E402


def tabla(prefijo, confs):
    C = g.cargar_ciudad(prefijo, confs)
    out = {"sismos": len(C["sismos"]),
           "sentidos": {u: sum(1 for s in C["sismos"] if (s["mmi"] or 0) >= u) for u in (2, 3, 4)}}
    for k, _ in confs:
        if k not in C["redes"]:
            continue
        for lat in (16, 5):
            d = {"falsas": C["redes"][k]["falsas"]}
            for u in (2, 3):
                r = g.resumen_ciudad(C, k, lat, u)
                d[f"mmi{u}"] = {"tp": r["tp"], "fn": r["fn"], "fp": r["fp"],
                                "aviso": round(r["aviso"]) if r["aviso"] is not None else "—"}
            out[f"{k}-{lat}"] = d
    return out


if __name__ == "__main__":
    json.dump(tabla("red-completa", g.CONF_MED), open(AQUI / "tabla.json", "w", encoding="utf-8"), indent=1)
    json.dump(tabla("bogota", g.CONF_BOG), open(AQUI / "tabla_bog.json", "w", encoding="utf-8"), indent=1)
    print("ok")
