"""Ubicación de sismos lejanos con estaciones de las Américas (solo para informar).

El ubicador de la red (ubicador.py) busca el epicentro dentro de REGION y con nuestras ~11
estaciones, todas en Colombia, el Caribe y Ecuador. Un sismo grande lejano llega a todas por
el mismo lado y el ubicador lo deja en el borde de su malla: el M6,8 de Chiapas del 30-nov-2026
(16,5° N, 93,5° O) quedó en Nicaragua (11,8° N, 85,6° O) con M4,4.

Aquí, aparte de la alerta, se escuchan además unas 30 estaciones de banda ancha de México a
Chile (config.ESTACIONES_LEJANAS, todas del SeedLink de EarthScope) y se guardan sus disparos
fuertes. Cuando hay una detección, se busca su epicentro en toda REGION_LEJANA:

- los disparos fuertes de la detección son del sismo (con piso por si alguno es ruido);
- cada estación lejana suma si alguno de sus disparos cae donde debía llegarle la P (tanto más
  cuanto mejor encaja, frente a la probabilidad de que fuera ruido), y resta si ya debió
  llegarle y calló estando más cerca que la segunda estación de la detección (si dos más
  lejanas lo registraron, esta también debió). El ruido que no encaja cuenta como silencio;
- primero en una malla de 1° y después de 0,2° alrededor del mejor; con los disparos lejanos
  que encajan se vuelve a ubicar (su hora fija mejor el origen).

El resultado va en det["ubicacion_lejana"] solo si al menos LEJANOS_MIN_ESTACIONES estaciones
lejanas encajan y el epicentro cae fuera de REGION o lejos del de la red. No cambia ni la
detección ni la alerta para Medellín: sirve para decir qué sismo fue y para su magnitud
(magnitud.MagnitudLejana) mientras sale el catálogo.
"""
import threading
from collections import deque

import numpy as np

import config
from ubicador import TiemposP, _distance_km

EPS = 1e-12


def _robust(r, sigma, g0):
    return np.log((1 - g0) * np.exp(-0.5 * (r / sigma) ** 2) + g0 + EPS)


class _Malla:
    def __init__(self, lats, lons, depths, coords, tp):
        la, lo, de = np.meshgrid(lats, lons, depths, indexing="ij")
        self.lat, self.lon, self.depth = la.ravel(), lo.ravel(), de.ravel()
        self.coords, self.tp = coords, tp
        self._d, self._t = {}, {}

    def dist(self, s):
        if s not in self._d:
            lat, lon = self.coords[s]
            self._d[s] = _distance_km(self.lat, self.lon, lat, lon).astype(np.float32)
        return self._d[s]

    def tt(self, s):
        if s not in self._t:
            self._t[s] = self.tp(self.dist(s), self.depth).astype(np.float32)
        return self._t[s]


def region_nombre(lat, lon):
    """Región de Flinn-Engdahl (la que usan el USGS y el EMSC), o None."""
    try:
        from obspy.geodetics import FlinnEngdahl
        return FlinnEngdahl().get_region(lon, lat)
    except Exception:
        return None


