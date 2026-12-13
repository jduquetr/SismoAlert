"""Ubicación y magnitud como las vería SismoAlert, para la página de simulación.

simular.py y la página usan el epicentro y la magnitud revisados del catálogo: el sistema
"sabe" desde el primer instante dónde fue y de qué tamaño. En vivo no es así: ubica con las
primeras estaciones que le llegan (y se equivoca, más con pocas) y la magnitud de los primeros
segundos sale baja, sobre todo en los sismos grandes. Aquí se repite eso para cada sismo M>=4,
red y retraso, SORTEOS veces:

1. Las estaciones disparan como en simular.py (probabilidad, retardo y retraso de los datos),
   con las ondas del modelo regional (modelo/ondas.py). El ubicador, como en vivo, usa IASP91.
2. Con cada estación nueva que llega, hasta MAX_ESTACIONES, se ubica el sismo con el ubicador
   real de SismoAlert (ubicador.py: bayesiano, con sismicidad previa, estaciones calladas y
   zona de Voronoi), con los mismos parámetros de config. Para que quepa en minutos, la malla
   se recorta a CAJA_GRADOS alrededor de la primera estación y el orden de las estaciones en
   cada nodo se calcula una vez (UbicadorCaja; probar_ubicador() compara con el original).
3. La magnitud se estima como magnitud.py: mediana de las 5 estaciones más cercanas al
   epicentro del sistema, ventana de 5 s hasta que hay 30 s de señal. Cada estación da
       min(M, M_sat(ventana)) + sesgo medido + error de la estación + b·log10(R_sistema/R_real)
   - sesgo y error: los medidos en magnitud.json (validación por rango de magnitud y sigma
     de una estación);
   - el último término: la amplitud es la real, pero la distancia es la del epicentro del
     sistema (un epicentro errado también yerra la magnitud);
   - M_sat: en w segundos solo se ve la parte de la ruptura que ya ocurrió. Con la escala usual
     de la duración de la ruptura, log10 T = 0,5·M − 2,3 (unos 5 s para M6, 16 s para M7 y
     50 s para M8; supuesto), la amplitud deja de crecer cuando la ventana es más corta que
     media ruptura: lo visible en w s es 2·(log10 w + 2,6), 6,2 con 3 s, 6,6 con 5 s y 8,2
     con 30 s (los métodos de amplitud de los primeros 3-4 s se saturan hacia M6,5). En
     magnitud.json los 4 sismos M6+ salen 0,67 por debajo con 5 s.
4. Filtros de red-escalable (con --sin-filtros se omiten, como antes de diciembre de 2026):
   - clasificador sismo/ruido (clasificador.py, modo "filtro"): cada disparo de sismo pasa con
     probabilidad CLASIFICADOR_CONSERVA, la que midió la validación cruzada agrupada por sismo
     del modelo (93 % de 4.321 disparos de sismo con umbral 0,5). En los M 3,5-4,5 de EMSC del
     último año pasó el 98 % (tools/aprendizaje.py pequenos): 0,93 es el caso prudente.
   - coherencia (asociador.coherente con ubicador._coherencia): no se declara el sismo mientras,
     en el epicentro que estima el sistema, se haya quedado callada más de la mitad de las
     estaciones que debieron registrarlo (pesadas por 1 − su piso de "callada"); una estación
     cuenta como callada solo si sus datos ya llegaron hasta su P + UBICADOR_NYAD_MARGEN_S.
     Una vez declarado no se vuelve a juzgar, como en vivo.
5. Cada actualización queda como (hora, lat, lon, prof, M, incertidumbre, n.º de estaciones).
   La página decide con eso, en cada sitio, si alerta (la regla de prevision.py: probabilidad
   de MMI >= ALERTA_MMI de al menos ALERTA_PROB_MAGNITUD) y cuándo.

Escribe static/sistema/<id>.json (uno por sismo) y modelo/resultados/sistema.json (resumen para
Medellín: catálogo frente a sistema).

Uso: python -m modelo.sistema [--procesos 5] [--solo ID] [--probar]
"""
import argparse
import copy
import json
import math
import multiprocessing
import time
from pathlib import Path

import numpy as np

import config
import intensidad
import ubicador
from modelo import exportar_web, ondas, simular

