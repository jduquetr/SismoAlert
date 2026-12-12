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

## El día que llegue el acceso al SeedLink del SGC

```
python tools/probar_sgc.py servidor:puerto             # qué transmite, si coincide con red.json, retraso y ancho de banda
python tools/probar_sgc.py servidor:puerto --aplicar   # escribe el servidor, la fuente y los canales corregidos
python tools/inventario_red.py --nuevas                # estaciones que el SGC transmite y red.json no tiene
SISMOALERT_FUENTES=sgc,earthscope  (en el arranque)    # el SGC primero; EarthScope solo para las que el SGC no da
```

`probar_sgc.py` responde en una corrida (informe en `datos/prueba_sgc.json`) si la conexión
funciona, qué estaciones CM transmite, cuáles llegan con otro canal o ubicación que el de
`red.json` (sin corregirlo no se escucharían nunca), cuáles no transmite, el retraso por estación
y el ancho de banda total, para compararlos con lo prometido en la solicitud (retraso de 5 s o
menos, menos de 1 Mbit/s). No cambia el estado de ninguna estación: todas siguen en **prueba**.

Lo que ya queda resuelto en el código para que no sea un problema ese día:

- **El servidor no tiene alguna estación o canal:** `seedlink.py` la anota como rechazada y sigue
  con las demás (antes, una sola rechazada tumbaba la conexión y el hilo reintentaba para siempre).
- **Cortes de red:** al reconectar se pide cada estación desde el número de secuencia siguiente
  al último que llegó, así no queda hueco y el detector no pierde ~35 s en estabilizarse. Si el
  corte pasó de 2 minutos, se pide en vivo.
- **Una sola conexión por servidor**, como se ofreció en la solicitud.
- **Carga:** 180 estaciones de tres componentes a 100 muestras por segundo usan cerca de una
  cuarta parte de un núcleo.

## El ruido con la red completa

Con 180 estaciones, 71 de ellas acelerógrafos urbanos, siempre habrá estaciones ruidosas, y los
acelerógrafos vecinos disparan a la vez con el tráfico o las obras. Hay cuatro defensas, de la
más fina a la más gruesa; la prueba `tests/prueba_ruido.py` las pone a trabajar con horas de
ruido simulado sobre la red completa:

1. **Estado "prueba":** toda estación nueva se escucha y se mide, pero no cuenta. Pasa a "activa"
   solo cuando `tools/parametros_estaciones.py` la marca LISTA. Primero los sismómetros; los
   acelerógrafos, uno por uno y mirando su ruido.
2. **Clasificador sismo/ruido por disparo** (`clasificador.py`, Meier et al. 2019): con
   `SISMOALERT_CLASIFICADOR=filtro` el asociador descarta los disparos que ya se sabe que son
   ruido. Necesita el modelo entrenado con los repasos (`datos/clasificador.joblib`, que genera
   `tools/clasificador_disparos.py`); sin él queda apagado y solo se registra. Hoy el repositorio
   no trae el modelo: hay que entrenarlo en la máquina que tiene el registro.
3. **Prueba de coherencia** (`asociador.coherente`): no se declara una detección si en su
   epicentro se quedaron calladas más de la mitad de las estaciones que debieron registrarla.
   Con la red de hoy casi nunca juzga; con la completa es la que más ruido corta.
4. **Cuarentena** (`ruido.py`): una estación que dispara al menos 24 veces por hora y 6 veces más
   que la mediana de la red deja de contar hasta que se calme; sus disparos se siguen guardando
   en `disparos-prueba.jsonl` y no cuenta como callada. Es la defensa contra una falla (un
   sensor, una obra) que dure horas. Se anuncia en el registro del servidor.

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
