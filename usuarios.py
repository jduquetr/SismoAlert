"""Decisión en sombra por usuario y por acción (aviso dirigido a sectores; ver USUARIOS.md).

SismoAlert no busca alertar al público: busca dar unos segundos a usuarios con protocolo
(una universidad, un hospital, un centro de control de transporte, una central) para que
activen acciones concretas. Cada usuario tiene un perfil (perfiles/*.json): el sitio y sus
acciones, cada una con su medida (MMI, PGA o PGV), su umbral, el tiempo que necesita, su nivel
y el cociente costo/pérdida que fija la probabilidad mínima para actuar (Murphy, 1977). Aquí
solo se calcula y se registra qué habría decidido el sistema: nada sale hacia el usuario.

Niveles de acción (dictamen del consejo, 9-dic-2026):
- "preparar": acciones baratas y reversibles; basta cualquier ruta, incluso una estación.
- "actuar": exige la puerta. Por la ruta de magnitud y ubicación: al menos PUERTA_MIN_ESTACIONES
  disparos fuertes de estaciones distintas de la local, incertidumbre de ubicación de a lo sumo
  PUERTA_INC_MAX_KM, el epicentro lejos del borde de la malla y ningún indicio de sismo lejano
  (lejanos.py). Por lo que ya miden las estaciones cercanas (PLUM, Pd): dos disparos fuertes.
  Sin la puerta, la acción baja a "preparar" y se anota el motivo.
- "doble_llave": la red solo arma; ejecuta un sensor en el sitio, que todavía no existe. El
  estado queda en "armada".

La previsión en el sitio es la de prevision.ciudades: la ecuación de intensidad con la
corrección calibrada de una estación (perfil "calibracion"; HEL para el Valle de Aburrá) más
el término de sitio declarado, y la intensidad que ya mide una estación a menos de
PLUM_RADIO_KM. El PLUM extendido (una estación lejana llevada al sitio suponiendo el sismo
somero) no se usa: con estaciones sobre la losa intermedia subestima la intensidad. Los umbrales
en PGA o PGV se pasan a MMI con Worden et al. (2012); es una aproximación hasta tener ecuaciones
de PGA y PGV por tipo de fuente.

El margen de cada acción es la llegada de la S al sitio menos la hora de la decisión, menos lo
que tarda la acción. La S es una aproximación del cruce del umbral: en los sismos intermedios
grandes la P ya se siente y los umbrales bajos se cruzan antes. La probabilidad no está
calibrada (B6 del dictamen): sirve para comparar, no como frecuencia.
"""
import json
import logging
import os
from pathlib import Path

import numpy as np

import config
import intensidad
import sacudida
import traveltime
from ubicador import _distance_km

log = logging.getLogger("usuarios")
HERE = Path(__file__).parent

NIVELES = ("preparar", "actuar", "doble_llave")
MEDIDAS = ("mmi", "pga", "pgv")
ORDEN_ESTADO = ("sin_accion", "preparar", "armada", "actuar")


def validar(perfil):
    """Lista de errores del perfil (vacía si está bien)."""
    err = []
    for k in ("id", "nombre", "sitio", "acciones"):
        if k not in perfil:
            err.append(f"falta {k}")
    if err:
        return err
    s = perfil["sitio"]
    if not (-90 <= s.get("lat", 999) <= 90 and -180 <= s.get("lon", 999) <= 180):
        err.append("sitio sin lat/lon válidos")
    ids = set()
    for a in perfil["acciones"]:
        nombre = f"acción {a.get('id')}"
        if a.get("id") in ids:
            err.append(f"{nombre} repetida")
        ids.add(a.get("id"))
        if a.get("medida") not in MEDIDAS:
            err.append(f"{nombre}: medida debe ser {', '.join(MEDIDAS)}")
        if a.get("nivel") not in NIVELES:
            err.append(f"{nombre}: nivel debe ser {', '.join(NIVELES)}")
        if not (isinstance(a.get("umbral"), (int, float)) and a["umbral"] > 0):
            err.append(f"{nombre}: umbral positivo")
        if not (isinstance(a.get("t_accion_s"), (int, float)) and a["t_accion_s"] >= 0):
            err.append(f"{nombre}: t_accion_s")
        if not (isinstance(a.get("c_l"), (int, float)) and 0 < a["c_l"] < 1):
            err.append(f"{nombre}: c_l entre 0 y 1")
    return err