RAIZ = Path(__file__).parent.parent
SALIDA = RAIZ / "static" / "sistema"
RESUMEN = Path(__file__).parent / "resultados" / "sistema.json"
SORTEOS = 30
MAG_MIN = 4.0
CAJA_GRADOS = 6.0          # malla del ubicador recortada alrededor de la primera estación
CAJA_REUSO_GRADOS = 2.0    # otra primera estación a menos de esto usa la misma malla
MAX_ESTACIONES = 10        # se reubica con cada estación nueva hasta esta
PASO_S = 5.0               # actualización de la magnitud (y de la previsión) cada tantos s
HORIZONTE_S = 40.0         # ... hasta tantos s después de la primera
VENTANAS = (5, 30)         # config.MAGNITUD_VENTANAS_S
FILTROS = True             # coherencia y clasificador; --sin-filtros los quita


def m_saturacion(w):
    """Magnitud que se alcanza a ver con w s de señal (duración de la ruptura, supuesto)."""
    return 2 * (math.log10(max(w, 0.5)) + 2.6)


class Magnitudes:
    """Sesgo y error de la magnitud de SismoAlert, de magnitud.json."""

    def __init__(self):
        t = json.loads((RAIZ / "magnitud.json").read_text(encoding="utf-8"))
        self.coef = {w: t["tipos"]["desp"][str(w)] for w in VENTANAS}
        self.sesgos = {w: {k: v["sesgo"] for k, v in t["validacion"][str(w)]["por_magnitud"].items()}
                       for w in VENTANAS}

    def sesgo(self, w, m):
        # De M6 en adelante, el de M5-6: lo que falta lo pone la saturación
        rango = "M3-4" if m < 4 else "M4-5" if m < 5 else "M5-6"
        return self.sesgos[w][rango]


class UbicadorCaja:
    """ubicador.ubicar en una malla recortada, con las distancias y el orden de las estaciones
    en cada nodo calculados una vez. Mismas fórmulas y parámetros; sin disparos débiles ni
    amplitudes (config.UBICADOR_AMPLITUD está apagado)."""

    def __init__(self, completa, estaciones, lat0, lon0):
        m = copy.copy(completa)
        k = (np.abs(completa.lat - lat0) <= CAJA_GRADOS) & (np.abs(completa.lon - lon0) <= CAJA_GRADOS)
        m.lat, m.lon, m.depth = completa.lat[k], completa.lon[k], completa.depth[k]
        m.log_prior = completa.log_prior[k]
        m.stations, m._dist, m._tt = estaciones, {}, {}
        self.malla = m
        self.centro = (lat0, lon0)
        self.vivas = sorted(estaciones)
        self.row = {s: i for i, s in enumerate(self.vivas)}
        self.D = np.stack([m.dist(s) for s in self.vivas])
        self.rank = np.empty_like(self.D, dtype=np.int16)
        self.rank[np.argsort(self.D, axis=0), np.arange(self.D.shape[1])] = \
            np.arange(1, len(self.vivas) + 1)[:, None]
        self.dmin = self.D.min(axis=0)
        self.g0 = {}

    def _g0(self, s):
        if s not in self.g0:
            self.g0[s] = ubicador._g0(self.rank[self.row[s]])
        return self.g0[s]

    def ubicar(self, picks, now):
        """picks: {estación: s desde el origen}; now: s desde el origen. -> nodo más probable."""
        m, sigma = self.malla, config.UBICADOR_SIGMA_S
        nombres = list(picks)
        primera = min(picks, key=picks.get)
        ref = picks[primera]
        obs = np.array([picks[s] - ref for s in nombres])[:, None]
        tt = np.stack([m.tt(s) for s in nombres])
        t0 = np.median(obs - tt, axis=0)
        lp = m.log_prior.copy()
        for k, s in enumerate(nombres):
            lp += ubicador._robust_log(obs[k] - t0 - tt[k], sigma, self._g0(s))
        tnow = now - ref
        ds = np.sort(self.D[[self.row[s] for s in nombres]], axis=0)
        alcance = ds[min(1, len(ds) - 1)]
        for s in self.vivas:
            if s in picks:
                continue
            # Lo mismo que el original, pero solo en los nodos donde el término cuenta
            cerca = np.flatnonzero(self.D[self.row[s]] < alcance)
            if not len(cerca):
                continue
            tarde = tnow - (t0[cerca] + m.tt(s)[cerca])
            mal = tarde >= config.UBICADOR_NYAD_MARGEN_S
            if not mal.any():
                continue
            nodos = cerca[mal]
            g0 = np.maximum(self._g0(s)[nodos], config.UBICADOR_PISO_CALLADA.get(
                s, config.UBICADOR_PISO_CALLADA_OTRA))
            lp[nodos] += ubicador._robust_log(tarde[mal], sigma, g0)
        exceso = np.maximum(0, self.D[self.row[primera]] - self.dmin)
        g = config.UBICADOR_PISO_VORONOI
        lp += np.log((1 - g) * np.exp(-exceso / config.UBICADOR_C1_KM) + g)
        mejor = int(np.argmax(lp))
        self.ultimo = (ref, float(t0[mejor]), float(alcance[mejor]))
        return mejor

    def coherente(self, picks, now, nodo, hasta):
        """asociador.coherente para la última ubicación (ubicador._coherencia, mismas reglas):
        hasta(estación) = hasta qué hora (s desde el origen) llegaron sus datos."""
        ref, t0b, alcance = self.ultimo
        m = self.malla
        esperadas = calladas = 0.0
        for i in np.flatnonzero(self.D[:, nodo] < alcance):
            s = self.vivas[i]
            p = 1.0 - config.UBICADOR_PISO_CALLADA.get(s, config.UBICADOR_PISO_CALLADA_OTRA)
            if s in picks:
                esperadas += p
                continue
            tp = ref + t0b + float(m.tt(s)[nodo])
            if min(hasta(s), now) - tp < config.UBICADOR_NYAD_MARGEN_S:
                continue
            esperadas += p
            calladas += p
        if esperadas < config.COHERENCIA_MIN_ESPERADAS:
            return True
        return calladas <= config.COHERENCIA_MAX_CALLADAS * esperadas


