"""Prueba del acceso al SeedLink del SGC: qué transmite, si coincide con red.json y cómo llega.

Para el día en que el SGC dé el acceso. Una sola corrida responde:
  1. ¿conecta el servidor y qué estaciones CM transmite? (INFO de SeedLink)
  2. ¿cada estación de red.json llega con el mismo canal y ubicación? Las que el SGC transmite
     con otro canal vertical (HNZ en lugar de HHZ, ubicación vacía en lugar de 00...) se
     proponen corregidas; sin eso no se escucharían nunca. Las que no transmite quedan aparte.
  3. ¿cómo llegan los datos? Se escucha SEGUNDOS y se mide por estación los paquetes, el retraso
     (hora de llegada menos hora del último dato) y la tasa de muestreo, y en total el ancho de
     banda, para compararlo con lo que prometió la solicitud (retraso de 5 s o menos, menos de
     1 Mbit/s para unas 180 estaciones).

No cambia nada sin --aplicar. Con --aplicar escribe en red.json la dirección del servidor, la
fuente "sgc" de las estaciones que sí llegan y los canales corregidos; no cambia estados (las
estaciones siguen en prueba hasta que tools/parametros_estaciones.py las marque listas) ni
ninguna otra cosa de red.json.

Uso:
  python tools/probar_sgc.py servidor:puerto                # diagnóstico y 90 s de medición
  python tools/probar_sgc.py servidor:puerto --aplicar
  python tools/probar_sgc.py --sin-medir                    # solo el inventario, con el servidor de red.json
"""
import argparse
import json
import os
import sys
import threading
import time
from statistics import median

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import red  # noqa: E402
from seedlink import SeedLinkClient  # noqa: E402

ACELERACION = ("HN", "EN", "BN")  # bandas de aceleración (unidades M/S**2)
VELOCIDAD = ("HH", "BH", "EH", "SH")
META_RETRASO_S = 5.0
META_MBIT = 1.0
BYTES_PAQUETE = 512 + 8


def _banda(canal):
    return canal[:2]


def diagnosticar(hay, est):
    """Compara lo que transmite el servidor con red.json.

    hay: {(red, estación, ubicación, canal)} que transmite el servidor.
    est: red.json["estaciones"].
    Devuelve {"ok": [sta], "corregir": {sta: (ubicación, canal)}, "ausentes": [sta],
              "nuevas": [sta]} para las estaciones CM que no están excluidas. "corregir" solo
    propone un canal vertical de la misma clase (velocidad con velocidad, aceleración con
    aceleración): cambiar de clase cambiaría la calibración y se decide a mano.
    """
    por_sta = {}
    for net, sta, loc, cha in hay:
        if net == "CM" and cha.endswith("Z"):
            por_sta.setdefault(sta, []).append((loc, cha))
    out = {"ok": [], "corregir": {}, "ausentes": [], "nuevas": []}
    for sta, e in sorted(est.items()):
        if e["red"] != "CM" or e["estado"] == "excluida" or e["grupo"] != "local":
            continue
        canales = por_sta.get(sta, [])
        if (e["ubicacion"], e["canal"]) in canales:
            out["ok"].append(sta)
            continue
        clase = ACELERACION if _banda(e["canal"]) in ACELERACION else VELOCIDAD
        for banda in clase:  # la mejor banda primero
            c = sorted(c for c in canales if _banda(c[1]) == banda)
            if c:
                out["corregir"][sta] = c[0]
                break
        else:
            out["ausentes"].append(sta)
    out["nuevas"] = sorted(s for s in por_sta if s not in est)
    return out


def medir(servidor, streams, segundos):
    """Escucha el servidor `segundos` segundos. Devuelve {estación: {paquetes, retraso_s, hz}} y
    el total de registros recibidos."""
    datos, total = {}, [0]
    lock = threading.Lock()

    def al_llegar(tr):
        ahora = time.time()
        with lock:
            x = datos.setdefault(tr.stats.station, {"retrasos": [], "hz": tr.stats.sampling_rate,
                                                    "canales": set()})
            x["retrasos"].append(ahora - tr.stats.endtime.timestamp)
            x["canales"].add(tr.stats.channel)
            total[0] += 1

    cliente = SeedLinkClient(servidor, streams, al_llegar, timeout=max(30, segundos),
                             on_estado=lambda m: print("  " + m))
    hilo = threading.Thread(target=lambda: _correr(cliente), daemon=True)
    hilo.start()
    hilo.join(segundos)
    try:
        cliente.sock.close()  # corta la escucha
    except OSError:
        pass
    hilo.join(5)
    out = {}
    for s, x in datos.items():
        r = sorted(x["retrasos"])
        out[s] = {"paquetes": len(r), "retraso_s": round(median(r), 1),
                  "retraso_p90_s": round(r[int(0.9 * (len(r) - 1))], 1), "hz": x["hz"],
                  "canales": sorted(x["canales"])}
    return out, total[0], cliente.rechazadas


def _correr(cliente):
    try:
        cliente.run()
    except Exception as e:  # el corte lo provoca medir() al cerrar el socket
        if cliente.aceptadas:
            return
        print(f"  la conexión falló: {e}")


