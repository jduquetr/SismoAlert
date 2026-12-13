"""Escribe static/modelo-datos.js con lo que necesita la página de simulación (/simulacion).

Junta en un solo archivo: las estaciones (inventario del SGC más las de la red actual que no
son del SGC), la calibración del modelo (modelo/calibracion.json), la corrección de intensidad
de Medellín y los sismos reales del catálogo del SGC desde MAG_MIN, más los de Panamá del USGS. Así la página funciona
igual servida por server.py o abierta como archivo suelto.

Uso: python -m modelo.exportar_web
"""
import json
from pathlib import Path

from obspy import UTCDateTime

import config
import intensidad
import sources
from modelo import catalogo_panama, catalogo_sgc, simular

RAIZ = Path(__file__).parent.parent
SALIDA = RAIZ / "static" / "modelo-datos.js"
# Ciudades con la intensidad calibrada por una estación del SGC (tools/calibrar_intensidad.py
# --estacion X ajustar --salida intensidad_sitios/X.json). HEL.json, si está, reemplaza a
# intensidad_medellin.json en la página porque trae la covarianza para la banda de incertidumbre.
SITIOS_INTENSIDAD = {"BOG": ["Bogotá"], "MAN1C": ["Manizales"], "CIRS": ["Pereira", "Armenia"]}
DIR_SITIOS = RAIZ / "intensidad_sitios"


def intensidad_sitios():
    sitios = []
    for cod, ciudades in SITIOS_INTENSIDAD.items():
        f = DIR_SITIOS / f"{cod}.json"
        if f.exists():
            sitios.append(dict(json.loads(f.read_text(encoding="utf-8")), codigo=cod, ciudades=ciudades))
    hel = DIR_SITIOS / "HEL.json"
    medellin = hel if hel.exists() else RAIZ / "intensidad_medellin.json"
    return json.loads(medellin.read_text(encoding="utf-8")), sitios
MAG_MIN = 3.0


def lista_sismos():
    """Sismos reales para la página: catálogo del SGC desde MAG_MIN más los de Panamá del USGS."""
    sismos = [{"id": e["id"], "t": e["hora"], "lat": e["lat"], "lon": e["lon"], "z": e["prof"] or 0,
               "m": e["mag"], "lugar": simular._texto(e.get("lugar")), "rep": e.get("sentido") or 0}
              for e in catalogo_sgc.cargar() if e["mag"] >= MAG_MIN]
    for s in sismos:
        if "panam" in (s["lugar"] or "").lower():
            s["pan"] = True
    # Los de Panamá que el SGC no publica, del USGS (modelo/catalogo_panama.py). Si el SGC ya
    # tiene el mismo sismo (menos de 20 s y 100 km), se queda el del SGC.
    for e in catalogo_panama.cargar():
        t = UTCDateTime(e["hora"])
        igual = next((s for s in sismos if abs(UTCDateTime(s["t"]) - t) < 20
                      and sources.distance_km(s["lat"], s["lon"], e["lat"], e["lon"]) < 100), None)
        if igual:
            igual["pan"] = True
            continue
        sismos.append({"id": e["id"], "t": e["hora"], "lat": e["lat"], "lon": e["lon"], "z": e["prof"] or 0,
                       "m": e["mag"], "lugar": e["lugar"], "rep": e.get("sentido") or 0, "pan": True,
                       "fuente": "USGS", "tipo_mag": e.get("tipo_mag")})
    sismos.sort(key=lambda s: s["t"])
    return sismos


def exportar():
    cal = json.loads((Path(__file__).parent / "calibracion.json").read_text(encoding="utf-8"))
    redes = simular.redes(cal)
    tele = {f[0] for f in redes["sgc_telemetria"]}
    inv = json.loads((RAIZ / "estaciones_sgc.json").read_text(encoding="utf-8"))["estaciones"]
    paq = lambda s: cal["latencia_paquete"].get(s, cal["latencia_paquete_cm"])
    est = []
    for s, v in sorted(inv.items()):
        est.append({"c": s, "lat": v["lat"], "lon": v["lon"], "sitio": simular._texto(v.get("sitio")),
                    "sis": bool(v.get("velocidad")), "acel": bool(v.get("aceleracion")),
                    "act": s in config.STATIONS, "tel": s in tele,
                    "lat_s": cal["latencia_s"].get(s, cal["latencia_cm_mediana_s"]), "paq": paq(s)})
    for s, v in config.STATIONS.items():  # estaciones de la red actual que no son del SGC
        if s not in inv:
            est.append({"c": s, "lat": v[3], "lon": v[4], "sitio": f"Red {v[0]}", "sis": True,
                        "acel": False, "act": True, "tel": False, "otra_red": v[0],
                        "lat_s": cal["latencia_s"].get(s, cal["latencia_cm_mediana_s"]), "paq": paq(s)})
    sismos = lista_sismos()
    medellin, sitios_int = intensidad_sitios()
    datos = {
        "estaciones": est, "sismos": sismos, "medellin": config.MEDELLIN,
        "local": config.LOCAL_STATION,
        "calibracion": {k: cal[k] for k in ("retardo_disparo_s", "sigma_disparo_s", "deteccion",
                                            "latencia_cm_mediana_s", "periodo_disparos")},
        "supuestos": {"latencia_directa_s": simular.LATENCIA_DIRECTA_S, "ventana_s": simular.VENTANA_S,
                      "proceso_s": simular.PROCESO_S, "mmi_acelerografo": simular.MMI_ACELEROGRAFO,
                      "sorteos": simular.SORTEOS, "sigma_mag": simular.SIGMA_MAG,
                      "clasificador_conserva": simular.CLASIFICADOR_CONSERVA},
        "sistema": {"ids": sorted(p.stem for p in (RAIZ / "static" / "sistema").glob("*.json")),
                    "coherencia": {"max_calladas": config.COHERENCIA_MAX_CALLADAS,
                                   "min_esperadas": config.COHERENCIA_MIN_ESPERADAS},
                    "prob_alerta": config.ALERTA_PROB_MAGNITUD,
                    "aww12_sigma": {k: intensidad.AWW12[k] for k in ("s1", "s2", "s3")}},
        "intensidad": {"medellin": medellin, "sitios": sitios_int,
                       "prof_intermedia_km": config.INTENSIDAD_PROF_INTERMEDIA_KM,
                       "umbral_mmi": config.ALERTA_MMI},
    }
    SALIDA.write_text("// Generado por modelo/exportar_web.py. No editar a mano.\nconst MODELO = "
                      + json.dumps(datos, ensure_ascii=False, separators=(",", ":")) + ";\n",
                      encoding="utf-8")
    print(f"{len(est)} estaciones, {len(sismos)} sismos -> {SALIDA} ({SALIDA.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    exportar()
