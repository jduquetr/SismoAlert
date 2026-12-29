"""Inventario de la red: qué estaciones se escuchan, de dónde llegan y cómo se usan.

Hasta diciembre de 2026 las estaciones estaban escritas a mano en config.py. Ahora salen de
red.json, que mantiene tools/inventario_red.py con el servicio de estaciones del SGC y con lo
que transmite cada servidor SeedLink. Así, pasar de las estaciones que llegan por EarthScope a
las ~180 de la red del SGC es cuestión de configuración y no de código.

Cada estación de red.json tiene:
  grupo    "local" (asociador, ubicador, magnitud y sacudida) o "lejana" (lejanos.py)
  estado   "activa": se usa para detectar y alertar
           "prueba": se escucha y se registran sus disparos y su retraso (disparos-prueba.jsonl,
                     latencia.jsonl), pero no entra al asociador: así se mide cómo se porta
                     antes de activarla
           "excluida": no se escucha (motivo dice por qué)
  fuentes  servidores que se espera que la transmitan ("earthscope", "sgc")

SISMOALERT_FUENTES (por defecto "earthscope") dice a qué servidores se conecta el sistema y en
qué orden de preferencia: una estación que llega por dos de ellos se toma solo del primero.
Las direcciones de los servidores están en red.json ("servidores"); la del SGC queda vacía
hasta que haya acceso.

Los parámetros que dependen del comportamiento de cada estación (disponibilidad, retraso,
disparos de ruido, cuántas veces se queda callada) los mide tools/parametros_estaciones.py con
el registro y los deja en datos/parametros_estaciones.json; si no existe se usa la copia del
repositorio (parametros_estaciones.json).
"""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).parent
ARCHIVO = Path(os.environ.get("SISMOALERT_RED", RAIZ / "red.json"))
PARAMETROS = [Path(os.environ.get("SISMOALERT_DATOS", RAIZ / "datos")) / "parametros_estaciones.json",
              RAIZ / "parametros_estaciones.json"]
# Casos mínimos para usar el piso de "callada" medido de una estación en lugar del del
# repositorio. Alto a propósito: los del repositorio salieron de 764 casos con el catálogo
# completo del SGC, que ahora bloquea las IP del sistema
MIN_CASOS_CALLADA = 50

_cache = {}


def fuentes_activas():
    """Servidores a los que se conecta el sistema, en orden de preferencia."""
    return [f.strip() for f in os.environ.get("SISMOALERT_FUENTES", "earthscope").split(",")
            if f.strip()]


def cargar():
    if "red" not in _cache:
        with open(ARCHIVO, encoding="utf-8") as f:
            _cache["red"] = json.load(f)
    return _cache["red"]


def servidores():
    """{fuente: "host:puerto"} de las fuentes activas que tienen dirección."""
    srv = cargar().get("servidores", {})
    return {f: srv[f] for f in fuentes_activas() if srv.get(f)}


def fuente_de(e):
    """La primera fuente activa (y con servidor) que transmite la estación, o None."""
    srv = servidores()
    return next((f for f in fuentes_activas() if f in e.get("fuentes", []) and f in srv), None)


def _filtrar(grupo, estados):
    return {s: e for s, e in cargar()["estaciones"].items()
            if e["grupo"] == grupo and e["estado"] in estados and fuente_de(e)}


def estaciones(grupo="local", estados=("activa",)):
    """{estación: (red, ubicación, canal, lat, lon)}, como el antiguo config.STATIONS."""
    return {s: (e["red"], e["ubicacion"], e["canal"], e["lat"], e["lon"])
            for s, e in _filtrar(grupo, estados).items()}


def por_fuente(grupo="local", estados=("activa",)):
    """{fuente: [estación, ...]}: de qué servidor se toma cada estación."""
    out = {}
    for s, e in _filtrar(grupo, estados).items():
        out.setdefault(fuente_de(e), []).append(s)
    return out


def fuente_por_estacion():
    """{estación: fuente} de todas las estaciones que se escuchan (activas y en prueba)."""
    return {s: fuente_de(e) for s, e in cargar()["estaciones"].items()
            if e["estado"] in ("activa", "prueba") and fuente_de(e)}


def grupos():
    """{estación: grupo geográfico} para la lista de la página (p. ej. "ecuador")."""
    return {s: e["zona"] for s, e in cargar()["estaciones"].items()
            if e.get("zona") and e["estado"] != "excluida"}


def sensibilidades():
    """{estación: sensibilidad} del inventario, para las que no tienen calibración propia:
    cuentas por m/s en los sismómetros y cuentas por m/s² en los acelerógrafos
    (ver acelerografos())."""
    return {s: e["sensibilidad"] for s, e in cargar()["estaciones"].items()
            if e.get("sensibilidad")}


def acelerografos():
    """Estaciones cuyo canal es de aceleración (unidades M/S**2, canales HN): sus medidas de
    velocidad y desplazamiento se obtienen integrando una vez más (sacudida.py, magnitud.py)."""
    return {s for s, e in cargar()["estaciones"].items() if e.get("unidades") == "M/S**2"}


def _leer(p):
    if p.exists():
        with open(p, encoding="utf-8") as f:
            return json.load(f).get("estaciones", {})
    return {}


def parametros():
    """{estación: parámetros}: los medidos (datos/) sobre los del repositorio."""
    if "par" not in _cache:
        medidos, repo = _leer(PARAMETROS[0]), _leer(PARAMETROS[1])
        _cache["par"] = {"medidos": medidos, "repo": repo}
    return _cache["par"]


def piso_callada():
    """{estación: fracción de veces que se quedó callada estando más cerca del sismo que la
    segunda estación que disparó fuerte}. Vale la medición de tools/parametros_estaciones.py
    si tiene al menos MIN_CASOS_CALLADA casos; si no, la del repositorio (las medidas a mano en
    octubre con el catálogo completo del SGC); las demás estaciones usan
    config.UBICADOR_PISO_CALLADA_OTRA."""
    par = parametros()
    out = {s: p["piso_callada"] for s, p in par["repo"].items() if p.get("piso_callada") is not None}
    for s, p in par["medidos"].items():
        if p.get("piso_callada") is not None and (p.get("casos_callada") or 0) >= MIN_CASOS_CALLADA:
            out[s] = p["piso_callada"]
    return out
