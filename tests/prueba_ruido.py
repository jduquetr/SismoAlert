"""Pruebas sin red de la defensa contra el ruido con la red completa del SGC.

Uso: python tests/prueba_ruido.py [horas]    (por omisión 1 hora simulada; cada hora tarda unos minutos)

Arma la red de ~180 estaciones CM (todas activas, como cuando haya acceso al SeedLink del
SGC) y le pasa al asociador horas de disparos de ruido: disparos sueltos de cada estación y,
lo que más daño hace, ráfagas simultáneas en varios acelerógrafos vecinos (obras, tráfico).
Luego comprueba tres cosas:
  1. sin ninguna defensa, esas ráfagas arman detecciones falsas (la prueba de que el problema existe);
  2. con la prueba de coherencia y la cuarentena de estaciones ruidosas no arman ninguna;
  3. un sismo real metido en medio del ruido se detecta igual.
Los parámetros del ruido son pesimistas respecto de lo medido en octubre-noviembre (ver RED.md).
"""
import json
import math
import os
import random
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

# La red completa: todas las estaciones locales CM en prueba pasan a activas por el servidor "sgc"
d = json.load(open(RAIZ / "red.json", encoding="utf-8"))
d["servidores"]["sgc"] = "prueba:1"
for e in d["estaciones"].values():
    if e["grupo"] == "local" and e["estado"] == "prueba" and e["red"] == "CM":
        e["estado"] = "activa"
tmp = tempfile.mkdtemp()
with open(os.path.join(tmp, "red.json"), "w", encoding="utf-8") as f:
    json.dump(d, f)
os.environ["SISMOALERT_RED"] = os.path.join(tmp, "red.json")
os.environ["SISMOALERT_FUENTES"] = "sgc,earthscope"

from obspy import UTCDateTime as T  # noqa: E402

import config  # noqa: E402
import red  # noqa: E402
import ruido  # noqa: E402
import sources  # noqa: E402
from asociador import BayesAssociator  # noqa: E402
from ubicador import Malla, TiemposP  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


HORAS = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
ESTACIONES = config.STATIONS
ACEL = red.acelerografos() & set(ESTACIONES)
print(f"red completa: {len(ESTACIONES)} estaciones activas, {len(ACEL)} acelerógrafos")
check("la red de la prueba es la del SGC (más de 150 estaciones)", len(ESTACIONES) > 150, str(len(ESTACIONES)))

malla = Malla(step=1.0)  # gruesa: se cuentan detecciones, no se mide la ubicación fina
tp = TiemposP()
T0 = T("2026-12-12T00:00:00")


def distancia(a, b):
    return sources.distance_km(*ESTACIONES[a][3:5], *ESTACIONES[b][3:5])


def ruido_sintetico(horas, semilla, cronicas=()):
    """Disparos (hora, estación, STA/LTA) de ruido pesimista.

    Sueltos: 4 por hora en cada sismómetro y 12 en cada acelerógrafo; el 20 % llega a un STA/LTA
    de 8 o más (en la prueba del 27-sep el ruido dio 5-6; aquí se supone peor). Ráfagas: 2 por
    hora, todos los acelerógrafos a menos de 25 km de uno al azar disparan a la vez (±3 s).
    `cronicas`: estaciones con una falla, 60 disparos por hora.
    """
    rng = random.Random(semilla)
    out = []
    for s in ESTACIONES:
        tasa = 60 if s in cronicas else (12 if s in ACEL else 4)
        for _ in range(int(rng.gauss(tasa * horas, math.sqrt(tasa * horas)))):
            r = rng.uniform(8, 12) if (s in cronicas or rng.random() < 0.2) else rng.uniform(5, 7.5)
            out.append((T0 + rng.uniform(0, horas * 3600), s, r))
    acel = sorted(ACEL)
    for _ in range(int(2 * horas)):
        c = rng.choice(acel)
        t = T0 + rng.uniform(0, horas * 3600)
        for s in acel:
            if distancia(c, s) <= 25:
                out.append((t + rng.uniform(-3, 3), s, rng.uniform(8, 14)))
    return sorted(out, key=lambda x: x[0])


