"""Tiempos de viaje de las ondas P y S para la simulación: modelo regional de los Andes.

La simulación propaga las ondas con el modelo 1D que usa el SGC para localizar (Ojeda y
Havskov, 2001; tablas de tools/tabla_tiempos_andes.py), el mismo con que salieron el epicentro,
la profundidad y la hora de origen del catálogo. La alerta en vivo, y por tanto el ubicador
dentro de modelo/sistema.py, sigue con IASP91 (traveltime.py): en la simulación, como en la
realidad, el sistema ubica con un modelo que no es exactamente el de la Tierra.

Frente a IASP91, la P llega unos 1,5 s antes y la S de 2 a 5 s antes entre 200 y 1.000 km. Con
los disparos reales (739 pares sismo-estación, 22-oct a 15-nov de 2026) los dos modelos explican
la P igual de bien: dispersión de 1,9 s con IASP91 y 2,0 s con este, sin tendencia con la
distancia en ninguno. La S no se ha podido comprobar (no hay lecturas de S).
"""
from pathlib import Path

from traveltime import Tabla

RAIZ = Path(__file__).parent.parent
MODELO = "andes_sgc"
P = Tabla(RAIZ / "tiempos_p_andes.json")
S = Tabla(RAIZ / "tiempos_s_andes.json")


def p_time(dist_km, depth_km):
    """Tiempo (s) de la primera P desde el origen."""
    return float(P(dist_km, depth_km or 0))


def s_time(dist_km, depth_km):
    """Tiempo (s) de la primera S desde el origen."""
    return float(S(dist_km, depth_km or 0))
