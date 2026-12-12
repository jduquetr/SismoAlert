"""Pruebas sin red de tools/probar_sgc.py (el diagnóstico del acceso al SeedLink del SGC).

Uso: python tests/prueba_acceso.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from falso_seedlink import Falso  # noqa: E402
from tools import probar_sgc  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def est(ubic, canal, estado="prueba", grupo="local", red_="CM"):
    return {"red": red_, "ubicacion": ubic, "canal": canal, "estado": estado, "grupo": grupo, "fuentes": ["sgc"]}


inventario = {"A": est("00", "HHZ"), "B": est("00", "HHZ"), "C": est("00", "HNZ"), "D": est("00", "HHZ"),
              "E": est("00", "HHZ"), "X": est("00", "HHZ", estado="excluida"),
              "L": est("00", "BHZ", grupo="lejana"), "N": est("00", "HHZ", red_="IU")}
hay = {("CM", "A", "00", "HHZ"),   # coincide
       ("CM", "B", "", "HHZ"),      # otra ubicación
       ("CM", "C", "20", "HNZ"),    # acelerógrafo con otra ubicación
       ("CM", "E", "00", "HNZ"),    # solo transmite aceleración: no se cambia de clase
       ("CM", "E", "00", "HNN"),
       ("CM", "NUEVA", "00", "HHZ"),  # no está en red.json
       ("CM", "A", "00", "HHN")}      # una horizontal no cuenta
d = probar_sgc.diagnosticar(hay, inventario)
check("coincide con red.json", d["ok"] == ["A"], str(d["ok"]))
check("propone la ubicación que transmite el servidor", d["corregir"].get("B") == ("", "HHZ"), str(d["corregir"]))
check("también para los acelerógrafos", d["corregir"].get("C") == ("20", "HNZ"), str(d["corregir"]))
check("no cambia un sismómetro por un acelerógrafo", "E" not in d["corregir"] and "E" in d["ausentes"], str(d))
check("la que no transmite queda como ausente", "D" in d["ausentes"], str(d["ausentes"]))
check("ignora las excluidas, las lejanas y otras redes",
      not {"X", "L", "N"} & set(d["ok"] + list(d["corregir"]) + d["ausentes"]), str(d))
check("lista las estaciones nuevas del servidor", d["nuevas"] == ["NUEVA"], str(d["nuevas"]))

datos = {"servidores": {"sgc": ""}, "estaciones": {k: dict(v, fuentes=[]) for k, v in inventario.items()}}
cambios = probar_sgc.aplicar(datos, "sgc.example:18000", d, {"A": {}, "B": {}})
e = datos["estaciones"]
check("aplicar escribe el servidor", datos["servidores"]["sgc"] == "sgc.example:18000")
check("aplicar corrige el canal y pone la fuente", (e["B"]["ubicacion"], e["B"]["canal"]) == ("", "HHZ")
      and "sgc" in e["B"]["fuentes"] and "sgc" in e["A"]["fuentes"], str(e["B"]))
check("no pone la fuente a la que no llegó en la medición", "sgc" not in e["C"]["fuentes"], str(e["C"]))
check("no cambia ningún estado", all(e[k]["estado"] == inventario[k]["estado"] for k in e))

# La medición contra un servidor falso en el equipo
srv = Falso({"HEL", "RUS"}, n=4)
medidas, total, rechazadas = probar_sgc.medir(srv.addr, [("CM", "HEL", "00HHZ"), ("CM", "RUS", "00HHZ"),
                                                         ("CM", "NOEXISTE", "00HHZ")], 3)
check("mide los paquetes de cada estación", {s: x["paquetes"] for s, x in medidas.items()} == {"HEL": 4, "RUS": 4},
      str(medidas))
check("cuenta los registros", total == 8, str(total))
check("anota la rechazada", [s for _, s in rechazadas] == ["NOEXISTE"], str(rechazadas))
r = probar_sgc.resumen({"A": {"retraso_s": 3.0}, "B": {"retraso_s": 9.0}, "C": {"retraso_s": 4.0}}, 600, 60)
check("el resumen dice cuáles pasan de 5 s", r["mas_lentas_que_meta"] == ["B"] and r["cumple_retraso"], str(r))
check("y el ancho de banda", r["mbit_s"] < 1 and r["cumple_ancho_de_banda"], str(r))

# tools/activar_estaciones.py: qué estaciones LISTA se activan, y en qué orden
from tools import activar_estaciones  # noqa: E402

inv = {k: dict(est("00", "HHZ" if k.startswith("v") else "HNZ"), unidades="M/S" if k.startswith("v") else "M/S**2")
       for k in ("v1", "v2", "v3", "a1", "a2", "a3")}
inv["v3"]["estado"] = "activa"
par = {"estaciones": {"v1": {"lista_para_activar": True}, "v2": {"lista_para_activar": False},
                      "v3": {"lista_para_activar": True},
                      "a1": {"lista_para_activar": True, "ruido_dia": 30.0},
                      "a2": {"lista_para_activar": True, "ruido_dia": 5.0},
                      "a3": {"lista_para_activar": True}}}
solo = activar_estaciones.elegir({"estaciones": inv}, par)
check("por omisión solo los sismómetros listos y en prueba", [s for s, _ in solo] == ["v1"], str(solo))
con = activar_estaciones.elegir({"estaciones": inv}, par, acelerografos=True, maximo=2)
check("los acelerógrafos de menos ruido primero, y no más de --max",
      [s for s, _ in con] == ["v1", "a2", "a1"], str(con))

print("\nTodas las pruebas pasaron." if not failures else f"\nFallaron: {failures}")
sys.exit(1 if failures else 0)