def cargar(path=None):
    """Perfiles válidos del archivo (config.USUARIOS_PERFILES); los inválidos se anotan y se
    saltan. Cada acción lleva además su umbral en MMI ("umbral_mmi")."""
    path = Path(path or config.USUARIOS_PERFILES)
    if not path.exists():
        return []
    out = []
    for p in json.loads(path.read_text(encoding="utf-8"))["perfiles"]:
        err = validar(p)
        if err:
            log.warning("Perfil %s inválido: %s", p.get("id"), "; ".join(err))
            continue
        p = dict(p, cal=intensidad.cargar_sitio(p["sitio"].get("calibracion"))
                 if p["sitio"].get("calibracion") not in (None, config.LOCAL_STATION) else None)
        for a in p["acciones"]:
            a["umbral_mmi"] = (float(a["umbral"]) if a["medida"] == "mmi"
                               else round(float(intensidad.mmi_de_movimiento(a["umbral"], a["medida"])), 2))
        out.append(p)
    return out


PERFILES = cargar() if config.USUARIOS_SOMBRA else []


def _escenarios():
    path = HERE / "escenarios_fuente.json"
    return json.loads(path.read_text(encoding="utf-8"))["escenarios"] if path.exists() else []


ESCENARIOS = _escenarios()


# ------------------------------------------------------------------ previsión en el sitio
def _mmi_magnitud(perfil, mag, r, depth, unc):
    s = perfil["sitio"]
    if s.get("calibracion") == config.LOCAL_STATION:
        mmi, sigma = intensidad.mmi_sitio(config.LOCAL_STATION, mag, r, depth, unc)
    else:
        mmi, sigma = intensidad.mmi_ciudad(perfil["cal"], mag, r, depth, unc)
    return mmi + float(s.get("termino_sitio") or 0), sigma


def candidatos(perfil, picks, loc, mag):
    """[(ruta, mmi, sigma)] en el sitio del usuario."""
    s = perfil["sitio"]
    ts = float(s.get("termino_sitio") or 0)
    out = []
    if mag and loc is not None:
        r = max(1.0, float(np.hypot(float(_distance_km(loc.lat, loc.lon, s["lat"], s["lon"])), loc.depth)))
        mmi, sigma = _mmi_magnitud(perfil, mag["valor"], r, loc.depth, mag.get("incertidumbre") or 0)
        out.append(("magnitud", mmi, sigma))
    for sta, p in picks.items():
        a = p.get("amps") or {}
        if sta not in config.STATIONS:
            continue
        if float(_distance_km(*config.STATIONS[sta][3:5], s["lat"], s["lon"])) > config.PLUM_RADIO_KM:
            continue  # sin PLUM extendido (ver el docstring)
        if a.get("mmi"):
            out.append((f"plum-{sta}", a["mmi"] + ts, config.PLUM_SIGMA))
        pd = a.get("pd") or {}
        if pd.get("pd_cm", 0) > 0 and (pd.get("snr") or 0) >= config.PD_SNR_MIN:
            out.append((f"pd-{sta}", float(sacudida.mmi(sacudida.pgv_de_pd(pd["pd_cm"]))) + ts,
                        config.PD_SIGMA))
    return out


# ------------------------------------------------------------------------------ puerta
def _en_borde(loc):
    m = getattr(loc, "malla", None)
    if m is None:
        return False
    b = config.PUERTA_BORDE_GRADOS
    return (loc.lat <= float(np.min(m.lat)) + b or loc.lat >= float(np.max(m.lat)) - b
            or loc.lon <= float(np.min(m.lon)) + b or loc.lon >= float(np.max(m.lon)) - b)


def puerta(det, loc):
    """{"ok", "motivos", "fuertes", "independientes"}: si la ruta de magnitud puede ACTUAR."""
    fuertes = [s for s, v in (det.get("stations") or {}).items()
               if v.get("ratio", 0) >= config.MIN_RATIO and s in config.STATIONS]
    indep = [s for s in fuertes if s != config.LOCAL_STATION]
    motivos = []
    if len(indep) < config.PUERTA_MIN_ESTACIONES:
        motivos.append(f"{len(indep)} estación(es) fuerte(s) además de {config.LOCAL_STATION}")
    inc = (det.get("ubicacion") or {}).get("incertidumbre_km")
    if inc is None or inc > config.PUERTA_INC_MAX_KM:
        motivos.append(f"incertidumbre de ubicación {inc} km")
    if loc is not None and _en_borde(loc):
        motivos.append("epicentro en el borde de la malla (puede ser un sismo de fuera)")
    if det.get("ubicacion_lejana"):
        motivos.append("las estaciones lejanas lo ubican lejos")
    if det.get("discarded"):
        motivos.append(f"descartada: {det['discarded']}")
    return {"ok": not motivos, "motivos": motivos, "fuertes": len(fuertes), "independientes": len(indep)}


def _puede_actuar(ruta, gate):
    if ruta == "magnitud":
        return gate["ok"]
    return gate["fuertes"] >= 2 and not any(m.startswith("descartada") for m in gate["motivos"])


