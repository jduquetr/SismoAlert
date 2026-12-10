"""Pruebas rápidas sin red, para la revisión automática de GitHub (y para correr a mano).

Uso: python tests/prueba_rapida.py
Cubre lo que más fácil se rompe al cambiar el código: el modelo de tiempos de viaje, el
descarte de artefactos de la señal, el emparejamiento con catálogos y el guardado.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from obspy import UTCDateTime as T  # noqa: E402

import config  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402
import traveltime  # noqa: E402
from detector import simultaneous_artifact  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FALLA ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# Tiempos de viaje: M4.3 de Istmina (27-sep), observados HEL +35 s, RUS +62 s, OCA +77 s. Los
# disparos STA/LTA llegan ~3 s tarde frente a IASP91 (registro de la VM): se admite de -1 a +7 s
for sta, dist, obs in (("HEL", 232, 35.0), ("RUS", 431, 62.0), ("OCA", 562, 77.0)):
    tp = traveltime.p_time(dist, 43)
    check(f"P a {sta} cerca de lo observado", -1 <= obs - tp <= 7, f"esperada {tp:.1f} s, observada {obs} s")
check("S llega después de P", traveltime.s_time(235, 43) > traveltime.p_time(235, 43))
# Sismo del nido de Bucaramanga (150 km): la P tarda ~20 s en subir al epicentro (el modelo de
# dos capas de antes daba 5 s)
check("P de un sismo profundo depende de la profundidad", 19 <= traveltime.p_time(0, 150) <= 21,
      f"{traveltime.p_time(0, 150):.1f} s")
check("tiempos más allá de la tabla crecen", traveltime.p_time(5000, 10) > traveltime.p_time(4000, 10))

# Artefacto: 9 estaciones en 11 s, de Providencia a Ecuador (detección del 29-sep 13:07)
t0 = T("2026-09-29T13:07:47")
art = {"stations": {s: {"onset": str(t0 + i), "ratio": 20.0}
                    for i, s in enumerate(["SMAR", "ARGC", "OCA", "PRV", "URI", "TUM", "OTAV", "CRJC", "RUS"])}}
check("señal simultánea se descarta", simultaneous_artifact(art) is not None)

# Sismo real: estaciones que se suman según la distancia (M3.8 del 25-sep 03:57)
t0 = T("2026-09-25T03:57:46")
real = {"stations": {s: {"onset": str(t0 + dt), "ratio": 20.0}
                     for s, dt in (("HEL", 0), ("RUS", 13), ("TUM", 18), ("OCA", 41), ("CRJC", 77), ("URI", 89))}}
check("sismo real no se descarta", simultaneous_artifact(real) is None)

# Emparejamiento: un M2.0 lejano y minutos antes no explica la detección de la noche del 28-sep
noche = {"first_onset": T("2026-09-28T03:55:02"), "stations": {
    "RUS": {"onset": "2026-09-28T03:55:02.318Z", "ratio": 9.2},
    "HEL": {"onset": "2026-09-28T03:55:25.048Z", "ratio": 10.2},
    "CRJC": {"onset": "2026-09-28T03:55:42.348Z", "ratio": 15.0}}}
m2 = dict(id="x", time=T("2026-09-28T03:52:33"), lat=3.85, lon=-75.64, depth=19.0, mag=2.0)
check("M2.0 lejano no se empareja", server.arrival_misfit(noche, m2) is None)

ist = {"first_onset": T("2026-09-27T21:57:36"), "stations": {
    "TUM": {"onset": "2026-09-27T21:57:36.3Z", "ratio": 8.5},   # ruido antes del sismo
    "HEL": {"onset": "2026-09-27T21:58:25.998Z", "ratio": 29.6},
    "RUS": {"onset": "2026-09-27T21:58:53.018Z", "ratio": 27.9}}}
m43 = dict(id="SGC2026tbmajr", time=T("2026-09-27T21:57:51"), lat=4.4648, lon=-76.6990, depth=43.0, mag=4.3)
check("Istmina se empareja pese al ruido previo", server.arrival_misfit(ist, m43) is not None)

# Guardado: escribir, recargar y volver a escribir (el error del 29-sep)
with tempfile.TemporaryDirectory() as tmp:
    store.DATA = Path(tmp)
    store.GEOJSON = Path(tmp) / "sismos-detectados.geojson"
    store._records = None
    det = dict(ist, id="DET-PRUEBA", detected_at=T("2026-09-27T21:58:38"), level="alta",
               catalog={"SGC": dict(m43, place="Istmina", status="manual", priority="informativa")})
    store.save(det)
    again = store.load_recent()
    store.save(dict(again[0], level="media"))
    fc = json.loads(store.GEOJSON.read_text(encoding="utf-8"))
    check("guardar, recargar y volver a guardar", fc["metadata"]["count"] == 1 and fc["features"][0]["geometry"])

check("config.USE_SGC existe", isinstance(config.USE_SGC, bool))

# Intensidad en Medellín: corrección calibrada en HEL (intensidad_medellin.json), distinta para
# sismos someros e intermedios, y más baja que AWW12 sin corregir para el M4,6 de Bello de 2024
# (AWW12 daba 4,7; HEL midió 2,4)
import intensidad  # noqa: E402
import prevision  # noqa: E402

check("hay corrección de intensidad para Medellín", intensidad.CORRECCION_MEDELLIN is not None)
bello = intensidad.mmi_medellin(4.6, 24, 18)[0]
check("la corrección baja el sismo de Bello", bello < intensidad.mmi_aww12(4.6, 24), f"{bello:.1f}")
check("la corrección depende de la profundidad",
      intensidad.mmi_medellin(5.5, 300, 150)[0] != intensidad.mmi_medellin(5.5, 300, 20)[0])
check("la incertidumbre de la magnitud solo agranda la sigma",
      intensidad.mmi_medellin(5, 200, 30, 0.4)[0] == intensidad.mmi_medellin(5, 200, 30)[0]
      and intensidad.mmi_medellin(5, 200, 30, 0.4)[1] > intensidad.mmi_medellin(5, 200, 30)[1])
check("HEL en la evaluación no lleva el término de sitio de la ciudad",
      intensidad.mmi_sitio(config.LOCAL_STATION, 5, 200, 30)[0]
      == intensidad.mmi_medellin(5, 200, 30)[0] - config.INTENSIDAD_SITIO_MEDELLIN)


# Umbral por fuente: la magnitud alerta con su probabilidad calibrada; PLUM no se rebaja
class _Loc:
    lat, lon, depth = 6.8, -73.1, 150  # nido de Bucaramanga


ahora = T("2026-11-12T00:01:00")
picks = {"RUS": {"onset": T("2026-11-12T00:00:00"), "amps": {}}}
r = (prevision._km_a_medellin(_Loc.lat, _Loc.lon) ** 2 + _Loc.depth ** 2) ** 0.5
m_lim = next(m / 10 for m in range(30, 80) if intensidad.prob_excedencia(
    *intensidad.mmi_medellin(m / 10, r, _Loc.depth, 0.3), config.ALERTA_MMI)
    >= config.ALERTA_PROB_MAGNITUD)
mag = {"valor": m_lim, "incertidumbre": 0.3, "estaciones": {"RUS": m_lim}, "n": 1}
check("la magnitud alerta al llegar a ALERTA_PROB_MAGNITUD",
      prevision.medellin(picks, _Loc, mag, ahora)["alerta"], f"M{m_lim}")
mag["valor"] = mag["estaciones"]["RUS"] = round(m_lim - 0.3, 1)
check("y no por debajo", not prevision.medellin(picks, _Loc, mag, ahora)["alerta"])
check("PLUM mantiene ALERTA_PROB", prevision.prob_minima("plum-HEL") == config.ALERTA_PROB)


# Nube de epicentros (apagada en config, se prueba el cálculo): dos nodos, la media queda entre
# los dos y la sigma crece
class _Malla:
    import numpy as _np
    lat, lon, depth = _np.array([6.25, 6.8]), _np.array([-75.0, -73.1]), _np.array([30.0, 150.0])


class _Nube:
    malla, idx, w = _Malla, [0, 1], [0.5, 0.5]


mmi_n, sig_n = prevision._nube(_Nube, [5.0, 5.0], 0.0, 0.3)
a0 = intensidad.mmi_medellin(5.0, (prevision._km_a_medellin(6.25, -75.0) ** 2 + 900) ** 0.5, 30, 0.3)
check("la nube de epicentros agranda la sigma", sig_n > a0[1], f"{sig_n:.2f}")

# Intensidad observada en la red del SGC (observada.py): de dónde sale el origen, qué estaciones
# se piden y qué cuenta como registrado sobre el ruido
import json as _json  # noqa: E402

import observada  # noqa: E402

det = {"ubicacion": {"lat": 5.4, "lon": -76.3, "depth": 100, "origin": "2026-12-01T15:27:15"},
       "catalog": {"EMSC": {"id": "e", "time": T("2026-12-01T15:27:17"), "lat": 5.3, "lon": -76.2, "depth": 110}}}
check("observada: el catálogo manda sobre el ubicador", observada.referencia(det)["fuente"] == "EMSC")
det["catalog"]["USGS"] = {"id": "u", "time": T("2026-12-01T15:27:16"), "lat": 5.35, "lon": -76.31, "depth": 111}
check("observada: USGS antes que EMSC", observada.referencia(det)["fuente"] == "USGS")
check("observada: sin catálogo, el ubicador",
      observada.referencia({"ubicacion": det["ubicacion"]})["fuente"] == "red")
check("observada: sin ubicación no se mide", observada.referencia({"stations": {}}) is None)
ref = observada.referencia(det)
sitios = observada.estaciones(ref, max_km=200)
kms = [v["km"] for v in sitios.values()]
check("observada: solo CM del SGC, cerca y en orden", sitios and kms == sorted(kms) and max(kms) <= 200
      and all(v["red"] == "CM" and "sgc" in v["fuentes"] for v in sitios.values()), f"{len(sitios)}")
check("observada: la P llega más tarde a las lejanas",
      sitios[min(sitios, key=lambda s: sitios[s]["km"])]["tp"] < sitios[max(sitios, key=lambda s: sitios[s]["km"])]["tp"])


def _medida(mmi, pgv, ruido_pgv):
    return {"mmi": mmi, "pga_cms2": pgv * 30, "pgv_cms": pgv, "ruido_mmi": 1.0,
            "ruido_pga_cms2": ruido_pgv * 30, "ruido_pgv_cms": ruido_pgv, "saturada": False}


sit = {"QUBC": dict(km=50, lat=5.7, lon=-76.6), "HEL": dict(km=128, lat=6.19, lon=-75.53),
       "MED2": dict(km=130, lat=6.25, lon=-75.57), "LEJ": dict(km=290, lat=3.0, lon=-76.5)}
med = {"QUBC": _medida(2.7, 0.18, 0.0003), "HEL": _medida(1.0, 0.0049, 0.00003),
       "MED2": _medida(3.5, 0.02, 0.01), "LEJ": _medida(1.0, 0.001, 0.0)}
r = observada.resumen(med, sit, ref, {"MEDEC"})
check("observada: lo que no sobresale del ruido no cuenta", not r["estaciones"]["MED2"]["sobre_ruido"]
      and r["sobre_ruido"] == 2 and r["maximo"]["estacion"] == "QUBC", f"{r['sobre_ruido']}")
check("observada: sin ruido medido no se juzga", not r["estaciones"]["LEJ"]["sobre_ruido"])
check("observada: Valle de Aburrá con las de cerca de Medellín",
      r["valle_aburra"]["estacion"] == "HEL" and r["valle_aburra"]["estaciones"] == 1)
check("observada: el resumen se puede enviar como JSON",
      "Infinity" not in _json.dumps(r, default=server.to_json) and r["sin_datos"] == ["MEDEC"])
check("observada: línea del registro", "Valle de Aburrá MMI 1.0 (HEL), prevista 3.2"
      in observada.texto("DET", r, {"mmi": 3.2}))

# Contención: un navegador que no lee a tiempo se desconecta (antes seguía recibiendo pings sin
# enterarse de que ya no le llegaban las detecciones) y la página no espera al disco
hub = server.Hub()
lento, normal = hub.subscribe(), hub.subscribe()
for i in range(101):
    hub.publish("log", {"i": i})
    normal.get_nowait()
check("contención: el cliente lento sale de la lista", lento not in hub.clients and normal in hub.clients)
check("contención: el cliente lento recibe la marca de cierre", lento.get_nowait() is None)
orden = []
cliente = hub.subscribe()
_save = store.save
store.save = lambda det: orden.append("disco" if cliente.qsize() else "disco antes de publicar")
try:
    hub.upsert_detection({"id": "PRUEBA-ORDEN"}, "detection")
finally:
    store.save = _save
check("contención: se publica antes de escribir en disco", orden == ["disco"], str(orden))

# Pruebas simuladas: apagadas por defecto, marcadas en el registro y fuera de la evaluación
import decisiones  # noqa: E402
from evaluacion.evaluar import leer_decisiones  # noqa: E402
check("pruebas: POST /test apagado por defecto", config.PERMITIR_PRUEBAS is False
      or __import__("os").environ.get("SISMOALERT_PRUEBAS") == "1")
with tempfile.TemporaryDirectory() as tmp:
    reg = Path(tmp) / "decisiones.jsonl"
    decisiones.registrar({"id": "X1", "test": True}, "nueva", archivo=reg)
    decisiones.registrar({"id": "DET20261201152740"}, "nueva", archivo=reg)
    lineas = [json.loads(x) for x in reg.read_text(encoding="utf-8").splitlines()]
    check("pruebas: la detección simulada queda marcada", [x["prueba"] for x in lineas] == [True, False])
    check("pruebas: la evaluación no la lee", [d["id"] for d in leer_decisiones([reg])] == ["DET20261201152740"])

# Usuarios: perfiles, puerta y decisión en sombra por acción (usuarios.py)
import usuarios  # noqa: E402
check("usuarios: los perfiles de ejemplo son válidos y virtuales",
      len(usuarios.PERFILES) >= 4 and all(p.get("virtual") for p in usuarios.PERFILES))
check("usuarios: un perfil inválido se detecta",
      usuarios.validar({"id": "x", "nombre": "x", "sitio": {"lat": 6, "lon": -75},
                        "acciones": [{"id": "a", "medida": "pgd", "umbral": 0, "t_accion_s": 1,
                                      "nivel": "ya", "c_l": 2}]}) != [])
check("usuarios: 40 cm/s² equivalen a MMI 4,3 (Worden 2012)",
      any(abs(a["umbral_mmi"] - 4.33) < 0.05 for p in usuarios.PERFILES for a in p["acciones"]
          if a["medida"] == "pga" and a["umbral"] == 40))

eafit = next(p for p in usuarios.PERFILES if p["id"] == "eafit")


class _Loc:  # ubicación del ubicador: Bagadó, M4,6 del 1-dic
    lat, lon, depth, origin, malla = 5.35, -76.31, 112, T("2026-12-01T15:27:16"), None


sola_hel = {"stations": {"HEL": {"onset": "x", "ratio": 20.0}},
            "ubicacion": {"incertidumbre_km": 450}}
bien = {"stations": {"HEL": {"onset": "x", "ratio": 20.0}, "RUS": {"onset": "x", "ratio": 12.0},
                     "OCA": {"onset": "x", "ratio": 9.0}}, "ubicacion": {"incertidumbre_km": 40}}
g1, g2 = usuarios.puerta(sola_hel, _Loc), usuarios.puerta(bien, _Loc)
check("usuarios: con HEL sola y 450 km de incertidumbre no hay puerta", not g1["ok"] and len(g1["motivos"]) == 2)
check("usuarios: dos estaciones independientes y 40 km abren la puerta", g2["ok"], g2["motivos"])
check("usuarios: un sismo ubicado lejos cierra la puerta",
      not usuarios.puerta(dict(bien, ubicacion_lejana={"lat": -10}), _Loc)["ok"])

mag = {"valor": 7.0, "incertidumbre": 0.2}
ahora = _Loc.origin + 20
u1 = usuarios.evaluar({}, _Loc, mag, ahora, sola_hel, perfiles=[eafit])["eafit"]["acciones"]
u2 = usuarios.evaluar({}, _Loc, mag, ahora, bien, perfiles=[eafit])["eafit"]["acciones"]
check("usuarios: sin puerta, una acción de nivel actuar baja a preparar con motivo",
      u1["laboratorios"]["estado"] == "preparar" and "puerta" in (u1["laboratorios"]["motivo"] or ""),
      str(u1["laboratorios"]))
check("usuarios: con puerta, actúa", u2["laboratorios"]["estado"] == "actuar", str(u2["laboratorios"]))
check("usuarios: la doble llave solo arma", u2["ascensores"]["estado"] == "armada", str(u2["ascensores"]))
check("usuarios: el margen descuenta lo que tarda la acción",
      u2["centro-datos"]["margen_util_s"] == round(u2["centro-datos"]["margen_s"] - 5, 1))
antes_u = usuarios.evaluar({}, _Loc, mag, ahora, bien, perfiles=[eafit])
tarde = usuarios.evaluar({}, _Loc, mag, _Loc.origin + 60, bien, previo=antes_u, perfiles=[eafit])["eafit"]["acciones"]
check("usuarios: después de la S la acción queda marcada como tardía", tarde["megafonia"]["tarde"])
check("usuarios: se conserva el margen del momento en que se decidió",
      tarde["megafonia"]["margen_desde"]["actuar"] == u2["megafonia"]["margen_util_s"] > 0
      and tarde["megafonia"]["margen_util_s"] < 0, str(tarde["megafonia"]))
sin_acotar = usuarios.evaluar({}, _Loc, mag, ahora, dict(bien, ubicacion={"incertidumbre_km": 716}),
                              perfiles=[eafit])["eafit"]["acciones"]["registro"]
check("usuarios: sin ubicación acotada no hay margen (no un margen falso)",
      sin_acotar["margen_s"] is None and not sin_acotar["tarde"], str(sin_acotar))
chico = usuarios.evaluar({}, _Loc, {"valor": 3.0, "incertidumbre": 0.2}, ahora, bien, perfiles=[eafit])
check("usuarios: un sismo pequeño lejano no guarda nada", chico == {}, str(chico))
plum = usuarios.evaluar({"HEL": {"onset": ahora, "amps": {"mmi": 4.6}}}, None, None, ahora,
                        sola_hel, perfiles=[eafit])["eafit"]["acciones"]
check("usuarios: lo que mide HEL basta para preparar, no para actuar con una sola estación",
      plum["laboratorios-preaviso"]["estado"] == "preparar" and plum["laboratorios"]["estado"] == "preparar")
d = {"usuarios": usuarios.evaluar({}, _Loc, mag, ahora, bien, perfiles=[eafit])}
usuarios.cancelar(d)
check("usuarios: una detección descartada cancela las acciones",
      d["usuarios"]["eafit"]["acciones"]["laboratorios"]["estado"] == "cancelada"
      and "actuar" in d["usuarios"]["eafit"]["acciones"]["laboratorios"]["desde"])

# Márgenes: los de la tabla de límites físicos del dictamen del consejo (9 y 10-dic) para
# Medellín con L=16,5 s en todas: Bagadó −3, con el SGC +16, en sitio +14-15; el Nido es la
# única fuente que la red actual puede avisar con dos estaciones
m = {x["id"]: x for x in usuarios.margenes({"lat": 6.2476, "lon": -75.5658})}
check("márgenes: losa tipo Bagadó hoy ≈ −3 s", -5 <= m["losa-bagado"]["red_actual"]["preparar"] <= -1,
      m["losa-bagado"]["red_actual"])
check("márgenes: losa tipo Bagadó con el SGC a 5 s ≈ +16 s", 14 <= m["losa-bagado"]["sgc_5s"] <= 18)
check("márgenes: losa tipo Bagadó en sitio ≈ +14 s", 12 <= m["losa-bagado"]["en_sitio"] <= 17)
check("márgenes: el Nido se puede avisar hoy con dos estaciones",
      m["nido"]["red_actual"]["actuar"] > 15 and m["nido"]["red_actual"]["segunda_independiente"] in ("RUS", "OCA"))
check("márgenes: la losa no, con dos estaciones", m["losa-bagado"]["red_actual"]["actuar"] < 0)
check("márgenes: Romeral cercano no tiene aviso con ninguna red", m["romeral-cercano"]["sgc_5s"] < 0)
check("márgenes: con menos retraso medido, más margen",
      usuarios.margenes({"lat": 6.2476, "lon": -75.5658}, {"HEL": 6.0})[2]["red_actual"]["preparar"]
      > m["losa-bagado"]["red_actual"]["preparar"] + 9)

check("salud: sin estaciones el servicio está ciego", usuarios.salud([], {}, 11)["estado"] == "ciego")
check("salud: sin HEL está degradado",
      usuarios.salud(["RUS", "OCA", "ARGC", "SMAR"], {}, 11)["estado"] == "degradado")
check("salud: con todo, operativo",
      usuarios.salud(["HEL", "RUS", "OCA", "ARGC"], {"HEL": 16.0}, 11)["estado"] == "operativo")
server.hub.detections["DETX"] = {"id": "DETX", "first_onset": T("2026-12-01T15:27:20"), "stations": {"HEL": {}},
                                  "usuarios": d["usuarios"], "catalog": {"USGS": {"mag": 4.6, "place": "Bagadó"}}}
ev = _json.loads(_json.dumps(server.estado_usuarios(), default=server.to_json))
server.hub.detections.pop("DETX")
check("visor: el estado se envía como JSON, con márgenes por perfil y la decisión de cada detección",
      set(ev["margenes"]) == {p["id"] for p in usuarios.PERFILES} and ev["sombra"]
      and ev["detecciones"][0]["usuarios"]["eafit"] and "cal" not in ev["perfiles"][0])
check("visor: la sección de usuarios está en la página principal",
      'id="usuarios"' in (Path(server.STATIC) / "index.html").read_text(encoding="utf-8"))
check("decisiones: el registro lleva la decisión por usuario",
      "usuarios" in decisiones.linea(d | {"id": "X"}, "nueva", T()))

print()
if failures:
    print(f"{len(failures)} prueba(s) fallaron: {', '.join(failures)}")
    sys.exit(1)
print("Todas las pruebas pasaron")
