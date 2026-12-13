"""Intensidad prevista en Medellín y decisión de alertar, siempre del lado seguro.

Como la JMA (Kodera et al., 2021), se prevé la intensidad de varias maneras y se toma la
que más probabilidad da de superar config.ALERTA_MMI:

- "magnitud": la magnitud preliminar y la ubicación, con la ecuación de intensidad de Allen,
  Wald y Worden (2012) corregida para Medellín según la profundidad (intensidad.mmi_medellin).
  Mientras la estación más cercana no completa su ventana de 30 s se usa la magnitud más
  PREVISION_MARGEN_MAG (hoy 0). La incertidumbre de la magnitud entra en la sigma, y también
  la de la ubicación: con la nube de epicentros del ubicador y la magnitud recalculada en cada
  uno (magnitud.Magnitud.nodos), la previsión es la mezcla pesada de todos (PREVISION_NUBE,
  hoy apagada: en el lote dio más falsas y menos aviso).
- "plum-HEL": la intensidad que ya mide HEL, a 8 km, vale para Medellín (PLUM).
- "plum-EST": la que mide otra estación del sismo, llevada hasta Medellín suponiendo el sismo
  a PLUM_FUENTE_KM de ella (sin ubicarlo). Con la red tan rala, no hay otra estación a menos
  de 30 km de Medellín: es la versión extendida de PLUM.
- "pd-HEL": la PGV que prevé el Pd de los primeros 3 s de la P en HEL (alerta en el sitio).

Una alerta dada no se retira: "alerta" y "alerta_desde" quedan aunque la previsión baje.
"""
import json
from pathlib import Path

import numpy as np

import config
import intensidad
import sacudida
import traveltime
from ubicador import _distance_km


def _cargar_ciudades():
    path = Path(__file__).parent / "ciudades.json"
    if not path.exists():
        return []
    out = []
    for c in json.loads(path.read_text(encoding="utf-8"))["ciudades"]:
        if c["nombre"] == "Medellín":
            continue  # la de siempre: medellin()
        out.append(dict(c, cal=intensidad.cargar_sitio(c.get("intensidad"))))
    return out


# Las demás ciudades (ciudades.json), con la corrección de intensidad de su estación si la hay
CIUDADES = _cargar_ciudades()


def _km_a_medellin(lat, lon):
    return float(_distance_km(lat, lon, *config.MEDELLIN))


def _m_de_intensidad(mmi, r_km):
    """Magnitud que daría esa intensidad a esa distancia hipocentral (bisección)."""
    lo, hi = 0.0, 9.5
    for _ in range(40):
        m = (lo + hi) / 2
        if intensidad.mmi_prevista(m, r_km)[0] < mmi:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def _nube(loc, m_nodos, sesgo, sigma_mag):
    """(mmi, sigma) en Medellín mezclando los epicentros posibles con sus pesos: cada nodo con
    su magnitud (m_nodos, alineada con loc.idx). Media y varianza de la mezcla."""
    w = np.asarray(loc.w, dtype=float)
    orden = np.argsort(w)[::-1]
    n = int(np.searchsorted(np.cumsum(w[orden]), config.PREVISION_NUBE_PESO * w.sum())) + 1
    orden = orden[:min(n, config.PREVISION_NUBE_MAX)]
    nodos = np.asarray(loc.idx)[orden]
    z = loc.malla.depth[nodos]
    r = np.maximum(np.hypot(_distance_km(loc.malla.lat[nodos], loc.malla.lon[nodos],
                                         *config.MEDELLIN), z), 1.0)
    mu, s = np.array([intensidad.mmi_medellin(float(m) + sesgo, float(ri), float(zi), sigma_mag)
                      for m, ri, zi in zip(np.asarray(m_nodos)[orden], r, z)]).T
    w = w[orden] / w[orden].sum()
    media = float(np.sum(w * mu))
    return media, float(np.sqrt(np.sum(w * (s ** 2 + (mu - media) ** 2))))