def _distancia(lat, lon, lats, lons):
    return ubicador._distance_km(np.asarray(lats, float), np.asarray(lons, float), lat, lon)


def sortear(ev, red, ret, cal, rng):
    """Una pasada: [(estación, s del disparo, s de llegada a SismoAlert)] de las que dispararon
    (y conservó el clasificador), en orden de llegada, y {estación: retraso de sus datos, s}."""
    d = simular._dist(ev["lat"], ev["lon"], red.lat, red.lon)
    r = np.maximum(np.hypot(d, ev["z"]), 1)
    det = cal["deteccion"]
    m = ev["m"] + rng.normal(0, simular.SIGMA_MAG)
    p = 1 / (1 + np.exp(-(det["a"] + det["b_mag"] * m + det["c_log10_r"] * np.log10(r))))
    p = np.where(red.sismometro, p, (simular._mmi(np.array([[m]]), r)[0] >= simular.MMI_ACELEROGRAFO))
    dispara = rng.random(len(d)) < p
    disparo = ondas.P(d, ev["z"]) + cal["retardo_disparo_s"] + rng.normal(0, cal["sigma_disparo_s"], len(d))
    retraso = simular.latencia(red, ret, rng, 1)[0]
    llegada = disparo + retraso
    descartada = np.zeros(len(d), bool)
    if FILTROS:
        descartada = dispara & (rng.random(len(d)) >= simular.CLASIFICADOR_CONSERVA)
    orden = [i for i in np.argsort(llegada) if dispara[i] and not descartada[i]]
    # Descartadas por el clasificador que habrían llegado antes que la MAX_ESTACIONES-ésima
    tope = llegada[orden[MAX_ESTACIONES - 1]] if len(orden) >= MAX_ESTACIONES else np.inf
    sortear.descartadas = int((descartada & (llegada <= tope)).sum())
    return ([(red.codigos[i], float(disparo[i]), float(llegada[i])) for i in orden],
            dict(zip(red.codigos, map(float, retraso))))


