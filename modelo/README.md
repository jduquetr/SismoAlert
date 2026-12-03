# Modelo: ¿cuánto aviso tendría Medellín con toda la red del SGC?

SismoAlert recibe hoy 11 estaciones públicas. Este modelo toma los sismos que el SGC ya ubicó
(epicentro, profundidad y magnitud revisados) y calcula, para cada uno, cuándo habría salido la
alerta si el sistema recibiera más estaciones de la Red Sismológica Nacional, y cuántos segundos
faltarían para que las ondas P y S llegaran a Medellín.

No usa señal sísmica: los disparos de las estaciones son sintéticos, calculados con lo que
SismoAlert ha medido en operación.

## Pasos

```
python -m modelo.catalogo_sgc      # baja el catálogo del SGC a datos/catalogo_sgc.json
python -m modelo.calibrar          # mide retardo, probabilidad de disparo y retraso de datos
python -m modelo.simular           # simula y escribe modelo/resultados/
python -m modelo.catalogo_panama   # sismos de Panamá del USGS (el SGC no publica los grandes)
python -m modelo.exportar_web      # escribe static/modelo-datos.js para la página
```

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

1. **Llegada de la P a cada estación**: tablas IASP91 de `traveltime.py`, las mismas de la
   alerta, con la profundidad del SGC.
2. **Disparo**: la estación dispara con una probabilidad que depende de la magnitud y la
   distancia hipocentral (logística ajustada con 4.353 pares sismo-estación del 22-oct al
   15-nov de 2026), y lo hace 2,3 s después de la P teórica (± 1,9 s). Un acelerógrafo sin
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