def correccion_observada(picks, loc, mag, now):
    """Corrección de la previsión por magnitud con lo que ya midieron las estaciones (De Matteis
    y Convertito, 2015, simplificado a un término constante por sismo).

    En cada estación del sismo a la que ya le pasó la onda S (CORRECCION_TRAS_S después de su
    llegada teórica, para que la intensidad medida haya llegado a su máximo), el residuo es la
    MMI medida menos la prevista con la magnitud y la ubicación del sistema. Se descartan las
    que no dicen nada (medida y prevista ambas por debajo de CORRECCION_MMI_MIN: ruido contra
    nada) y las que se alejan más de 3σ de la mediana. Con al menos CORRECCION_MIN_ESTACIONES,
    la corrección es la media encogida hacia cero: media·n/(n + CORRECCION_ENCOGER), para que
    una o dos estaciones no la muevan de más. {"delta", "n", "estaciones"} o None.
    """
    if not mag or loc is None:
        return None
    unc = mag.get("incertidumbre") or 0
    res = {}
    for sta, p in picks.items():
        a = p.get("amps") or {}
        if sta not in config.STATIONS or a.get("mmi") is None:
            continue
        lat, lon = config.STATIONS[sta][3:5]
        d = float(_distance_km(loc.lat, loc.lon, lat, lon))
        if now - (loc.origin + traveltime.s_time(d, loc.depth)) < config.CORRECCION_TRAS_S:
            continue
        r = max(1.0, float(np.hypot(d, loc.depth)))
        prev, _ = intensidad.mmi_sitio(sta, mag["valor"], r, loc.depth, unc)
        if max(prev, a["mmi"]) < config.CORRECCION_MMI_MIN:
            continue
        res[sta] = float(a["mmi"]) - float(prev)
    if len(res) < config.CORRECCION_MIN_ESTACIONES:
        return None
    v = np.array(list(res.values()))
    med = float(np.median(v))
    sigma = 0.7  # dispersión típica de la ecuación de intensidad
    ok = {s: r for s, r in res.items() if abs(r - med) <= 3 * sigma}
    if len(ok) < config.CORRECCION_MIN_ESTACIONES:
        return None
    n = len(ok)
    delta = float(np.mean(list(ok.values()))) * n / (n + config.CORRECCION_ENCOGER)
    return {"delta": round(delta, 2), "n": n,
            "estaciones": {s: round(r, 2) for s, r in sorted(ok.items())}}


def _delta(corr):
    """Lo que se suma a la previsión por magnitud: la corrección si está activada."""
    return corr["delta"] if corr and config.PREVISION_CORRECCION else 0.0


def _sesgo(picks, mag, now):
    """Lo que se suma a la magnitud temprana mientras ninguna estación completa su ventana de
    30 s (arranca baja): config.PREVISION_MARGEN_MAG."""
    if not any(now - picks[s]["onset"] >= max(config.MAGNITUD_VENTANAS_S)
               for s in mag.get("estaciones", {}) if s in picks):
        return config.PREVISION_MARGEN_MAG
    return 0.0


def candidatos(picks, loc, mag, now, m_nodos=None, corr=None):
    """[(fuente, mmi, sigma)] para Medellín. picks: {estación: {"onset", "amps"}}.

    m_nodos: la magnitud en cada epicentro posible de loc (magnitud.Magnitud.nodos), para
    llevar la incertidumbre de la ubicación a la previsión por magnitud."""
    out = []
    if mag and loc is not None:
        r = float(max(1.0, (_km_a_medellin(loc.lat, loc.lon) ** 2 + loc.depth ** 2) ** 0.5))
        # La incertidumbre de la magnitud va solo en la sigma (antes también se sumaba a la
        # magnitud: contada dos veces, ALERTA_PROB dejaba de ser una probabilidad). Lo único
        # que se suma es el sesgo medido de la magnitud temprana, mientras ninguna estación
        # completa su ventana de 30 s (arranca baja)
        sesgo = _sesgo(picks, mag, now)
        unc = mag.get("incertidumbre") or 0
        if config.PREVISION_NUBE and m_nodos is not None and getattr(loc, "w", None) is not None:
            mmi, sigma = _nube(loc, m_nodos, sesgo, unc)
        else:
            mmi, sigma = intensidad.mmi_medellin(mag["valor"] + sesgo, r, loc.depth, unc)
        out.append(("magnitud", mmi + _delta(corr), sigma))
    for sta, p in picks.items():
        a = p.get("amps") or {}
        if sta not in config.STATIONS:
            continue
        d = _km_a_medellin(*config.STATIONS[sta][3:5])
        if a.get("mmi"):
            if d <= config.PLUM_RADIO_KM:
                out.append((f"plum-{sta}", a["mmi"], config.PLUM_SIGMA))
            else:
                m = _m_de_intensidad(a["mmi"], config.PLUM_FUENTE_KM)
                # El sismo se supone somero, a PLUM_FUENTE_KM de la estación
                mmi, sigma = intensidad.mmi_medellin(m, max(d, config.PLUM_FUENTE_KM), 0)
                out.append((f"plum-{sta}", mmi, sigma))
        pd = a.get("pd") or {}
        if (d <= config.PLUM_RADIO_KM and pd.get("pd_cm", 0) > 0
                and (pd.get("snr") or 0) >= config.PD_SNR_MIN):
            mmi = float(sacudida.mmi(sacudida.pgv_de_pd(pd["pd_cm"])))
            out.append((f"pd-{sta}", mmi, config.PD_SIGMA))
    return out