def pasada(ev, llegadas, ubic, mags, rng, coords, retraso=None):
    """Las actualizaciones del sistema en una pasada: [[hora, lat, lon, prof, M, sM, n], ...].
    retraso: {estación: s}, para la coherencia (None: sin coherencia)."""
    espera = simular.VENTANA_S + simular.PROCESO_S
    n_max = min(len(llegadas), MAX_ESTACIONES)
    if n_max < 2:
        return []
    error = {(s, w): rng.normal(0, mags.coef[w]["sigma"]) for s, _, _ in llegadas[:n_max] for w in VENTANAS}
    # Ubicación con cada estación nueva
    ubicaciones = []
    pasada.espera_coherencia = 0
    for k in range(2, n_max + 1):
        t = round(llegadas[k - 1][2] + espera, 2)
        picks = {s: tp for s, tp, _ in llegadas[:k]}
        nodo = ubic.ubicar(picks, t)
        if (not ubicaciones and retraso is not None
                and not ubic.coherente(picks, t, nodo, lambda s: t - retraso[s])):
            pasada.espera_coherencia += 1
            continue
        ubicaciones.append((t, k, nodo))
    if not ubicaciones:
        return []
    t1 = ubicaciones[0][0]
    horas = sorted({u[0] for u in ubicaciones}
                   | {round(t1 + j * PASO_S, 2) for j in range(1, int(HORIZONTE_S / PASO_S) + 1)})
    m = ubic.malla
    out, previa = [], None
    for t in horas:
        t_ub, k, nodo = [u for u in ubicaciones if u[0] <= t + 1e-6][-1]
        lat, lon, z = float(m.lat[nodo]), float(m.lon[nodo]), float(m.depth[nodo])
        # Magnitud: las 5 más cercanas al epicentro del sistema, con la señal que ya llegó
        recibidas = [(s, tl) for s, _, tl in llegadas[:n_max] if tl <= t - simular.PROCESO_S]
        dist = {s: float(_distancia(lat, lon, [coords[s][0]], [coords[s][1]])[0]) for s, _ in recibidas}
        cerca = min(dist.values())
        usadas = sorted((d, s) for s, d in dist.items()
                        if d <= min(cerca + config.MAGNITUD_MARGEN_KM, config.MAGNITUD_MAX_KM))
        usadas = usadas[:config.MAGNITUD_ESTACIONES] or sorted((d, s) for s, d in dist.items())[:1]
        llegada = dict(recibidas)
        ms, sig = [], []
        for d_sis, s in usadas:
            senal = t - simular.PROCESO_S - llegada[s]   # s de señal de esa estación en el servidor
            w = 30 if senal >= 30 else 5
            w_vista = 30 if senal >= 30 else min(max(senal, 1.0), 5.0)
            d_real = float(_distancia(ev["lat"], ev["lon"], [coords[s][0]], [coords[s][1]])[0])
            r_sis, r_real = max(math.hypot(d_sis, z), 1), max(math.hypot(d_real, ev["z"]), 1)
            ms.append(min(ev["m"], m_saturacion(w_vista)) + mags.sesgo(w, ev["m"]) + error[(s, w)]
                      + mags.coef[w]["b"] * math.log10(r_sis / r_real))
            sig.append(mags.coef[w]["sigma"])
        fila = [round(t, 1), round(lat, 2), round(lon, 2), round(z), round(float(np.median(ms)), 2),
                round(float(np.mean(sig) / math.sqrt(len(ms))), 2), k]
        if previa is None or fila[1:] != previa[1:]:
            out.append(fila)
        previa = fila
    return out


# ------------------------------------------------------------------------------- trabajo
_ESTADO = {}


def _iniciar():
    cal = json.loads((Path(__file__).parent / "calibracion.json").read_text(encoding="utf-8"))
    filas = simular.redes(cal)
    redes = {"actual": filas["actual"], "tel": filas["sgc_telemetria"], "completa": filas["sgc_completa"],
             "sism": filas["sgc_sismometros"]}
    todas = {f[0]: (f[1], f[2]) for v in redes.values() for f in v}
    _ESTADO.update(
        cal=cal, mags=Magnitudes(), coords=todas,
        redes={k: simular.Red(v) for k, v in redes.items()},
        estaciones={k: {f[0]: (None, None, None, f[1], f[2]) for f in v} for k, v in redes.items()},
        malla=ubicador.Malla(stations={s: (None, None, None, *c) for s, c in todas.items()}))