# ---------------------------------------------------------------------------- decisión
def _llegada_s(perfil, loc, det):
    """(hora de llegada de la S al sitio, distancia), o (None, distancia) si la ubicación no está
    acotada: con más de USUARIOS_INC_MARGEN_KM la llegada no significa nada (en el repaso del
    Mw7,4 del 10-ago, con 716 km de incertidumbre daba +80 s de margen; el real era de ~+20 s)."""
    if loc is None:
        return None, None
    d = float(_distance_km(loc.lat, loc.lon, perfil["sitio"]["lat"], perfil["sitio"]["lon"]))
    inc = (det.get("ubicacion") or {}).get("incertidumbre_km")
    if inc is None or inc > config.USUARIOS_INC_MARGEN_KM:
        return None, d
    return loc.origin + traveltime.s_time(d, loc.depth), d


def _accion(a, cands, gate, llegada, now, antes):
    """Estado de una acción con las previsiones del sitio."""
    probs = [(intensidad.prob_excedencia(m, sg, a["umbral_mmi"]), ruta, m) for ruta, m, sg in cands]
    p, ruta, _ = max(probs, default=(0.0, None, None), key=lambda x: (x[0], x[2]))
    estado, motivo = "sin_accion", None
    if p >= a["c_l"]:
        if a["nivel"] == "preparar":
            estado = "preparar"
        elif a["nivel"] == "doble_llave":
            estado, motivo = "armada", "falta el sensor en el sitio, que es el que ejecuta"
        else:
            rutas = sorted(((q, r) for q, r, _ in probs if q >= a["c_l"] and _puede_actuar(r, gate)),
                           reverse=True)
            if rutas:
                estado, ruta = "actuar", rutas[0][1]
            else:
                estado, motivo = "preparar", "sin puerta para actuar: " + "; ".join(gate["motivos"] or
                                                                                 ["una sola estación fuerte"])
    margen = round(float(llegada - now), 1) if llegada is not None else None
    out = {"estado": estado, "prob": round(float(p), 2), "ruta": ruta, "motivo": motivo,
           "margen_s": margen,
           "margen_util_s": round(margen - a["t_accion_s"], 1) if margen is not None else None,
           "desde": dict((antes or {}).get("desde") or {}),
           "margen_desde": dict((antes or {}).get("margen_desde") or {})}
    out["tarde"] = estado != "sin_accion" and out["margen_util_s"] is not None and out["margen_util_s"] < 0
    if estado != "sin_accion" and estado not in out["desde"]:
        # Cuándo se llegó a cada estado y con qué margen útil: lo que cuenta para el usuario
        # (el margen de las actualizaciones posteriores solo baja con el reloj)
        out["desde"][estado] = str(now)
        out["margen_desde"][estado] = out["margen_util_s"]
    return out


def evaluar(picks, loc, mag, now, det, previo=None, perfiles=None):
    """det["usuarios"]: {perfil: {sitio, mmi, sigma, ruta, llegada_s, distancia_km, puerta,
    acciones: {acción: {estado, prob, ruta, motivo, margen_s, margen_util_s, tarde, desde,
    margen_desde}}}}. desde y margen_desde: cuándo se llegó a cada estado y con qué margen útil.

    Se guardan los perfiles con alguna acción con probabilidad de al menos
    USUARIOS_PROB_GUARDAR y los que ya estaban (para ver cómo cambió la decisión)."""
    perfiles = PERFILES if perfiles is None else perfiles
    previo = previo or {}
    if not perfiles:
        return dict(previo)
    gate = puerta(det, loc)
    out = {}
    for perf in perfiles:
        cands = candidatos(perf, picks, loc, mag)
        antes = previo.get(perf["id"]) or {}
        llegada, dist = _llegada_s(perf, loc, det)
        acciones = {a["id"]: _accion(a, cands, gate, llegada, now, (antes.get("acciones") or {}).get(a["id"]))
                    for a in perf["acciones"]}
        if not antes and max((x["prob"] for x in acciones.values()), default=0) < config.USUARIOS_PROB_GUARDAR:
            continue
        mejor = max(cands, default=None, key=lambda c: c[1])
        out[perf["id"]] = {
            "nombre": perf["nombre"], "sector": perf.get("sector"),
            "mmi": round(min(max(float(mejor[1]), 1.0), 10.0), 1) if mejor else None,
            "sigma": round(float(mejor[2]), 2) if mejor else None,
            "ruta": mejor[0] if mejor else None,
            "llegada_s": str(llegada) if llegada is not None else None,
            "distancia_km": round(dist) if dist is not None else None,
            "puerta": gate, "acciones": acciones}
    return out