def prob_minima(fuente):
    """Probabilidad de superar ALERTA_MMI con que alerta cada fuente."""
    return config.ALERTA_PROB_MAGNITUD if fuente == "magnitud" else config.ALERTA_PROB


def medellin(picks, loc, mag, now, previo=None, m_nodos=None):
    """El campo det["medellin"]: la previsión de más probabilidad y si se alerta.

    previo: el valor anterior del mismo sismo (la alerta no se retira). m_nodos: ver
    candidatos.
    """
    previo = previo or {}
    umbral = config.ALERTA_MMI
    mejor = p_mag = None
    corr = correccion_observada(picks, loc, mag, now)
    cands = candidatos(picks, loc, mag, now, m_nodos, corr)
    for fuente, mmi, sigma in cands:
        p = intensidad.prob_excedencia(mmi, sigma, umbral)
        if fuente == "magnitud":
            p_mag = p
        if mejor is None or (p, mmi) > (mejor[0], mejor[2]):
            mejor = (p, fuente, mmi, sigma)
    out = {"umbral": umbral, "alerta": bool(previo.get("alerta")),
           "alerta_desde": previo.get("alerta_desde")}
    if mejor:
        p, fuente, mmi, sigma = mejor
        out.update(mmi=round(min(max(float(mmi), 1.0), 10.0), 1), sigma=round(float(sigma), 2),
                   prob=round(float(p), 2), fuente=fuente)
    if p_mag is not None:
        out["prob_magnitud"] = round(float(p_mag), 3)
    if corr:
        out["correccion"] = dict(corr, aplicada=bool(config.PREVISION_CORRECCION))  # para recalibrar el umbral de la magnitud
    if not out["alerta"]:
        # Cada fuente con su umbral: la de magnitud tiene el suyo, calibrado (ver config)
        for fuente, mmi, sigma in cands:
            p = intensidad.prob_excedencia(mmi, sigma, umbral)
            if p >= prob_minima(fuente):
                out.update(alerta=True, alerta_desde=str(now), alerta_fuente=fuente)
                break
    if previo.get("alerta_fuente"):
        out["alerta_fuente"] = previo["alerta_fuente"]
    local = picks.get(config.LOCAL_STATION)
    a = (local or {}).get("amps") or {}
    if a.get("mmi") is not None:
        out["observada"] = {"mmi": a["mmi"], "cruces": dict(a.get("cruces", {}))}
    pd = a.get("pd") or {}
    if pd.get("tauc_s"):
        out["pd"] = {"pd_cm": float(f"{pd['pd_cm']:.3g}"), "tauc_s": pd["tauc_s"],
                     "m_tauc": round(sacudida.m_de_tauc(pd["tauc_s"]), 1), "snr": pd.get("snr")}
    return out