def procesar(ev):
    if not _ESTADO:
        _iniciar()
    E = _ESTADO
    t0 = time.time()
    rng = np.random.default_rng(simular_semilla(ev["id"]))
    salida = {"id": ev["id"], "sorteos": SORTEOS, "filtros": FILTROS, "esc": {}}
    cajas = {}
    for red_n, red in E["redes"].items():
        for ret in simular.RETRASOS:
            pasadas = []
            for _ in range(SORTEOS):
                llegadas, retraso = sortear(ev, red, ret, E["cal"], rng)
                cl = sortear.descartadas
                if len(llegadas) < 2:
                    pasadas.append({"cl": cl} if cl else {})
                    continue
                lat0, lon0 = E["coords"][llegadas[0][0]]
                caja = next((c for c in cajas.setdefault(red_n, [])
                             if abs(c.centro[0] - lat0) <= CAJA_REUSO_GRADOS
                             and abs(c.centro[1] - lon0) <= CAJA_REUSO_GRADOS), None)
                if caja is None:
                    caja = UbicadorCaja(E["malla"], E["estaciones"][red_n], lat0, lon0)
                    cajas[red_n].append(caja)
                act = pasada(ev, llegadas, caja, E["mags"], rng, E["coords"],
                             retraso if FILTROS else None)
                # cl: disparos de sismo que descartó el clasificador; co: estaciones de más que
                # esperó la coherencia antes de declarar el sismo (si no declaró, todas las que vio)
                pasadas.append({"o": [[s, round(tl, 1)] for s, _, tl in llegadas[:MAX_ESTACIONES]],
                                "u": act, "cl": cl, "co": pasada.espera_coherencia})
            salida["esc"][f"{red_n}|{ret}"] = pasadas
        cajas.pop(red_n, None)   # libera memoria: cada red tiene sus propias mallas
    (SALIDA / f"{ev['id']}.json").write_text(json.dumps(salida, separators=(",", ":")), encoding="utf-8")
    return ev["id"], round(time.time() - t0, 1)


def simular_semilla(texto):
    h = 2166136261
    for c in texto.encode():
        h = ((h ^ c) * 16777619) & 0xFFFFFFFF
    return h


def probar_ubicador(n=8):
    """La copia rápida debe dar el mismo nodo y la misma coherencia que ubicador.ubicar."""
    _iniciar()
    E = _ESTADO
    rng = np.random.default_rng(1)
    evs = [e for e in exportar_web.lista_sismos() if e["m"] >= MAG_MIN][:n]
    import asociador
    from obspy import UTCDateTime
    origen = UTCDateTime(2026, 1, 1)
    for ev in evs:
        for red_n in ("tel", "completa"):
            red = E["redes"][red_n]
            ll, ret = sortear(ev, red, "publico", E["cal"], rng)
            if len(ll) < 4:
                continue
            caja = UbicadorCaja(E["malla"], E["estaciones"][red_n], *E["coords"][ll[0][0]])
            for k in (2, 3, 6):
                picks = {s: tp for s, tp, _ in ll[:k]}
                now = ll[k - 1][2] + 4
                rapido = caja.ubicar(picks, now)
                coh = caja.coherente(picks, now, rapido, lambda s: now - ret[s])
                real = ubicador.ubicar(caja.malla, {s: origen + v for s, v in picks.items()}, origen + now,
                                       alive=caja.vivas, hasta=lambda s: origen + now - ret[s])
                ok = (caja.malla.lat[rapido], caja.malla.lon[rapido], caja.malla.depth[rapido]) == \
                     (real.lat, real.lon, real.depth)
                coh_real = asociador.coherente(real)
                err = float(_distancia(ev["lat"], ev["lon"], [real.lat], [real.lon])[0])
                print(f"{ev['id']} M{ev['m']} {red_n} k={k}: {'igual' if ok else 'DISTINTO'} (error {err:.0f} km),"
                      f" coherente {coh}/{coh_real} {real.coherencia['esperadas']}/{real.coherencia['calladas']}")
                assert ok and coh == coh_real