class Lejanos:
    def __init__(self, lejanas=None, red=None):
        self.lejanas = config.ESTACIONES_LEJANAS if lejanas is None else lejanas
        red = config.STATIONS if red is None else red
        self.coords = {s: v[3:5] for s, v in {**red, **self.lejanas}.items()}
        self.picks = {s: deque() for s in self.lejanas}  # estación -> [[onset, ratio]]
        self.lock = threading.Lock()
        self._tp = None
        self._gruesa = None

    # ------------------------------------------------------------------ disparos
    def disparo(self, sta, onset, ratio):
        with self.lock:
            q = self.picks.get(sta)
            if q is None:
                return
            q.append([onset, float(ratio)])
            while q and onset - q[0][0] > config.LEJANOS_GUARDAR_S:
                q.popleft()

    def pico(self, sta, onset, ratio):
        with self.lock:
            q = self.picks.get(sta)
            if q and q[-1][0] == onset:
                q[-1][1] = max(q[-1][1], float(ratio))

    def candidatos(self, desde, hasta):
        """Disparos fuertes de las estaciones lejanas en [desde, hasta]: {estación: [onset]}."""
        with self.lock:
            return {s: [t for t, r in q if desde <= t <= hasta and r >= config.MIN_RATIO]
                    for s, q in self.picks.items()}

    # ------------------------------------------------------------------ ubicación
    def _mallas(self):
        if self._gruesa is None:
            self._tp = TiemposP()
            r, p = config.REGION_LEJANA, config.LEJANOS_PASO_GRUESO
            self._gruesa = _Malla(np.arange(r["minlat"], r["maxlat"] + 1e-9, p),
                                  np.arange(r["minlon"], r["maxlon"] + 1e-9, p),
                                  config.LEJANOS_PROFUNDIDADES_KM, self.coords, self._tp)
        return self._gruesa

    def _fina(self, lat, lon):
        p, a = config.LEJANOS_PASO_FINO, config.LEJANOS_RADIO_FINO
        return _Malla(np.arange(lat - a, lat + a + 1e-9, p), np.arange(lon - a, lon + a + 1e-9, p),
                      config.LEJANOS_PROFUNDIDADES_KM, self.coords, self._tp)

    @staticmethod
    def _sigma(d):
        return config.LEJANOS_SIGMA_S + d / 1000.0 * config.LEJANOS_SIGMA_POR_1000KM

    def _puntaje(self, m, fijos, cand, ref, ahora, vivas):
        """log-probabilidad de cada nodo, la hora de origen (s desde ref) y, por estación
        lejana, el residuo del disparo que mejor encaja (o None)."""
        obs = np.array([fijos[s] - ref for s in fijos], dtype=np.float32)[:, None]
        tt = np.stack([m.tt(s) for s in fijos])
        t0 = np.median(obs - tt, axis=0)
        lp = np.zeros_like(t0)
        dists = np.stack([m.dist(s) for s in fijos])
        for k, s in enumerate(fijos):
            lp += _robust(obs[k] - t0 - tt[k], self._sigma(dists[k]), config.LEJANOS_PISO_RED)
        ds = np.sort(dists, axis=0)
        alcance = ds[min(1, len(ds) - 1)]
        tahora = ahora - ref
        for s in vivas:
            if s in fijos:
                continue
            pred = t0 + m.tt(s)
            sig = self._sigma(m.dist(s))
            llego = tahora - pred >= config.UBICADOR_NYAD_MARGEN_S
            debia = llego & (m.dist(s) < alcance)
            term = np.where(debia, np.log(config.LEJANOS_PISO_CALLADA), 0.0)
            if cand.get(s):
                rel = np.array([t - ref for t in cand[s]], dtype=np.float32)[:, None]
                r = np.min(np.abs(rel - pred), axis=0)
                ok = r <= config.UBICADOR_A * sig
                # Un disparo que encaja suma (frente a que fuera ruido que cayó ahí por azar):
                # si no, un epicentro que solo explica la red empata con el que explica todo
                g = config.LEJANOS_PISO_LEJANA
                term = np.where(ok, _robust(r, sig, g) - np.log(g), term)
            lp += term
        return lp, t0

    def ubicar(self, red_picks, ahora, vivas=None, ubicacion_red=None):
        """red_picks: {estación de la red: UTCDateTime} (disparos fuertes de la detección).
        vivas: estaciones lejanas que están mandando datos. Devuelve un dict o None."""
        red_picks = {s: t for s, t in red_picks.items() if s in self.coords}
        if not red_picks:
            return None
        primero = min(red_picks.values())
        cand = self.candidatos(primero - config.LEJANOS_ANTES_S, ahora)
        vivas = [s for s in (self.lejanas if vivas is None else vivas) if s in self.lejanas]
        ref = primero
        fijos = dict(red_picks)
        best = None
        for _ in range(3):
            g = self._mallas()
            lp, _ = self._puntaje(g, fijos, cand, ref, ahora, vivas)
            b = int(np.argmax(lp))
            f = self._fina(float(g.lat[b]), float(g.lon[b]))
            lp, t0 = self._puntaje(f, fijos, cand, ref, ahora, vivas)
            b = int(np.argmax(lp))
            res = {}
            for s in self.lejanas:
                if s in red_picks or not cand.get(s):
                    continue
                pred = t0[b] + f.tt(s)[b]
                sig = self._sigma(float(f.dist(s)[b]))
                r = [(abs(t - ref - pred), t) for t in cand[s]]
                rmin, t = min(r)
                if rmin <= config.UBICADOR_A * sig:
                    res[s] = t
            best = (f, lp, t0, b, res)
            nuevos = {**red_picks, **res}
            if nuevos == fijos:
                break
            fijos = nuevos
        f, lp, t0, b, lejanas = best
        lat, lon, depth = float(f.lat[b]), float(f.lon[b]), float(f.depth[b])
        w = np.exp(lp - lp[b])
        w /= w.sum()
        d = _distance_km(f.lat, f.lon, lat, lon)
        incert = float(np.sqrt(np.sum(w * d ** 2)))
        origin = ref + float(t0[b])
        residuos = {s: round(float(t - origin - f.tt(s)[b]), 1)
                    for s, t in {**red_picks, **lejanas}.items()}
        out = {"lat": round(lat, 2), "lon": round(lon, 2), "depth": depth, "origin": str(origin),
               "incertidumbre_km": round(incert), "residuos_s": residuos,
               "lejanas": sorted(lejanas, key=lejanas.get),
               "region": region_nombre(lat, lon),
               "distancia_medellin_km": round(float(_distance_km(
                   np.array(lat), np.array(lon), *config.MEDELLIN)))}
        if len(lejanas) < config.LEJANOS_MIN_ESTACIONES:
            return None
        r = config.REGION
        dentro = r["minlat"] <= lat <= r["maxlat"] and r["minlon"] <= lon <= r["maxlon"]
        if dentro and ubicacion_red:
            if float(_distance_km(np.array(lat), np.array(lon), ubicacion_red["lat"],
                                  ubicacion_red["lon"])) < config.LEJANOS_DISTINTA_KM:
                return None  # la red ya lo ubica: no hace falta otra ubicación
        return out
