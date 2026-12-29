"""Detección STA/LTA por estación y asociación entre estaciones."""
import threading
import time

import numpy as np
from obspy import Stream, UTCDateTime
from obspy.signal.trigger import classic_sta_lta

import clasificador
import config
import magnitud
import red
import sacudida

# Sensibilidad de cada sensor (cuentas por m/s, la de la vertical: las horizontales difieren
# menos de 8 %), para pasar la señal a velocidad del suelo
SENS = getattr(magnitud.Magnitud(), "sens", {})
# Acelerógrafos (red.json): sus medidas de velocidad salen integrando una vez
ACELEROGRAFOS = red.acelerografos()
# Niveles de intensidad cuyo primer cruce se anota (los de la evaluación)
NIVELES_MMI = [x / 2 for x in range(3, 15)]


class StationTrigger:
    """Mantiene un búfer de señal de una estación y detecta inicios de sismo."""

    def __init__(self, station):
        self.station = station
        self.stream = Stream()
        self.triggered = False
        self.onset = None
        self.peak_ratio = 0.0
        self.off_since = None     # cuándo bajó del umbral (para el tiempo muerto)
        self.last_checked = None  # último instante ya evaluado
        self.last_packet = None   # hora de llegada del último paquete (reloj local)
        self.last_sample = None   # hora del último dato (UTCDateTime)
        # Amplitudes máximas del último disparo (magnitud.medir): con ellas se estima la
        # magnitud (magnitud.py), más la sacudida medida (_seguir)
        self.amps = {}
        self.horiz = {}  # canal horizontal -> Stream
        self.sacudida = {}

    def reset(self):
        """Descarta la señal acumulada; el STA/LTA se vuelve a estabilizar (~35 s)."""
        self.stream = Stream()
        self.triggered = False
        self.onset = None
        self.peak_ratio = 0.0
        self.amps = {}
        self.sacudida = {}
        self.off_since = None
        self.last_checked = None

    def add(self, trace):
        """Agrega un trozo de señal. Devuelve la hora de inicio si hay un disparo nuevo.

        Las componentes horizontales no disparan: solo sirven para medir la sacudida.
        """
        if trace.stats.channel[-1:] in ("N", "E", "1", "2"):
            self._add_horiz(trace)
            self._seguir()
            return None
        self.last_packet = time.time()
        if len(self.stream):
            gap = trace.stats.starttime - self.stream[0].stats.endtime
            if gap > config.GAP_RESET_S:
                # Un hueco (reconexión, corte de red, PC suspendido) no se rellena: unir la
                # señal a través de él produce un salto que dispara con STA/LTA ~30 en todas
                # las estaciones a la vez. Se empieza de cero.
                self.reset()
        self.stream += trace
        self.stream.merge(method=1, fill_value="interpolate")
        tr = self.stream[0]
        tr.stats.processing = []
        self.last_sample = tr.stats.endtime
        tr.trim(tr.stats.endtime - config.BUFFER_S)
        onset = self._evaluate()
        self._seguir()
        return onset

    def _add_horiz(self, trace):
        st = self.horiz.setdefault(trace.stats.channel, Stream())
        if len(st) and trace.stats.starttime - st[0].stats.endtime > config.GAP_RESET_S:
            st.clear()
        st += trace
        st.merge(method=1, fill_value="interpolate")
        st[0].stats.processing = []
        st[0].trim(st[0].stats.endtime - config.BUFFER_S)

    def _seguir(self):
        """Sacudida desde el último disparo (sacudida.py), durante INTENSIDAD_SEGUIR_S.

        Queda en self.amps (así llega al asociador con las amplitudes de la magnitud):
        "pgv_cms" máxima hasta ahora, "pgv_comp" ("h" con las dos horizontales, "z" con la
        vertical), "mmi" su intensidad, "cruces" {nivel: hora del primer cruce} y "pd" (Pd y
        τc de los primeros 3 s, o {} si no se pudo medir).
        """
        sens = SENS.get(self.station)
        if self.onset is None or not len(self.stream) or not sens:
            return
        z = self.stream[0]
        if z.stats.endtime - self.onset > config.INTENSIDAD_SEGUIR_S:
            return
        s = self.sacudida
        h = [st[0] for st in self.horiz.values() if len(st)
             and st[0].stats.endtime > self.onset - 30]
        trazas, comp = (h[:2], "h") if len(h) >= 2 else ([z], "z")
        acc = self.station in ACELEROGRAFOS
        serie = sacudida.serie(trazas, sens, self.onset,
                               1.0 if comp == "h" else config.INTENSIDAD_FACTOR_Z, acc)
        if serie is not None:
            t0, df, v = serie
            if comp == "h" or s.get("pgv_comp") != "h":
                mmi = sacudida.mmi(v)
                cruces = s.setdefault("cruces", {})
                for nivel in NIVELES_MMI:
                    k = f"{nivel:.1f}"
                    if k not in cruces and mmi.max() >= nivel:
                        cruces[k] = str(t0 + int(np.argmax(mmi >= nivel)) / df)
                if v.max() > s.get("pgv_cms", 0):
                    s.update(pgv_cms=float(v.max()), mmi=round(float(mmi.max()), 2))
                s["pgv_comp"] = comp
        if "pd" not in s and z.stats.endtime >= self.onset + 3:
            s["pd"] = sacudida.pd_tauc(z, self.onset, sens, acc=acc) or {}
        if ("p_sismo" not in s
                and (config.CLASIFICADOR_MODO != "apagado" or clasificador.REGISTRO is not None)
                and z.stats.endtime >= self.onset + clasificador.VENTANA_S):
            # ¿sismo o ruido? (clasificador.py); se calcula una vez por disparo y, si el servidor
            # lo pidió, sus medidas quedan en el registro para aprender (tools/aprendizaje.py)
            s["p_sismo"] = clasificador.evaluar(
                z, [st[0] for st in self.horiz.values() if len(st)], self.onset, sens, acc,
                self.peak_ratio, station=self.station)
        self.amps.update(s)

    def _evaluate(self):
        tr = self.stream[0].copy()
        df = tr.stats.sampling_rate
        nlta = int(config.LTA_S * df)
        if tr.stats.npts < nlta + int(5 * df):
            return None
        tr.detrend("demean")
        tr.taper(0.02, side="left")
        # Estaciones con muestreo bajo (p. ej. BHZ a 20 Hz) no admiten el tope de 10 Hz
        fmax = min(config.BANDPASS[1], 0.4 * df)
        tr.filter("bandpass", freqmin=config.BANDPASS[0], freqmax=fmax, corners=4, zerophase=False)
        cft = classic_sta_lta(tr.data, int(config.STA_S * df), nlta)
        start = tr.stats.starttime
        # Solo evaluar muestras nuevas y con el LTA ya estable
        first = nlta
        if self.last_checked is not None:
            first = max(first, int((self.last_checked - start) * df) + 1)
        self.last_checked = tr.stats.endtime
        new_onset = None
        for i in range(first, len(cft)):
            v = cft[i]
            t = start + i / df
            if not self.triggered:
                dead = self.off_since is not None and t - self.off_since < config.DEAD_TIME_S
                if v >= config.THR_ON and not dead:
                    self.triggered = True
                    self.onset = t
                    self.peak_ratio = v
                    self.sacudida = {}
                    new_onset = t
            else:
                self.peak_ratio = max(self.peak_ratio, v)
                if v <= config.THR_OFF:
                    self.triggered = False
                    self.off_since = t
        # Amplitudes para la magnitud, hasta que se completa la ventana más larga
        if self.onset is not None and (new_onset or tr.stats.endtime - self.onset
                                       <= max(config.MAGNITUD_VENTANAS_S) + 10):
            self.amps = dict(magnitud.medir(self.stream[0], self.onset,
                                            acc=self.station in ACELEROGRAFOS), **self.sacudida)
        return new_onset

    def status(self):
        return {
            "station": self.station,
            "triggered": self.triggered,
            "peak_ratio": round(float(self.peak_ratio), 1) if self.triggered else None,
            "latency_s": (round(UTCDateTime() - self.last_sample, 1)
                          if self.last_sample else None),
            "last_packet_age_s": (round(time.time() - self.last_packet, 1)
                                  if self.last_packet else None),
        }


