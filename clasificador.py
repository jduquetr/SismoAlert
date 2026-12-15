"""¿Es sismo o ruido un disparo? Clasificador por estación (Meier et al., 2019).

Con unos segundos de señal tras el disparo (VENTANA_S, en las tres componentes), un bosque
aleatorio entrenado con los repasos (tools/clasificador_disparos.py) da la probabilidad de que
el disparo sea de un sismo. El detector la guarda en las amplitudes del disparo ("p_sismo");
con config.CLASIFICADOR_MODO = "filtro" el asociador no usa los disparos que ya se sabe que
son ruido (p_sismo < umbral del modelo). Con "sombra" solo se registra.

Si falta el modelo (config.CLASIFICADOR_MODELO) o scikit-learn, queda apagado: probabilidad()
devuelve None y todo sigue como antes.

Registro para aprender (tools/aprendizaje.py): si REGISTRO apunta a un archivo (el servidor lo
pone en datos/medidas-disparos.jsonl al arrancar), cada disparo deja ahí su vector de medidas,
aunque no haya modelo ni scikit-learn. Los repasos y las pruebas no lo activan.
"""
import json
import logging
import os
import time
import threading

import numpy as np

import config
import sacudida

log = logging.getLogger(__name__)

VENTANA_S = 3.0
RUIDO_S = (-12.0, -1.0)
BANDAS = [(0.25, 0.5), (0.5, 1), (1, 2), (2, 4), (4, 8), (8, 16), (16, 32)]
BANDAS_HV = [(0.5, 2), (2, 8), (8, 20)]
NOMBRES = ([f"log_amp_{a}-{b}Hz" for a, b in BANDAS] + [f"log_snr_{a}-{b}Hz" for a, b in BANDAS]
           + [f"log_hv_{a}-{b}Hz" for a, b in BANDAS_HV]
           + ["log_impulsivo", "acelerografo", "log_stalta"])


def _vel(tr, sens, acc):
    v = tr.copy()
    v.data = v.data.astype(float)
    v.detrend("demean")
    v.taper(0.02)
    if acc:
        v.filter("highpass", freq=0.1, corners=2, zerophase=False)
        sacudida.integrar(v, 0.1)
    v.data /= sens
    return v


def _max(tr, t0, t1, banda=None):
    x = tr.copy()
    if banda:
        nyq = 0.45 * x.stats.sampling_rate
        if banda[0] >= nyq:
            return np.nan
        x.filter("bandpass", freqmin=banda[0], freqmax=min(banda[1], nyq), corners=4, zerophase=False)
    x = x.slice(t0, t1)
    return float(np.abs(x.data).max()) if x.stats.npts else np.nan


def _log_razon(a, b):
    return np.log10(max(a, 1e-12) / max(b, 1e-12)) if a == a and b == b else np.nan


def medidas(z, horizontales, onset, sens, acc, ratio):
    """Vector de medidas (NOMBRES) de un disparo. z: traza vertical cruda; horizontales: 0 a 2
    trazas crudas. None si la señal no cubre desde antes del ruido hasta onset + VENTANA_S."""
    fin = onset + VENTANA_S
    if z.stats.endtime < fin or z.stats.starttime > onset + RUIDO_S[0] - 20:
        return None
    z = _vel(z, sens, acc)
    hs = [_vel(t, sens, acc) for t in horizontales[:2]
          if t.stats.endtime >= fin and t.stats.starttime <= onset + RUIDO_S[0] - 20]
    amp, snr = [], []
    for b in BANDAS:
        s = _max(z, onset, fin, b)
        n = _max(z, onset + RUIDO_S[0], onset + RUIDO_S[1], b)
        amp.append(np.log10(max(s, 1e-12)) if s == s else np.nan)
        snr.append(_log_razon(s, n))
    hv = []
    for b in BANDAS_HV:
        if len(hs) == 2:
            hv.append(_log_razon(max(_max(hs[0], onset, fin, b), _max(hs[1], onset, fin, b)),
                                 _max(z, onset, fin, b)))
        else:
            hv.append(np.nan)
    imp = _log_razon(_max(z, onset, onset + 1, (1, 16)), _max(z, onset + 1, fin, (1, 16)))
    return amp + snr + hv + [imp, float(acc), np.log10(max(ratio, 1e-3))]


_modelo = {}
REGISTRO = None  # Path del registro de medidas (lo activa server.main)
_lock_registro = threading.Lock()
VERSION_INICIAL = "clf-20261207"  # el primer modelo no trae su ficha


