# Modelo: ¿cuánto aviso tendría Medellín con toda la red del SGC?

SismoAlert recibe hoy 11 estaciones públicas. Este modelo toma los sismos que el SGC ya ubicó
(epicentro, profundidad y magnitud revisados) y calcula, para cada uno, cuándo habría salido la
alerta si el sistema recibiera más estaciones de la Red Sismológica Nacional, y cuántos segundos
faltarían para que las ondas P y S llegaran a Medellín.

No usa señal sísmica: los disparos de las estaciones son sintéticos, calculados con lo que
SismoAlert ha medido en operación.

## Pasos

```
python tools/tabla_tiempos_andes.py  # tablas de tiempos del modelo regional (una sola vez)
python -m modelo.catalogo_sgc      # baja el catálogo del SGC a datos/catalogo_sgc.json
python -m modelo.calibrar          # mide retardo, probabilidad de disparo y retraso de datos
python -m modelo.simular           # simula y escribe modelo/resultados/
python -m modelo.catalogo_panama   # sismos de Panamá del USGS (el SGC no publica los grandes)
python -m modelo.sistema           # ubicación y magnitud como las vería el sistema (~1 h, M>=4)
python -m modelo.exportar_web      # escribe static/modelo-datos.js para la página
```

`modelo.sistema` escribe `static/sistema/<id>.json` (unos 90 KB por sismo, ~21 MB en total). No
se guarda en git (`.gitignore`): se genera donde se publica la página, antes de `exportar_web`,
que lista los sismos que lo tienen. `--probar` comprueba que su copia rápida del ubicador da el
mismo epicentro que `ubicador.ubicar`; `--rehacer` recalcula los que ya están.

La página `static/simulacion.html` (en el servidor, `/simulacion`) muestra un sismo real
propagándose: los frentes de onda P y S, cada estación de la red elegida iluminándose cuando le
llega la onda y cuando su señal llega a SismoAlert, el momento de la alerta, la cuenta regresiva
para el sitio elegido y sismogramas sintéticos. El sitio puede ser una de 29 ciudades principales,
cualquier población (búsqueda en OpenStreetMap) o un punto marcado en el mapa; para cada sitio la
alerta se confirma con 3 estaciones, o con 2 si una está a menos de 30 km (como HEL en Medellín).
Una tabla muestra para todas las ciudades principales el rango de aviso (percentiles 10, 50 y
90 de 400 sorteos, hechos en el navegador con la misma receta) y la probabilidad de aviso; la
animación y el mapa muestran el escenario típico (dispara la estación con probabilidad ≥ 50 %,
retrasos medianos), y un círculo
marca la zona sin aviso (donde la onda S llega antes que la alerta). La intensidad solo está
calibrada en Medellín. También se abre con doble clic, sin servidor.

```
# para regenerar todo de una vez:
python -m modelo.catalogo_sgc && python -m modelo.calibrar && python -m modelo.simular && python -m modelo.exportar_web
```

`calibrar` necesita `datos/disparos.jsonl` y `datos/latencia.jsonl` del servidor.

## Cómo se calcula

1. **Llegada de las ondas**: modelo regional de los Andes de Colombia (`modelo/ondas.py`), con
   la profundidad del SGC. Ver “Modelo regional de tiempos de viaje”.
2. **Disparo**: la estación dispara con una probabilidad que depende de la magnitud y la
   distancia hipocentral (logística ajustada con 4.353 pares sismo-estación del 22-oct al
   15-nov de 2026), y lo hace 3,0 s después de la P teórica (± 2,0 s). Un acelerógrafo sin
   sismómetro solo dispara si la intensidad prevista en su sitio llega a 2,5 (supuesto).
3. **Retraso de los datos**: `publico` es el medido hoy por la ruta SGC → EarthScope →
   servidor (9 a 17 s según la estación; mediana 13,6 s). `directo` supone 2 s, lo usual con
   conexión directa a la red.
4. **Alerta**: 3 estaciones con disparo fuerte, o 2 si una es HEL, más 3 s de señal para la
   magnitud y 1 s de cálculo.
5. **Aviso**: llegada de la P (o la S) a Medellín menos la hora de la alerta. Negativo
   significa que la alerta sale después de la onda.

Cada sismo se sortea 400 veces (Monte Carlo). En cada sorteo cambian la magnitud (± 0,2,
supuesto; cambia qué estaciones alcanzan a disparar), si cada estación dispara según su
probabilidad, el instante del disparo y el retraso de los datos de cada estación: el disparo cae
en cualquier punto del paquete y el viaje del paquete es lognormal con la mediana y el p90
medidos en esa estación (`latencia_paquete` en `calibracion.json`; las del SGC sin medir, la
mediana de la red CM). Se reportan la mediana, los percentiles 10 y 90 del aviso (un sorteo sin
alerta cuenta como sin aviso) y la probabilidad de aviso positivo (antes de la S).

## Modelo regional de tiempos de viaje

La simulación propaga las ondas P y S con el modelo 1D que usa el SGC para localizar (Ojeda y
Havskov, 2001, *J. Seismology* 5: 575-593; capas de la tabla 5 de Riaño et al., 2017,
*Ingeniería e Investigación* 37(2)), hecho con la sismicidad local del centro y sur de Colombia:

| Techo de la capa (km) | 0 | 4 | 25 | 32 (Moho) | 40 | 100 | 200 |
|---|---|---|---|---|---|---|---|
| Vp (km/s) | 4,8 | 6,6 | 7,0 | 8,0 | 8,1 | 8,2 | 8,3 |

