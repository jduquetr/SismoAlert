# La red de estaciones: de las de EarthScope a las ~180 del SGC

Hasta diciembre de 2026 las estaciones estaban escritas a mano en `config.py`. Ahora salen de
un inventario, para que pasar de las estaciones que transmite EarthScope a la red completa del
Servicio Geológico Colombiano sea un cambio de configuración y no de código.

## Archivos

| Archivo | Qué es | Quién lo escribe |
|---|---|---|
| `red.json` | Inventario: cada estación con su red, canal, ubicación, sensor, sensibilidad, grupo, estado y fuentes; y la dirección de cada servidor SeedLink | `tools/inventario_red.py` (metadatos y fuentes); el estado se cambia a mano |
| `parametros_estaciones.json` | Parámetros de cada estación medidos a mano (pisos de "callada" de octubre, con el catálogo completo del SGC) | a mano |
| `datos/parametros_estaciones.json` | Los mismos parámetros medidos con el registro | `tools/parametros_estaciones.py` |
| `red.py` | Lee lo anterior; `config.py` toma de aquí `STATIONS`, `STATIONS_PRUEBA`, `ESTACIONES_LEJANAS`, `STATION_GROUPS`, `UBICADOR_PISO_CALLADA` y los servidores | — |

## Estados

- **activa**: detecta y cuenta para la alerta (asociador, ubicador, magnitud, sacudida).
- **prueba**: se escucha; sus disparos van a `datos/disparos-prueba.jsonl` y su retraso a
  `datos/latencia.jsonl`, pero no entra al asociador. Toda estación nueva empieza así.
- **excluida**: no se escucha (`motivo` dice por qué; p. ej. PULU y ANTS, en volcanes).

## Fuentes

`SISMOALERT_FUENTES` (por defecto `earthscope`) dice a qué servidores conectarse y en qué orden
de preferencia. Cada estación se pide a un solo servidor: el primero de esa lista que la
transmite. Cada servidor tiene su propio hilo; las trazas se procesan de a una.

Cuando haya acceso al SeedLink del SGC:

1. poner su dirección en `red.json` → `"servidores": {"sgc": "host:puerto"}`;
2. arrancar con `SISMOALERT_FUENTES=sgc,earthscope` (el SGC primero si su retraso es menor);
3. las ~170 estaciones CM en prueba empiezan a escucharse solas.

## Rutina

```
python tools/inventario_red.py --nuevas     # metadatos del SGC, fuentes, estaciones nuevas
python tools/parametros_estaciones.py       # disponibilidad, retraso, ruido, "callada"
```

`parametros_estaciones.py` marca **LISTA** a una estación en prueba con disponibilidad ≥ 80 %,
al menos 10 sismos para juzgarla, que no se queda callada más de la mitad de las veces y que no
dispara más del doble de ruido que la mediana de las activas. Pasarla a `activa` se hace a mano
en `red.json` y se reinicia el servicio.

El piso de "callada" medido reemplaza al del repositorio solo con al menos 50 casos
(`red.MIN_CASOS_CALLADA`): el catálogo del SGC, que tiene muchos más sismos pequeños, bloquea
las IP del sistema (403), y el del USGS en la región trae pocos.

## Primera medición (registro del M920x, 24-oct a 6-dic, 112 sismos de catálogo)

| Estación | Disponibilidad | Retraso (s) | Disparos/día | Callada | Casos |
|---|---|---|---|---|---|
| HEL | 0,97 | 16,5 | 106 | 0,05 | 65 |
| RUS | 0,99 | 16,5 | 105 | 0,07 | 29 |
| PRV | 0,99 | 13,5 | 84 | 0,25 | 12 |
| SMAR | 0,99 | 9,1 | 32 | 0,85 | 13 |
| URI | 0,99 | 14,0 | 346 | 0,20 | 5 |
| PUYO | 1,00 | 5,0 | 120 | 0,12 | 8 |
| OTAV | 0,90 | 24,6 | 83 | 0,91 | 11 |
| OCA | 0,66 | 13,2 | 229 | 0,75 | 8 |
| ARGC | 0,47 | 13,6 | 286 | 0,57 | 7 |
| TUM, CRJC | 0 | — | — | — | — |

Menos del 2 % de los disparos de cada estación cae donde se espera la P de un sismo de
catálogo: casi todo es ruido, o sismos pequeños que el USGS y el EMSC no traen.
