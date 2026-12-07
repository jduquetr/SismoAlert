"""¿Es sismo o ruido un disparo? Clasificador por estación (Meier et al., 2019).

Con unos segundos de señal tras el disparo (VENTANA_S, en las tres componentes), un bosque
aleatorio entrenado con los repasos (tools/clasificador_disparos.py) da la probabilidad de que
el disparo sea de un sismo. El detector la guarda en las amplitudes del disparo ("p_sismo");
con config.CLASIFICADOR_MODO = "filtro" el asociador no usa los disparos que ya se sabe que
son ruido (p_sismo < CLASIFICADOR_UMBRAL). Con "sombra" solo se registra.

Si falta el modelo (config.CLASIFICADOR_MODELO) o scikit-learn, queda apagado: probabilidad()
devuelve None y todo sigue como antes.
"""
import logging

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


def _cargar():
    if "m" not in _modelo:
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


def probabilidad(z, horizontales, onset, sens, acc, ratio):
    """Probabilidad de que el disparo sea de un sismo, o None (apagado o sin señal suficiente)."""
    m = _cargar()
    if m is None:
        return None
    try:
        v = medidas(z, horizontales, onset, sens, acc, ratio)
    except Exception as err:
        log.debug("clasificador: %s", err)
        return None
    if v is None:
        return None
    return round(float(m["modelo"].predict_proba(np.array([v]))[0, 1]), 3)


def es_ruido(pick):
    """¿El clasificador ya dijo que este disparo es ruido? (solo en modo "filtro")."""
    if config.CLASIFICADOR_MODO != "filtro":
        return False
    p = (pick.get("amps") or {}).get("p_sismo")
    return p is not None and p < config.CLASIFICADOR_UMBRAL