def resumen(medidas, total, segundos):
    """Cifras para comparar con la solicitud al SGC."""
    retrasos = [x["retraso_s"] for x in medidas.values()]
    mbit = total * BYTES_PAQUETE * 8 / max(segundos, 1) / 1e6
    return {"estaciones_con_datos": len(medidas),
            "retraso_mediana_s": round(median(retrasos), 1) if retrasos else None,
            "retraso_max_s": max(retrasos) if retrasos else None,
            "mas_lentas_que_meta": sorted(s for s, x in medidas.items() if x["retraso_s"] > META_RETRASO_S),
            "mbit_s": round(mbit, 3), "cumple_retraso": bool(retrasos) and median(retrasos) <= META_RETRASO_S,
            "cumple_ancho_de_banda": mbit < META_MBIT}


def aplicar(datos, servidor, diag, medidas):
    """Anota en red.json el servidor, la fuente y los canales corregidos. Devuelve los cambios."""
    est = datos["estaciones"]
    cambios = []
    if datos["servidores"].get("sgc") != servidor:
        cambios.append(f"servidores.sgc = {servidor}")
        datos["servidores"]["sgc"] = servidor
    for sta, (loc, cha) in diag["corregir"].items():
        e = est[sta]
        cambios.append(f"{sta}: {e['ubicacion']}.{e['canal']} -> {loc}.{cha}")
        e["ubicacion"], e["canal"] = loc, cha
    for sta in diag["ok"] + list(diag["corregir"]):
        if medidas is not None and sta not in medidas:
            continue  # solo la que de verdad llegó
        if "sgc" not in est[sta]["fuentes"]:
            est[sta]["fuentes"].append("sgc")
            cambios.append(f"{sta}: fuente sgc")
    datos["actualizado"] = time.strftime("%Y-%m-%d")
    return cambios


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("servidor", nargs="?", help="host:puerto (por omisión, el de red.json)")
    ap.add_argument("--segundos", type=int, default=90)
    ap.add_argument("--sin-medir", action="store_true", help="solo el inventario del servidor")
    ap.add_argument("--aplicar", action="store_true", help="escribir en red.json")
    ap.add_argument("--salida", default=os.path.join(os.path.dirname(__file__), "..", "datos", "prueba_sgc.json"))
    a = ap.parse_args()
    datos = red.cargar()
    servidor = a.servidor or datos["servidores"].get("sgc")
    if not servidor:
        sys.exit("No hay dirección del servidor del SGC: pásela como argumento o escríbala en red.json")
    from tools.inventario_red import transmitidas
    print(f"Preguntando a {servidor} qué transmite...")
    hay = transmitidas(servidor, {"CM"})
    if not hay:
        sys.exit("El servidor no devolvió ninguna estación CM (¿dirección, VPN o permiso?)")
    est = datos["estaciones"]
    d = diagnosticar(hay, est)
    n = len({s for n_, s, *_ in hay if n_ == "CM"})
    print(f"El servidor transmite {n} estaciones CM. De las {len(d['ok']) + len(d['corregir']) + len(d['ausentes'])} "
          f"de red.json: {len(d['ok'])} coinciden, {len(d['corregir'])} con otro canal, "
          f"{len(d['ausentes'])} no las transmite. {len(d['nuevas'])} más no están en red.json "
          f"(tools/inventario_red.py --nuevas las agrega).")
    for sta, (loc, cha) in d["corregir"].items():
        print(f"  ~ {sta}: red.json dice {est[sta]['ubicacion']}.{est[sta]['canal']}, el servidor {loc}.{cha}")
    if d["ausentes"]:
        print("  no transmitidas: " + ", ".join(d["ausentes"]))
    medidas = None
    informe = {"servidor": servidor, "diagnostico": d, "hora": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if not a.sin_medir:
        streams = [(est[s]["red"], s, (est[s]["ubicacion"] if s not in d["corregir"] else d["corregir"][s][0])
                    + (est[s]["canal"] if s not in d["corregir"] else d["corregir"][s][1]))
                   for s in d["ok"] + list(d["corregir"])]
        print(f"Escuchando {len(streams)} estaciones durante {a.segundos} s...")
        medidas, total, rechazadas = medir(servidor, streams, a.segundos)
        r = resumen(medidas, total, a.segundos)
        informe.update(medidas=medidas, resumen=r, rechazadas=sorted(s for _, s in rechazadas))
        print(f"Llegaron datos de {r['estaciones_con_datos']} de {len(streams)} estaciones. "
              f"Retraso: mediana {r['retraso_mediana_s']} s, máximo {r['retraso_max_s']} s "
              f"(meta {META_RETRASO_S:g} s: {'cumple' if r['cumple_retraso'] else 'NO cumple'}). "
              f"Ancho de banda {r['mbit_s']} Mbit/s "
              f"(meta < {META_MBIT:g}: {'cumple' if r['cumple_ancho_de_banda'] else 'NO cumple'}).")
        if r["mas_lentas_que_meta"]:
            print("  más lentas que la meta: " + ", ".join(r["mas_lentas_que_meta"]))
        if rechazadas:
            print("  el servidor rechazó: " + ", ".join(s for _, s in sorted(rechazadas)))
        mudas = sorted(set(s for _, s, _ in streams) - set(medidas) - {s for _, s in rechazadas})
        if mudas:
            print("  aceptadas pero sin datos en la ventana: " + ", ".join(mudas))
    os.makedirs(os.path.dirname(a.salida), exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        json.dump(informe, f, ensure_ascii=False, indent=1)
    print(f"Informe en {os.path.normpath(a.salida)}")
    if a.aplicar:
        cambios = aplicar(datos, servidor, d, medidas)
        with open(red.ARCHIVO, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"red.json actualizado ({len(cambios)} cambios). Las estaciones siguen en prueba.")
    else:
        print("Sin cambios en red.json (use --aplicar).")


if __name__ == "__main__":
    main()