def correr(eventos, cuarentena=False):
    """Pasa los disparos por el asociador, como lo hace el servidor. Devuelve (detecciones, cuarentena)."""
    dets = {}
    ahora = {"t": T0}
    q = ruido.Cuarentena(reloj=lambda: ahora["t"].timestamp, cada_s=30) if cuarentena else None
    if q:
        q.escucha(ESTACIONES)
    a = BayesAssociator(on_detection=lambda x: dets.__setitem__(x["id"], x),
                        on_update=lambda x: dets.__setitem__(x["id"], x),
                        malla=malla, clock=lambda: ahora["t"],
                        alive=lambda: [s for s in ESTACIONES if not (q and q.bloqueada(s))],
                        hasta=lambda s: ahora["t"])
    for t, s, r in eventos:
        ahora["t"] = t
        if q:
            q.disparo(s, t.timestamp)
            if q.bloqueada(s):
                continue
        a.trigger(s, t, r)
    return list(dets.values()), q


# Un sismo real a ~120 km al suroeste de Medellín (Chocó), M5, a la hora 3 del ruido
sismo = (5.4, -76.4, 25)
origen = T0 + 3 * 3600 + 17
disparos_sismo = []
for s in ESTACIONES:
    dist = sources.distance_km(sismo[0], sismo[1], *ESTACIONES[s][3:5])
    if dist < 350:
        disparos_sismo.append((origen + float(tp(dist, sismo[2])) + 3.0, s, 20.0 - dist / 30))
check("el sismo de la prueba lo ven varias estaciones", len(disparos_sismo) >= 8, str(len(disparos_sismo)))

# Estaciones con una falla (60 disparos por hora): las que la cuarentena debe sacar
cronicas = {"MEDEC", "CBOC"} & set(ESTACIONES) or set(list(ESTACIONES)[:2])
disparos_ruido = ruido_sintetico(HORAS, 1, cronicas)
print(f"{len(disparos_ruido)} disparos de ruido en {HORAS:g} h; estaciones averiadas: {sorted(cronicas)}")

# 1) Sin ninguna defensa
config.COHERENCIA_MIN_ESPERADAS = float("inf")
sin, _ = correr(disparos_ruido)
print(f"  sin defensas: {len(sin)} detecciones falsas")
check("sin defensas el ruido sí arma detecciones falsas (el problema existe)", len(sin) > 0, str(len(sin)))

# 2) Con la prueba de coherencia
config.COHERENCIA_MIN_ESPERADAS = 2.0
con, _ = correr(disparos_ruido)
print(f"  con coherencia: {len(con)} detecciones falsas")
check("la coherencia baja las falsas", len(con) < len(sin), f"{len(con)} de {len(sin)}")

# 3) Con coherencia y cuarentena
cuar, q = correr(disparos_ruido, cuarentena=True)
print(f"  con coherencia y cuarentena: {len(cuar)} detecciones falsas; en cuarentena: {q.lista()}")
check("las estaciones averiadas entran en cuarentena", set(q.lista()) >= cronicas, str(q.lista()))
check("ninguna estación sana entra en cuarentena", set(q.lista()) <= cronicas | ACEL, str(q.lista()))
check("con las dos defensas quedan menos falsas que sin ellas", len(cuar) < len(sin), f"{len(cuar)} de {len(sin)}")

# 4) El sismo real, metido en el ruido, se detecta con todas las defensas
mezcla = sorted(disparos_ruido + disparos_sismo, key=lambda x: x[0])
dets, q = correr(mezcla, cuarentena=True)
cerca = [x for x in dets if abs(T(x["first_onset"]) - (origen + 5)) < 60]
check("el sismo real se detecta entre el ruido", len(cerca) >= 1, f"{len(dets)} detecciones, {len(cerca)} del sismo")
if cerca:
    u = cerca[0].get("ubicacion") or {}
    if u.get("lat") is not None:
        err = sources.distance_km(u["lat"], u["lon"], sismo[0], sismo[1])
        check("y se ubica a menos de 150 km", err < 150, f"error {err:.0f} km")

print("\nTodas las pruebas pasaron." if not failures else f"\nFallaron: {failures}")
sys.exit(1 if failures else 0)