def cancelar(det):
    """La detección se descartó: cada acción pasa a "cancelada" (el mensaje Cancel de un
    servicio real). Se conserva cuándo se había llegado a cada estado."""
    for u in (det.get("usuarios") or {}).values():
        for a in u["acciones"].values():
            if a["estado"] != "sin_accion":
                a["cancelada_desde_estado"] = a["estado"]
                a["estado"] = "cancelada"


def resumen(det):
    """[(perfil, acción, estado)] de las acciones que no están en "sin_accion"."""
    return [(pid, aid, a["estado"]) for pid, u in (det.get("usuarios") or {}).items()
            for aid, a in u["acciones"].items() if a["estado"] != "sin_accion"]


# --------------------------------------------------------- márgenes por sitio y fuente
def margenes(sitio, latencias=None, vivas=None, escenarios=None):
    """Segundos antes de la S en el sitio para cada escenario de fuente, por tres caminos:

    - "red_actual": con las estaciones locales que mandan datos (vivas) y el retraso medido de
      cada una (latencias {estación: s}; sin medida, LATENCIA_DEFECTO_S). "preparar" con la
      primera estación que recibe la P; "actuar" con la segunda distinta de la local (la puerta).
    - "sgc_5s": una estación del SGC sobre el epicentro con 5 s de retraso (cota optimista).
    - "en_sitio": un sensor del usuario: EN_SITIO_P_S de onda P más EN_SITIO_ACTUAR_S.

    En todos se suman MARGEN_PROCESO_S y MARGEN_DIFUSION_S (menos en sitio, que no difunde).
    Mismo método que la tabla de límites físicos del dictamen del consejo."""
    latencias = latencias or {}
    estaciones = [s for s in config.STATIONS if vivas is None or s in vivas]
    extra = config.MARGEN_PROCESO_S + config.MARGEN_DIFUSION_S
    out = []
    for e in (ESCENARIOS if escenarios is None else escenarios):
        d_sitio = float(_distance_km(e["lat"], e["lon"], sitio["lat"], sitio["lon"]))
        ts = traveltime.s_time(d_sitio, e["depth"])
        llegadas = sorted((traveltime.p_time(float(_distance_km(e["lat"], e["lon"], *config.STATIONS[s][3:5])),
                                             e["depth"]) + latencias.get(s, config.LATENCIA_DEFECTO_S), s)
                          for s in estaciones)
        indep = [x for x in llegadas if x[1] != config.LOCAL_STATION]
        prep = round(ts - (llegadas[0][0] + extra), 1) if llegadas else None
        act = round(ts - (indep[1][0] + extra), 1) if len(indep) >= 2 else None
        sgc = round(ts - (traveltime.p_time(0, e["depth"]) + 5 + extra), 1)
        tp_sitio = traveltime.p_time(d_sitio, e["depth"])
        out.append({"id": e["id"], "nombre": e["nombre"], "distancia_km": round(d_sitio),
                    "depth": e["depth"], "s_sitio_s": round(ts, 1),
                    "red_actual": {"preparar": prep, "actuar": act,
                                   "primera": llegadas[0][1] if llegadas else None,
                                   "segunda_independiente": indep[1][1] if len(indep) >= 2 else None},
                    "sgc_5s": sgc,
                    "en_sitio": round(ts - (tp_sitio + config.EN_SITIO_P_S + config.EN_SITIO_ACTUAR_S), 1)})
    return out


def salud(vivas, latencias, total):
    """Estado del servicio: "operativo", "degradado" o "ciego", con los motivos."""
    motivos = []
    if not vivas:
        return {"estado": "ciego", "motivos": ["ninguna estación manda datos"], "vivas": 0, "total": total}
    if config.LOCAL_STATION not in vivas:
        motivos.append(f"{config.LOCAL_STATION} sin datos")
    if len(vivas) < config.SALUD_MIN_ESTACIONES:
        motivos.append(f"solo {len(vivas)} estaciones con datos")
    lat = [latencias[s] for s in vivas if s in latencias]
    if lat and float(np.median(lat)) > config.SALUD_LATENCIA_MAX_S:
        motivos.append(f"retraso mediano {np.median(lat):.1f} s")
    return {"estado": "degradado" if motivos else "operativo", "motivos": motivos,
            "vivas": len(vivas), "total": total,
            "latencia_mediana_s": round(float(np.median(lat)), 1) if lat else None}


def publico(perfil):
    """El perfil sin los campos internos, para la página."""
    return {k: v for k, v in perfil.items() if k != "cal"}


if os.environ.get("SISMOALERT_PERFILES") and not PERFILES:
    log.warning("No se cargó ningún perfil de %s", config.USUARIOS_PERFILES)
