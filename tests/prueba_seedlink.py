"""Pruebas sin red del cliente SeedLink contra un servidor falso en el equipo.

Uso: python tests/prueba_seedlink.py
Comprueba lo que la red del SGC va a exigir: que una estación rechazada no tumbe la conexión,
que al reconectar se reanude desde el número de secuencia siguiente, y que un corte largo
vuelva a pedir en vivo.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seedlink  # noqa: E402
from falso_seedlink import Falso  # noqa: E402
from seedlink import SeedLinkClient  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def correr(cliente):
    try:
        cliente.run()
    except ConnectionError:
        pass


# 1) Una estación que el servidor no conoce no tumba la conexión
srv = Falso({"HEL", "RUS"})
vistos = []
msgs = []
cli = SeedLinkClient(srv.addr, [("CM", "HEL", "00HHZ"), ("CM", "NOEXISTE", "00HHZ"),
                                ("CM", "RUS", "00HHZ")], lambda tr: vistos.append(tr.stats.station),
                     timeout=3, on_estado=msgs.append)
correr(cli)
check("recibe las estaciones que sí existen", sorted(set(vistos)) == ["HEL", "RUS"], str(set(vistos)))
check("anota la rechazada", list(cli.rechazadas) == [("CM", "NOEXISTE")], str(cli.rechazadas))
check("avisa cuáles se rechazaron", any("NOEXISTE" in m for m in msgs), str(msgs))

# 2) Un canal que no existe (SELECT con ERROR) tampoco la tumba
srv2 = Falso({"HEL"})
v2 = []
cli2 = SeedLinkClient(srv2.addr, [("CM", "HEL", "00HHZ"), ("CM", "HEL", "00ZZZ")], lambda tr: v2.append(1),
                      timeout=3, on_estado=lambda m: None)
correr(cli2)
check("la primera orden de la estación vale aunque la segunda selección falle", len(v2) > 0)

# 3) Si ninguna estación es aceptada, la conexión sí falla (el bucle del servidor reintenta)
srv3 = Falso(set())
cli3 = SeedLinkClient(srv3.addr, [("CM", "HEL", "00HHZ")], lambda tr: None, timeout=3,
                      on_estado=lambda m: None)
try:
    cli3.run()
    check("sin ninguna estación aceptada falla", False)
except ConnectionError as e:
    check("sin ninguna estación aceptada falla", "ninguna" in str(e), str(e))

# 4) Al reconectar, reanuda desde el número de secuencia siguiente
srv4 = Falso({"HEL"}, n=3)
cli4 = SeedLinkClient(srv4.addr, [("CM", "HEL", "00HHZ")], lambda tr: None, timeout=3,
                      on_estado=lambda m: None)
correr(cli4)
check("recuerda el último número de secuencia", cli4.seq.get(("CM", "HEL")) == 3, str(cli4.seq))
srv4.seq_inicial = 4
correr(cli4)
check("la primera vez pide en vivo", "DATA" in srv4.conexiones[0] and not any(
    o.startswith("DATA ") for o in srv4.conexiones[0]), str(srv4.conexiones[0]))
check("la segunda pide desde la secuencia siguiente", "DATA 000004" in srv4.conexiones[1],
      str(srv4.conexiones[1]))
check("sigue contando", cli4.seq.get(("CM", "HEL")) == 6, str(cli4.seq))

# 5) Un corte largo no reanuda: pide en vivo
cli4.ultimo_dato = time.time() - seedlink.RESUME_MAX_S - 10
correr(cli4)
check("tras un corte largo pide en vivo", not any(o.startswith("DATA ") for o in srv4.conexiones[2]),
      str(srv4.conexiones[2]))

# 6) El servidor ya no tiene ese paquete: se cae a pedir en vivo sin perder la conexión
srv6 = Falso({"HEL"}, n=2)
cli6 = SeedLinkClient(srv6.addr, [("CM", "HEL", "00HHZ")], lambda tr: None, timeout=3,
                      on_estado=lambda m: None)
correr(cli6)
srv6.rechaza_seq = True
v6 = []
cli6.on_trace = lambda tr: v6.append(1)
correr(cli6)
check("si rechaza la secuencia, pide en vivo y recibe", len(v6) > 0 and "DATA 000003" in srv6.conexiones[1]
      and srv6.conexiones[1].count("DATA") == 1, str(srv6.conexiones[1]))

# 7) La secuencia da la vuelta en 0xFFFFFF
check("la secuencia da la vuelta", (0xFFFFFF + 1) % seedlink.SEQ_MODULO == 0)

print("\nTodas las pruebas pasaron." if not failures else f"\nFallaron: {failures}")
sys.exit(1 if failures else 0)