Vp/Vs = 1,78. Por debajo de 210 km sigue IASP91. `tools/tabla_tiempos_andes.py` calcula las
tablas con TauP (`tiempos_p_andes.json`, `tiempos_s_andes.json`, `static/tiempos-andes.js`), con
el mismo formato que las de IASP91. Es el modelo con que el SGC obtuvo el epicentro, la
profundidad y la hora de origen del catálogo que usa la simulación.

- **Solo la simulación lo usa.** La alerta en vivo sigue con IASP91 (`traveltime.py`,
  `tiempos_p.json`, `static/tiempos.js`). En `modelo/sistema.py` el ubicador también: como en la
  realidad, el sistema ubica con un modelo que no es exactamente el de la Tierra.
- **Qué cambia frente a IASP91**: la corteza es más rápida (6,6 km/s frente a 5,8). La P llega
  ~1,5 s antes y la S de 2 a 5 s antes entre 200 y 1.000 km. El disparo de las estaciones es un
  dato medido, así que la hora de la alerta casi no cambia (el retardo calibrado pasó de 2,3 a
  3,0 s tras la P teórica); lo que cambia es que la sacudida llega antes. En Medellín, para los
  102 sismos M≥4, el aviso mediano antes de la S baja entre 1,2 y 1,7 s (SGC completa con
  conexión directa: de +42,2 a +40,6 s).
- **Comprobación**: con los 739 disparos reales del 22-oct al 15-nov de 2026 los dos modelos
  explican la P igual de bien (dispersión de 1,94 s con IASP91 y 2,04 s con este; tendencia con
  la distancia de −0,06 y +0,04 s cada 100 km). Los disparos STA/LTA no alcanzan a
  distinguirlos. La S no se ha comprobado: no hay lecturas de S. Queda pendiente hacerlo con
  las llegadas de S del boletín del SGC o con la señal de HEL.
- En la tabla de la S, 109 puntos sin rayo (focos de 110-240 km a más de 1.000 km, por el
  empalme con IASP91) se rellenan interpolando en distancia.

La página muestra además la **llegada de la onda S a cada ciudad**: desde que una ciudad queda
alertada, la cuenta de los segundos que faltan para la sacudida; al llegar la onda, un pulso y
“sacude” con el aviso que tuvo (o “alerta tarde” / “sin alerta”). La tabla de ciudades lleva la
misma cuenta en la columna “Ahora”.

## Ubicación y magnitud como las vería el sistema

Con la vista “Del catálogo” la página usa el epicentro y la magnitud revisados, como si el
sistema los conociera desde el primer instante. Con “Como las vería el sistema” usa las
pasadas de `modelo/sistema.py` (30 por sismo M≥4, red y retraso):

1. Las estaciones disparan como en el Monte Carlo de arriba.
2. Con cada estación nueva que llega, hasta 10, se ubica el sismo con el **ubicador real**
   (`ubicador.py`: bayesiano, sismicidad previa, estaciones calladas, Voronoi), en una malla
   recortada a ±6° de la primera estación. Con 2 o 3 estaciones suele errar decenas o cientos
   de km.
3. La **magnitud** sale como en `magnitud.py`: mediana de las 5 estaciones más cercanas al
   epicentro estimado; ventana de 5 s hasta tener 30 s de señal. Cada estación da
   `min(M, M_sat(ventana)) + sesgo + error + b·log10(R_sistema/R_real)`: sesgo y error medidos
   (`magnitud.json`), el error que trae un epicentro errado y la **saturación**: con w s de
   señal solo se ve hasta `2·(log10 w + 2,6)` (6,2 con 3 s, 6,6 con 5 s, 8,2 con 30 s; supuesto
   a partir de la duración usual de la ruptura).
4. **A quién se alerta** (ambas vistas): como `prevision.py`, un sitio recibe la alerta si la
   probabilidad de MMI ≥ 2 llega a 0,30 (`ALERTA_PROB_MAGNITUD`), con la ecuación de
   intensidad. En la vista del sistema eso se revisa en cada actualización y la alerta sale en
   la primera que cruza el umbral.

Un sitio **sacude** si con el catálogo su MMI llega a 2. Se cuenta el **aviso a tiempo**
(alerta antes de la S donde sacude) y la **alerta falsa** (alerta donde no sacude). El mapa de
colores muestra, donde sacude, la probabilidad de aviso a tiempo: así se ve cómo cambia la zona
sin aviso frente al círculo del catálogo. La animación sigue la pasada típica (la de la hora de
alerta mediana) y muestra el epicentro y la magnitud que va estimando el sistema.

Solo se modela la previsión por magnitud y ubicación: no PLUM ni Pd en HEL, que en vivo pueden
alertar antes a Medellín en los sismos cercanos.

`modelo/resultados/sistema.json` resume Medellín: aviso a tiempo y alertas falsas con el
catálogo y con el sistema, por red y retraso.

## Redes

| Red | Estaciones | Qué es |
|---|---|---|
| `actual` | 11 | Las que SismoAlert recibe hoy |
| `sgc_telemetria` | ver `resultados/resumen.json` | Estaciones del SGC con señal en el archivo al día siguiente: las que parecen transmitir en tiempo real (sin confirmar con el SGC) |
| `sgc_completa` | 180 | Todas las estaciones abiertas de la red CM (`estaciones_sgc.json`) |

## Límites

- El catálogo de la API del SGC empieza en marzo de 2026.
- La probabilidad de disparo se midió en 7 sismómetros de la red actual y se aplica igual a
  todas las estaciones.
- La alerta supone que con 3 estaciones ya se conoce la magnitud; en un sismo grande la
  magnitud temprana se queda corta y la alerta real podría tardar más.
- No modela falsas alertas ni caídas de estaciones.
