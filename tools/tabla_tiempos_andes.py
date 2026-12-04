"""Tablas de tiempos de viaje de la P y la S con un modelo regional de los Andes de Colombia.

El modelo es el 1D que usa el Servicio Geológico Colombiano para localizar (Ojeda y Havskov,
2001, J. Seismology 5: 575-593; capas tomadas de la tabla 5 de Riaño et al., 2017, Ingeniería e
Investigación 37(2): 42-51), calculado con tiempos de P de la sismicidad local del centro y
sur de Colombia:

    techo (km)   0     4     25    32    40    100   200
    Vp (km/s)    4,8   6,6   7,0   8,0   8,1   8,2   8,3        Vp/Vs = 1,78

El Moho queda a 32 km. Por debajo de 210 km, donde IASP91 ya vale 8,3 km/s, sigue IASP91.
Frente a IASP91 (corteza de 5,8 y 6,5 km/s, Moho a 35 km) las ondas llegan antes a distancias
regionales: la P unos 1,5 s y la S de 2 a 5 s entre 200 y 1.000 km.

Solo lo usa la simulación (modelo/ondas.py y static/simulacion.html). La alerta en vivo sigue
con IASP91 (tiempos_p.json, tiempos_s.json, static/tiempos.js), que no se tocan.

Escribe tiempos_p_andes.json, tiempos_s_andes.json y static/tiempos-andes.js, con el mismo
formato y la misma malla que tools/tabla_tiempos.py.

Uso: python tools/tabla_tiempos_andes.py
"""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import obspy.taup
from obspy.taup import TauPyModel
from obspy.taup.taup_create import build_taup_model

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tabla_tiempos as base  # noqa: E402

NOMBRE = "andes_sgc"
CAPAS = [(0, 4.8), (4, 6.6), (25, 7.0), (32, 8.0), (40, 8.1), (100, 8.2), (200, 8.3)]  # techo km, Vp
MOHO_KM = 32
VP_VS = 1.78
EMPALME_KM = 210.0   # desde aquí, IASP91


def archivo_nd(carpeta):
    """El modelo en el formato .nd de TauP: las capas del SGC y, debajo, IASP91."""
    tvel = Path(obspy.taup.__file__).parent / "data" / "iasp91.tvel"
    iasp = [tuple(map(float, l.split()[:4])) for l in tvel.read_text().splitlines()[2:] if l.strip()]
    out = []
    techos = [c[0] for c in CAPAS] + [EMPALME_KM]
    for (z0, vp), z1 in zip(CAPAS, techos[1:]):
        rho = 2.6 if vp < 6 else 2.9 if vp < 7.5 else 3.3   # no cambia los tiempos
        if z0 == MOHO_KM:
            out.append("mantle")
        out += [f"{z:.1f} {vp:.4f} {vp / VP_VS:.4f} {rho}" for z in (z0, z1)]
    previa = None
    for z, vp, vs, rho in iasp:
        if z < EMPALME_KM:
            continue
        if previa and z == previa[0]:
            if previa[1] > 0 and vs == 0:
                out.append("outer-core")
            if previa[1] == 0 and vs > 0:
                out.append("inner-core")
        out.append(f"{z:.1f} {vp:.4f} {vs:.4f} {rho:.4f}")
        previa = (z, vs)
    ruta = Path(carpeta) / f"{NOMBRE}.nd"
    ruta.write_text("\n".join(out) + "\n", encoding="utf-8")
    return ruta


def modelo():
    carpeta = tempfile.mkdtemp()
    build_taup_model(str(archivo_nd(carpeta)), output_folder=carpeta, verbose=False)
    return TauPyModel(str(Path(carpeta) / f"{NOMBRE}.npz"))


def tabla(model, fases):
    """Como tabla_tiempos.tabla, pero tolera los puntos sin rayo y los rellena interpolando en
    distancia. Pasa con la S entre 1.100 y 1.300 km para focos de 110 a 240 km: en el empalme
    con IASP91 (210 km) la velocidad de la S baja un poco y deja una zona de sombra. En la
    Tierra esa zona la llena la onda difractada; aquí, las distancias vecinas."""
    t = np.full((len(base.DEPTH_KM), len(base.DIST_KM)), np.nan)
    for i, z in enumerate(base.DEPTH_KM):
        for j, d in enumerate(base.DIST_KM):
            arr = model.get_travel_times(source_depth_in_km=float(z),
                                         distance_in_degree=d / base.KM_PER_DEG, phase_list=fases)
            if arr:
                t[i, j] = min(a.time for a in arr)
        hueco = np.isnan(t[i])
        if hueco.any():
            t[i, hueco] = np.interp(base.DIST_KM[hueco], base.DIST_KM[~hueco], t[i, ~hueco])
        print(f"  {fases[0]}: profundidad {z} km lista" + (f" ({hueco.sum()} puntos interpolados)" if hueco.any() else ""))
    return t


def main():
    m = modelo()
    capas = {"techo_km": [c[0] for c in CAPAS], "vp_km_s": [c[1] for c in CAPAS], "vp_vs": VP_VS,
             "moho_km": MOHO_KM, "empalme_iasp91_km": EMPALME_KM,
             "fuente": "Ojeda y Havskov (2001); modelo 1D del SGC en Riaño et al. (2017), tabla 5"}
    tablas = {}
    for fase, lista in base.FASES.items():
        t = tablas[fase] = tabla(m, lista)
        out = {"modelo": NOMBRE, "capas": capas, "fase": fase.upper(),
               "distancias_km": base.DIST_KM.tolist(), "profundidades_km": base.DEPTH_KM.tolist(),
               "tiempos_s": np.round(t, 2).tolist()}
        ruta = base.ROOT / f"tiempos_{fase}_andes.json"
        ruta.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
        print(f"-> {ruta}")
    filas = [list(base.DEPTH_KM).index(z) for z in base.PAGINA_PROF]
    cols = slice(None, None, base.PAGINA_DIST_PASO)
    pagina = {"modelo": NOMBRE, "capas": capas, "distancias_km": base.DIST_KM[cols].tolist(),
              "profundidades_km": base.PAGINA_PROF,
              **{fase: np.round(t[filas][:, cols], 1).tolist() for fase, t in tablas.items()}}
    js = ("// Generado por tools/tabla_tiempos_andes.py: tiempos de viaje de la primera P y S (s) con el\n"
          "// modelo 1D del SGC para los Andes de Colombia, por profundidad (filas) y distancia\n"
          "// epicentral (columnas). Solo para la simulación. No editar a mano.\n"
          f"const TIEMPOS_ANDES = {json.dumps(pagina, separators=(',', ':'))};\n")
    (base.ROOT / "static" / "tiempos-andes.js").write_text(js, encoding="utf-8")
    print(f"-> {base.ROOT / 'static' / 'tiempos-andes.js'}")


if __name__ == "__main__":
    main()