# Lo que ve la gente en la página, las notificaciones y Telegram. El nivel interno (alta,
# media, baja, catálogo) no cambia para no romper los registros guardados. El nivel dice qué
# tan seguro está el sistema de que hay un sismo y si se registró en Medellín; no dice qué
# tan fuerte es ni si se siente: eso lo dice la intensidad prevista (prevision.py) o, sin
# ella, la prioridad que llega con la confirmación de un catálogo.
LEVEL_LABELS = {
    "alta": "Registrado en Medellín",
    "media": "Sismo lejos de Medellín",
    "baja": "Posible sismo, sin confirmar",
    "catálogo": "Reportado por un catálogo",
}


def simultaneous_artifact(det):
    """Motivo si la detección parece un artefacto de la señal y no un sismo, si no None.

    Un sismo de la región no llega casi a la vez a estaciones separadas por cientos de km:
    la onda más rápida (Pn, 8 km/s) tarda más de 100 s en recorrer 800 km, así que las
    estaciones se van sumando de a poco. Cuando un bloque de 6 o más estaciones dispara
    fuerte dentro de 20 s y en él hay pares a más de 800 km, la causa es la señal misma
    (un hueco al reconectar, un corte de red), no un sismo. Se busca el bloque y no todo
    el rango porque un disparo de ruido suelto puede estirar la ventana.
    """
    import math
    strong = sorted((UTCDateTime(v["onset"]), s) for s, v in det.get("stations", {}).items()
                    if v["ratio"] >= config.MIN_RATIO and s in config.STATIONS)
    best = []
    for i, (t_i, _) in enumerate(strong):
        block = [(t, s) for t, s in strong[i:] if t - t_i <= 20]
        if len(block) > len(best):
            best = block
    if len(best) < 6:
        return None
    pos = [config.STATIONS[s][3:5] for _, s in best]
    far = max(111.2 * math.dist(a, b) for a in pos for b in pos)
    if far < 800:
        return None
    span = best[-1][0] - best[0][0]
    return (f"{len(best)} estaciones dispararon en {span:.0f} s estando hasta a {far:.0f} km entre "
            "sí; un sismo de la región no llega tan rápido. Probable hueco en la señal "
            "(reconexión o corte de red).")