def _cargar():
    # Si el archivo del modelo cambió (tools/aprendizaje.py ciclo lo reemplaza), se vuelve a leer
    # (se mira como mucho una vez por minuto)
    ahora = time.time()
    if "m" in _modelo and ahora - _modelo.get("visto", 0) > 60:
        _modelo["visto"] = ahora
        try:
            mt = os.path.getmtime(config.CLASIFICADOR_MODELO)
        except OSError:
            mt = None
        if mt is not None and mt != _modelo.get("mtime"):
            _modelo.pop("m", None)
    if "m" not in _modelo:
        _modelo["visto"] = ahora
        try:
            _modelo["mtime"] = os.path.getmtime(config.CLASIFICADOR_MODELO)
        except OSError:
            _modelo["mtime"] = None
        _modelo["m"] = None
        if config.CLASIFICADOR_MODO in ("sombra", "filtro"):
            try:
                import joblib
                _modelo["m"] = joblib.load(config.CLASIFICADOR_MODELO)
                _modelo["m"]["modelo"][-1].n_jobs = 1  # un disparo a la vez: sin hilos
                log.info("Clasificador de disparos (%s): %s", config.CLASIFICADOR_MODO,
                         config.CLASIFICADOR_MODELO)
            except Exception as err:  # sin modelo o sin scikit-learn: apagado
                log.warning("Clasificador de disparos apagado: %s", err)
    return _modelo["m"]


def version_modelo():
    """Versión del modelo cargado (de su ficha), o None si el clasificador está apagado."""
    m = _cargar()
    if m is None:
        return None
    return (m.get("ficha") or {}).get("version", VERSION_INICIAL)


def _registrar(station, onset, ratio, acc, v, p):
    if REGISTRO is None or station is None:
        return
    linea = {"station": station, "onset": str(onset), "ratio": round(float(ratio), 2),
             "acelerografo": bool(acc),
             "medidas": [None if x != x else round(float(x), 4) for x in v],
             "p_sismo": p, "modelo": version_modelo() if p is not None else None}
    try:
        with _lock_registro, open(REGISTRO, "a", encoding="utf-8") as f:
            f.write(json.dumps(linea) + "\n")
    except OSError as err:
        log.warning("No se pudo guardar las medidas de %s: %s", station, err)


def evaluar(z, horizontales, onset, sens, acc, ratio, station=None):
    """Probabilidad de que el disparo sea de un sismo (None si está apagado o no hay señal
    suficiente). Con REGISTRO, además guarda las medidas del disparo."""
    m = _cargar()
    if m is None and REGISTRO is None:
        return None
    try:
        v = medidas(z, horizontales, onset, sens, acc, ratio)
    except Exception as err:
        log.debug("clasificador: %s", err)
        return None
    if v is None:
        return None
    p = None
    if m is not None:
        p = round(float(m["modelo"].predict_proba(np.array([v]))[0, 1]), 3)
    _registrar(station, onset, ratio, acc, v, p)
    return p


def probabilidad(z, horizontales, onset, sens, acc, ratio):
    """Probabilidad de que el disparo sea de un sismo, o None (apagado o sin señal suficiente)."""
    return evaluar(z, horizontales, onset, sens, acc, ratio)


def umbral():
    """Umbral del modelo cargado: el de su ficha (cada modelo se compara y se promueve con
    el suyo) o, si no trae, config.CLASIFICADOR_UMBRAL."""
    m = _cargar()
    u = ((m or {}).get("ficha") or {}).get("umbral")
    return float(u) if u is not None else config.CLASIFICADOR_UMBRAL


def es_ruido(pick):
    """¿El clasificador ya dijo que este disparo es ruido? (solo en modo "filtro")."""
    if config.CLASIFICADOR_MODO != "filtro":
        return False
    p = (pick.get("amps") or {}).get("p_sismo")
    return p is not None and p < umbral()


def juicio_deteccion(picks):
    """Juicio de una detección completa con las p_sismo de sus disparos.

    Suma las evidencias de cada disparo, log(p / (1 - p)), recortando p a [0,01; 0,99] para que
    un solo disparo no decida todo. Devuelve {"suma", "con_p", "disparos", "pasa"}; "pasa" es
    None si menos de 2 disparos tienen ya su p_sismo (se calcula VENTANA_S después del disparo).
    """
    ps = [p["amps"]["p_sismo"] for p in picks.values() if (p.get("amps") or {}).get("p_sismo") is not None]
    if len(ps) < 2:
        return {"suma": None, "con_p": len(ps), "disparos": len(picks), "pasa": None}
    q = np.clip(np.array(ps, float), 0.01, 0.99)
    suma = float(np.sum(np.log(q / (1 - q))))
    return {"suma": round(suma, 2), "con_p": len(ps), "disparos": len(picks),
            "pasa": suma >= config.CLASIFICADOR_DETECCION_SUMA}
