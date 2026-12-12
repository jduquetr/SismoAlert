"""Pasa de "prueba" a "activa" las estaciones que tools/parametros_estaciones.py marcó LISTA.

Con la red completa del SGC no se activan las ~170 estaciones de golpe: se activan en tandas,
las que ya demostraron que no dan problemas. Por omisión solo muestra qué haría.

  - Los sismómetros (unidades M/S) pasan si están LISTA.
  - Los acelerógrafos urbanos (M/S**2) solo con --acelerografos, y se activan de a pocos
    (--max, por omisión 10), las de menos ruido primero: su ruido coincide entre vecinos y es
    lo que arma las detecciones falsas (RED.md, "El ruido con la red completa").
  - Nunca toca una estación que no esté en "prueba" ni una que no esté LISTA.

Uso:
  python tools/activar_estaciones.py                       # qué pasaría
  python tools/activar_estaciones.py --aplicar             # activa los sismómetros LISTA
  python tools/activar_estaciones.py --acelerografos --max 5 --aplicar
Después hay que reiniciar el servicio.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import red  # noqa: E402


def elegir(datos, parametros, acelerografos=False, maximo=10):
    """Estaciones que se activarían: [(estación, ruido_dia o None)], en el orden en que se activan."""
    est = datos["estaciones"]
    listas = [(s, x) for s, x in parametros["estaciones"].items()
              if x.get("lista_para_activar") and s in est and est[s]["estado"] == "prueba"
              and est[s]["grupo"] == "local"]
    vel = sorted((s, x.get("ruido_dia")) for s, x in listas if est[s].get("unidades") != "M/S**2")
    if not acelerografos:
        return vel
    acel = sorted(((s, x.get("ruido_dia")) for s, x in listas if est[s].get("unidades") == "M/S**2"),
                  key=lambda t: (t[1] if t[1] is not None else float("inf"), t[0]))
    return vel + acel[:maximo]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acelerografos", action="store_true")
    ap.add_argument("--max", type=int, default=10, help="acelerógrafos por tanda")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--parametros", default=str(red.PARAMETROS[0]))
    a = ap.parse_args()
    if not os.path.exists(a.parametros):
        sys.exit(f"No existe {a.parametros}: corra primero tools/parametros_estaciones.py")
    with open(a.parametros, encoding="utf-8") as f:
        parametros = json.load(f)
    datos = red.cargar()
    quedan = elegir(datos, parametros, a.acelerografos, a.max)
    if not quedan:
        print("Ninguna estación en prueba está LISTA (o ya se activaron).")
        return
    for s, ruido in quedan:
        tipo = "acelerógrafo" if datos["estaciones"][s].get("unidades") == "M/S**2" else "sismómetro"
        print(f"{'activa' if a.aplicar else 'activaría'} {s} ({tipo}"
              f"{', ruido %.1f/día' % ruido if ruido is not None else ''})")
        if a.aplicar:
            datos["estaciones"][s]["estado"] = "activa"
    if a.aplicar:
        datos["actualizado"] = time.strftime("%Y-%m-%d")
        with open(red.ARCHIVO, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"{len(quedan)} estaciones activadas en {red.ARCHIVO}. Reinicie el servicio.")


if __name__ == "__main__":
    main()