def n_groups(stations):
    """Cuenta confirmaciones independientes (las estaciones agrupadas valen por una)."""
    return len({config.STATION_GROUPS.get(s, s) for s in stations})


class Associator:
    """Agrupa disparos cercanos en el tiempo y decide cuándo hay una detección."""

    def __init__(self, on_detection, on_update):
        self.on_detection = on_detection  # detección nueva
        self.on_update = on_update        # cambia el nivel o se suman estaciones
        self.lock = threading.Lock()
        self.pending = {}  # estación -> {"onset": UTCDateTime, "ratio": float}
        self.current = None

    def trigger(self, station, onset, ratio):
        """Una estación acaba de dispararse."""
        with self.lock:
            cur = self.current
            if cur and onset - cur["first_onset"] <= config.ASSOC_WINDOW_S:
                if station not in cur["stations"]:
                    cur["stations"][station] = {"onset": str(onset), "ratio": round(float(ratio), 1)}
                    self._refresh(cur)
                return
            self.pending = {s: p for s, p in self.pending.items()
                            if onset - p["onset"] <= config.ASSOC_WINDOW_S}
            self.pending.setdefault(station, {"onset": onset, "ratio": float(ratio)})
            self._check_pending()

    def peak(self, station, ratio):
        """Actualiza la relación STA/LTA máxima de una estación disparada."""
        with self.lock:
            cur = self.current
            if cur and station in cur["stations"]:
                old = cur["stations"][station]["ratio"]
                if ratio > old + 0.5:
                    cur["stations"][station]["ratio"] = round(float(ratio), 1)
                    self._refresh(cur, quiet=True)
            elif station in self.pending:
                self.pending[station]["ratio"] = max(self.pending[station]["ratio"], float(ratio))
                self._check_pending()

    def _check_pending(self):
        local = self.pending.get(config.LOCAL_STATION)
        local_strong = (config.ALERT_LOCAL_ONLY and local is not None
                        and local["ratio"] >= config.LOCAL_ONLY_MIN_RATIO)
        strong = [s for s, p in self.pending.items() if p["ratio"] >= config.MIN_RATIO]
        needed = (config.MIN_STATIONS if config.LOCAL_STATION in strong
                  else config.MIN_STATIONS_REMOTE)
        if n_groups(strong) >= needed or local_strong:
            # La ventana arranca en el primer disparo fuerte; los débiles solo acompañan
            anchors = strong or [config.LOCAL_STATION]
            first = min(self.pending[s]["onset"] for s in anchors)
            det = {
                "id": f"DET{first.strftime('%Y%m%d%H%M%S')}",
                "first_onset": first,
                "detected_at": UTCDateTime(),
                "stations": {s: {"onset": str(p["onset"]), "ratio": round(p["ratio"], 1)}
                             for s, p in self.pending.items()},
            }
            self._set_level(det)
            self.current = det
            self.pending = {}
            self.on_detection(det)

    def _refresh(self, det, quiet=False):
        old = det.get("level")
        self._set_level(det)
        if not quiet or det["level"] != old:
            self.on_update(det)

    @staticmethod
    def _set_level(det):
        sts = {s: p for s, p in det["stations"].items() if p["ratio"] >= config.MIN_RATIO}
        n = len(sts)
        if n_groups(sts) >= config.MIN_STATIONS and config.LOCAL_STATION in sts:
            det["level"] = "alta"
            det["message"] = (f"{LEVEL_LABELS['alta']}: la estación de Medellín (HEL) y {n - 1} "
                              f"{'estación' if n - 1 == 1 else 'estaciones'} más lo registraron")
        elif n_groups(sts) >= config.MIN_STATIONS_REMOTE:
            det["level"] = "media"
            det["message"] = (f"{LEVEL_LABELS['media']}: {n} estaciones lo registraron, "
                              "pero no la de Medellín (HEL)")
        else:
            det["level"] = "baja"
            det["message"] = (f"{LEVEL_LABELS['baja']}: solo la estación de Medellín (HEL) registró "
                              "una sacudida; puede ser ruido local")