# ------------------------------------------------------------------------------- resumen
def resumen(evs):
    """Medellín: con la ubicación y magnitud del catálogo frente a las del sistema, con la
    misma regla de alerta (prevision.py) y las mismas pasadas."""
    umbral, pmin = config.ALERTA_MMI, config.ALERTA_PROB_MAGNITUD
    med = config.MEDELLIN
    if not _ESTADO:
        _iniciar()
    coords = _ESTADO["coords"]
    hel_cerca = {s for s, c in coords.items() if _distancia(med[0], med[1], [c[0]], [c[1]])[0] <= config.PLUM_RADIO_KM}

    def prev(m, lat, lon, z, sm):
        d = float(_distancia(med[0], med[1], [lat], [lon])[0])
        mmi, s = intensidad.mmi_medellin(m, max(math.hypot(d, z), 1), z, sm)
        return intensidad.prob_excedencia(mmi, s, umbral)

    tabla = {}
    for ev in evs:
        f = SALIDA / f"{ev['id']}.json"
        if not f.exists():
            continue
        dat = json.loads(f.read_text(encoding="utf-8"))
        d = float(_distancia(med[0], med[1], [ev["lat"]], [ev["lon"]])[0])
        r = max(math.hypot(d, ev["z"]), 1)
        mmi_real = intensidad.mmi_medellin(ev["m"], r, ev["z"])[0]
        sacude = mmi_real >= umbral
        ts = ondas.s_time(d, ev["z"])
        p_cat = prev(ev["m"], ev["lat"], ev["lon"], ev["z"], 0)
        for esc, pasadas in dat["esc"].items():
            t = tabla.setdefault(esc, {"sacude": 0, "cat_a_tiempo": 0, "sis_a_tiempo": 0,
                                       "sis_sin_alerta": 0, "no_sacude": 0, "cat_falsas": 0,
                                       "sis_falsas": 0})
            t["sacude" if sacude else "no_sacude"] += 1
            a_cat = a_sis = 0
            for ps in pasadas:
                orden = [s for s, _ in ps.get("o", [])]
                tc = ts_ = math.inf
                for u in ps.get("u", []):
                    hora, lat, lon, z, m, sm, k = u
                    valida = k >= 3 or any(s in hel_cerca for s in orden[:k])
                    if not valida:
                        continue
                    if tc == math.inf and p_cat >= pmin:
                        tc = hora
                    if ts_ == math.inf and prev(m, lat, lon, z, sm) >= pmin:
                        ts_ = hora
                if sacude:
                    a_cat += tc < ts
                    a_sis += ts_ < ts
                    t["sis_sin_alerta"] += (ts_ == math.inf) / len(pasadas)
                else:
                    a_cat += tc < math.inf
                    a_sis += ts_ < math.inf
            n = len(pasadas)
            if sacude:
                t["cat_a_tiempo"] += a_cat / n
                t["sis_a_tiempo"] += a_sis / n
            else:
                t["cat_falsas"] += a_cat / n
                t["sis_falsas"] += a_sis / n
    out = {}
    print("\nMedellín (MMI >= 2 con el catálogo = 'sacude')")
    print("escenario           sacude  a tiempo: catálogo  sistema  | sin alerta (sist.) | no sacude  falsas: catálogo  sistema")
    for esc, t in tabla.items():
        o = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in t.items()}
        out[esc] = o
        print(f"{esc:18s} {t['sacude']:7d}  {t['cat_a_tiempo']:17.1f}  {t['sis_a_tiempo']:7.1f}  | "
              f"{t['sis_sin_alerta']:18.1f} | {t['no_sacude']:9d}  {t['cat_falsas']:16.1f}  {t['sis_falsas']:7.1f}")
    RESUMEN.write_text(json.dumps({"sorteos": SORTEOS, "mag_min": MAG_MIN, "filtros": FILTROS,
                                   "escenarios": out},
                                  indent=1, ensure_ascii=False), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--procesos", type=int, default=5)
    ap.add_argument("--solo", default=None)
    ap.add_argument("--probar", action="store_true")
    ap.add_argument("--rehacer", action="store_true", help="recalcular también los que ya están")
    ap.add_argument("--sin-filtros", action="store_true", help="sin coherencia ni clasificador")
    ap.add_argument("--solo-resumen", action="store_true", help="solo el resumen de Medellín")
    a = ap.parse_args()
    global FILTROS
    FILTROS = not a.sin_filtros
    if a.probar:
        probar_ubicador()
        return
    SALIDA.mkdir(exist_ok=True)
    todos = [e for e in exportar_web.lista_sismos() if e["m"] >= MAG_MIN and (not a.solo or e["id"] == a.solo)]
    if a.solo_resumen:
        resumen(todos)
        return
    evs = [e for e in todos if a.rehacer or a.solo or not (SALIDA / f"{e['id']}.json").exists()]
    print(f"{len(todos) - len(evs)} ya calculados")
    print(f"{len(evs)} sismos M>={MAG_MIN}, {SORTEOS} pasadas por red y retraso")
    t0 = time.time()
    with multiprocessing.Pool(a.procesos) as pool:
        for i, (eid, dt) in enumerate(pool.imap_unordered(procesar, evs), 1):
            if i % 10 == 0 or len(evs) < 10:
                print(f"  {i}/{len(evs)} ({eid}, {dt} s; {time.time() - t0:.0f} s en total)", flush=True)
    resumen(todos)


if __name__ == "__main__":
    main()
