"""Cuarentena de estaciones ruidosas: una estación que dispara mucho más que las demás deja de
contar para la detección, y vuelve sola cuando se calma.

Con la red del SGC (~180 estaciones, 70 de ellas acelerógrafos urbanos) siempre habrá alguna
estación con una obra, un generador o una falla del sensor que dispare decenas de veces por
hora. Una sola de ésas no arma detecciones, pero varias cerca unas de otras sí (el ruido de los
acelerógrafos coincide entre vecinos). Esta es la tercera defensa, junto a la prueba de
coherencia (asociador.coherente) y el clasificador sismo/ruido (clasificador.py): no mira cada
disparo sino el comportamiento de la estación.

Una estación entra en cuarentena si en la última hora dispara al menos RUIDO_MIN_POR_HORA veces
y RUIDO_FACTOR veces más que la mediana de las estaciones. Compararla con la mediana evita que
un sismo (que dispara a todas, y más a las cercanas) o una réplica la saque: solo sale la que
se aparta del resto. Sale de la cuarentena cuando baja de RUIDO_SALIDA veces ese umbral.
En cuarentena la estación se sigue escuchando y sus disparos se siguen registrando (como los
de una estación en prueba), pero no entran al asociador ni cuentan como estación viva.
"""
import threading
import time
from collections import deque
from statistics import median

import config


class Cuarentena:
    def __init__(self, ventana_s=None, factor=None, minimo=None, salida=None, cada_s=30,
                 reloj=time.time, note=None):
        self.ventana_s = ventana_s or config.RUIDO_VENTANA_S
        self.factor = factor or config.RUIDO_FACTOR
        self.minimo = minimo or config.RUIDO_MIN_POR_HORA
        self.salida = salida or config.RUIDO_SALIDA
        self.cada_s = cada_s
        self.reloj = reloj
        self.note = note or (lambda msg: None)
        self.disparos = {}      # estación -> instantes de sus disparos en la ventana
        self.en_cuarentena = {}  # estación -> desde cuándo
        self._ultimo = 0.0
        self._lock = threading.Lock()

    def escucha(self, estaciones):
        """Estaciones que se comparan entre sí (las que se escuchan, dispare o no)."""
        with self._lock:
            for s in estaciones:
                self.disparos.setdefault(s, deque())

    def disparo(self, sta, t=None):
        with self._lock:
            self.disparos.setdefault(sta, deque()).append(self.reloj() if t is None else t)

    def _por_hora(self, ahora):
        out = {}
        for s, d in self.disparos.items():
            while d and d[0] < ahora - self.ventana_s:
                d.popleft()
            out[s] = len(d) * 3600.0 / self.ventana_s
        return out

    def _revisar(self, ahora):
        tasas = self._por_hora(ahora)
        base = median(tasas.values()) if tasas else 0.0
        umbral = max(self.minimo, self.factor * base)
        for s, r in tasas.items():
            if s not in self.en_cuarentena and r >= umbral:
                self.en_cuarentena[s] = ahora
                self.note(f"Estación {s} en cuarentena por ruido: {r:.0f} disparos por hora "
                          f"(la mediana de la red es {base:.1f})")
            elif s in self.en_cuarentena and r < self.salida * umbral:
                del self.en_cuarentena[s]
                self.note(f"Estación {s} sale de la cuarentena: {r:.0f} disparos por hora")

    def bloqueada(self, sta):
        """True si la estación está en cuarentena (se revisa a lo más cada `cada_s` segundos)."""
        with self._lock:
            ahora = self.reloj()
            if ahora - self._ultimo >= self.cada_s:
                self._ultimo = ahora
                self._revisar(ahora)
            return sta in self.en_cuarentena

    def lista(self):
        with self._lock:
            return sorted(self.en_cuarentena)