def ciudades(picks, loc, mag, now, previo=None):
    """{ciudad: previsión} para las demás ciudades de ciudades.json, en modo sombra: se guarda
    y se muestra, pero no avisa (la alerta sigue siendo la de Medellín).

    Por ciudad, como medellin(): la previsión por magnitud y ubicación (con la corrección de
    intensidad de su estación, si la hay) y PLUM con las estaciones activas (la intensidad
    medida tal cual si están a menos de PLUM_RADIO_KM; si no, extendido); se queda la de más probabilidad de superar ALERTA_MMI, y la
    alerta, una vez dada, no se retira. "llegada_s": cuándo debe llegarle la onda S (desde la
    ubicación y hora de origen de la red). Solo se guardan las ciudades con alguna posibilidad
    de sentirlo (probabilidad ≥ CIUDADES_PROB_GUARDAR) y las que ya estaban.
    """
    previo = previo or {}
    if not CIUDADES:
        return dict(previo)
    umbral = config.ALERTA_MMI
    sesgo = _sesgo(picks, mag, now) if mag else 0.0
    unc = (mag or {}).get("incertidumbre") or 0
    delta = _delta(correccion_observada(picks, loc, mag, now))
    out = {}
    for c in CIUDADES:
        cands = []
        dist = r = None
        if loc is not None:
            dist = float(_distance_km(loc.lat, loc.lon, c["lat"], c["lon"]))
            r = max(1.0, float(np.hypot(dist, loc.depth)))
        if mag and loc is not None:
            mmi, sigma = intensidad.mmi_ciudad(c["cal"], mag["valor"] + sesgo, r, loc.depth, unc)
            cands.append(("magnitud", mmi + delta, sigma))
        for sta, p in picks.items():
            a = p.get("amps") or {}
            if sta not in config.STATIONS or not a.get("mmi"):
                continue
            d = float(_distance_km(*config.STATIONS[sta][3:5], c["lat"], c["lon"]))
            if d <= config.PLUM_RADIO_KM:
                cands.append((f"plum-{sta}", a["mmi"], config.PLUM_SIGMA))
            else:  # PLUM extendido, como en candidatos(): el sismo a PLUM_FUENTE_KM de la estación
                m = _m_de_intensidad(a["mmi"], config.PLUM_FUENTE_KM)
                mmi, sigma = intensidad.mmi_ciudad(c["cal"], m, max(d, config.PLUM_FUENTE_KM), 0)
                cands.append((f"plum-{sta}", mmi, sigma))
        antes = previo.get(c["nombre"]) or {}
        mejor = max(((intensidad.prob_excedencia(m, sg, umbral), f, m, sg) for f, m, sg in cands),
                    default=None, key=lambda x: (x[0], x[2]))
        if mejor is None or (mejor[0] < config.CIUDADES_PROB_GUARDAR and not antes):
            continue
        p, fuente, mmi, sigma = mejor
        prev = {"mmi": round(min(max(float(mmi), 1.0), 10.0), 1), "sigma": round(float(sigma), 2),
                "prob": round(float(p), 2), "fuente": fuente,
                "calibrada": c.get("intensidad") if c["cal"] else None,
                "distancia_km": round(dist) if dist is not None else None,
                "llegada_s": (str(loc.origin + traveltime.s_time(dist, loc.depth))
                              if dist is not None else None),
                "alerta": bool(antes.get("alerta")), "alerta_desde": antes.get("alerta_desde")}
        if not prev["alerta"]:
            for f, m, sg in cands:
                if intensidad.prob_excedencia(m, sg, umbral) >= prob_minima(f):
                    prev.update(alerta=True, alerta_desde=str(now), alerta_fuente=f)
                    break
        elif antes.get("alerta_fuente"):
            prev["alerta_fuente"] = antes["alerta_fuente"]
        out[c["nombre"]] = prev
    return out


def alertas_nuevas(a, b):
    """Ciudades que pasaron a alerta entre dos previsiones de ciudades()."""
    return sorted(n for n, v in (b or {}).items()
                  if v.get("alerta") and not ((a or {}).get(n) or {}).get("alerta"))


def cambio(a, b):
    """¿Cambió la previsión lo bastante para avisar (y anotarlo en el registro)?"""
    a, b = a or {}, b or {}
    if a.get("alerta") != b.get("alerta") or a.get("fuente") != b.get("fuente"):
        return True
    if abs((a.get("mmi") or 0) - (b.get("mmi") or 0)) >= 0.5:
        return True
    ca = (a.get("observada") or {}).get("cruces", {})
    cb = (b.get("observada") or {}).get("cruces", {})
    return set(ca) != set(cb)


def texto(prev):
    if not prev or prev.get("mmi") is None:
        return ""
    f = prev["fuente"]
    fuente = ("por magnitud y ubicación" if f == "magnitud"
              else f"por los primeros segundos en {f[3:]}" if f.startswith("pd-")
              else f"por lo que ya mide {f[5:]}")
    if prev.get("alerta"):
        return f"ALERTA PARA MEDELLÍN: intensidad prevista {prev['mmi']:.1f} ({fuente})"
    if prev["mmi"] < config.ALERTA_MMI:
        return (f"No se espera que se sienta en Medellín (intensidad prevista {prev['mmi']:.1f}, "
                f"{fuente})")
    return f"Medellín: intensidad prevista {prev['mmi']:.1f} ({fuente})"
