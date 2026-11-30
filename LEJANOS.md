# Sismos lejanos

El 30-nov-2026 a las 13:36 UTC hubo un M6,8 en Chiapas, México (16,49° N, 93,51° O, 145 km de
profundidad; USGS us6000uei4). Nuestras estaciones lo registraron: PRV, SMAR, HEL, URI y RUS,
entre 1.800 y 2.400 km. Las dos instancias (VM de Azure y M920x) abrieron la detección
`DET20261130133854` de nivel "alta", pero la página la mostró como otra cosa:

| | sistema | USGS |
|---|---|---|
| lugar | Nicaragua (11,8° N, 85,6° O), ±360 km | Chiapas (16,5° N, 93,5° O) |
| origen | 13:37:45 | 13:36:01 |
| magnitud | 4,4 (solo PRV) | 6,8 |
| catálogo | sin coincidencia | |

Hubo tres causas:

1. **Catálogo.** `config.REGION` (lon ≥ −86°) deja fuera a Chiapas: ni el USGS ni el EMSC
   devolvían el sismo y la detección terminó "sin coincidencia… probable falsa alarma".
2. **Ubicación.** Todas nuestras estaciones están al sureste del sismo y la malla del ubicador
   termina en REGION, así que lo dejó en el borde. La página, además, tiene su propia búsqueda
   en la misma región.
3. **Magnitud.** Con la ubicación equivocada y solo las estaciones a menos de 700 km
   (`MAGNITUD_MAX_KM`), quedó solo PRV.

## Qué cambió (rama `sismos-lejanos`)

### A. Catálogo de sismos lejanos

`sources.con_lejanos` envuelve las búsquedas del USGS y del EMSC: además de REGION trae los
sismos de M ≥ `LEJANOS_MAG_MIN` (5,0) en `REGION_LEJANA` (de Alaska a Tierra del Fuego), con un
origen de hasta `LEJANOS_ANTES_S` (15 min) antes del primer disparo. El websocket del EMSC
también los guarda. No dan alertas de "solo catálogo": esas siguen siendo solo para REGION.
Las tablas de tiempos IASP91 (`tools/tabla_tiempos.py`) llegan ahora a 12.000 km (P difractada
incluida), para emparejar y animar sismos lejanos.

### B. Ubicación con estaciones de las Américas (`lejanos.py`)

Se escuchan además 29 estaciones de banda ancha de EarthScope, de Arizona a Chile
(`config.ESTACIONES_LEJANAS`, solo la vertical). Tienen su propio STA/LTA y sus disparos fuertes
se guardan 30 min. **No van al asociador ni a la alerta.** Cada 10 s, durante 15 min tras el
primer disparo, cada detección se vuelve a ubicar en toda REGION_LEJANA, con malla de 1° y luego
de 0,2°:

- los disparos fuertes de la detección son del sismo (piso 0,02 por si alguno es ruido);
- una estación lejana suma si alguno de sus disparos cae donde debía llegarle la P (razón de
  verosimilitud frente al ruido) y resta si calló cuando ya debió llegarle, si está más cerca
  que la segunda estación de la detección;
- el error crece con la distancia: σ = 4 s + 1,5 s por cada 1.000 km.

Se informa (`det["ubicacion_lejana"]`) solo con 3 o más estaciones lejanas que encajen, y si cae
dentro de REGION solo cuando está a más de 300 km de la ubicación de la red. Así los sismos que
la red ya ubica no cambian. La página la usa cuando no hay catálogo: muestra la línea "Sismo
lejano" y la anima desde ahí.

### C. Magnitud lejana (`magnitud.MagnitudLejana`, `magnitud_lejana.json`)

Es el desplazamiento vertical de la P en los primeros 30 s (0,2-5 Hz, la misma medida que ya se
hace en vivo) en nuestras estaciones a 600-6.000 km:

    M = 1,07·log10(A) + 0,62·log10(Δ) + 10,15 + corrección de la estación

Se calibró con `tools/calibrar_magnitud_lejana.py`: 297 sismos del USGS de M ≥ 5 en los últimos
730 días (918 medidas). En la validación, con el 25 % más reciente (85 sismos), dio sesgo −0,02,
desviación 0,27 y 96 % dentro de ±0,5. Es una magnitud de onda P de corto periodo (como mb) y
se satura hacia M7: en los pocos de M ≥ 7 queda corta.

## Repaso con señal real (`tools/repasar_lejanos.py`)

El M6,8 de Chiapas, con los disparos de la VM y la señal de EarthScope:

| | antes | ahora |
|---|---|---|
| ubicación | Nicaragua, ~900 km de error | Chiapas (16,2° N, 93,8° O), 44 km de error |
| origen | −104 s | −0,3 s |
| magnitud | 4,4 | 6,5 |
| estaciones lejanas que encajan | — | 16 |

Otras 15 detecciones del 11 al 30 de noviembre, entre sismos de la región y detecciones sin
catálogo:

| detección | catálogo | error de la red | ubicación lejana |
|---|---|---|---|
| DET20261122071322 | M4,4 Falcón, Venezuela | 1.105 km | **6 km** (SJG, BCIP, MTDJ, DRK0), M≈4,8 |
| DET20261128023110 | sin catálogo ("falsa") | — | **frontera Chile-Argentina**: era un M5,2 a 175 km de profundidad del USGS (24,30° S, 67,24° O), a ~80 km y 4,5 s |
| 2 de Panamá, 2 de R. Dominicana, Panamá-Colombia | M4,4-4,8 | 23-449 km | no se publica (la red basta, o pocas lejanas) |
| Santander, Tolima, Chocó, Antioquia | M2,9-3,9 | 15-324 km | no se publica |
| 5 sin catálogo | — | — | no se publica |

El sismo de Argentina era M5,2, por debajo del umbral, y estaba a 3.500 km, más lejos de lo que
`max_detection_km` permite. Por eso `arrival_misfit` acepta además un sismo lejano del
catálogo si coincide con la ubicación lejana a menos de `LEJANOS_MATCH_KM` (400 km) y
`LEJANOS_MATCH_S` (30 s), y el umbral de búsqueda quedó en M5,0.

En vivo (M920x, 30-nov), 28 de las 29 estaciones lejanas mandan datos. Ubicar cuesta 0,13 s con
un núcleo y unos 25 MB de memoria.

## Pendiente

- La alerta para Medellín sigue usando la ubicación de la red. En un sismo lejano eso no
  importa (MMI prevista ~1), pero la ubicación lejana podría usarse también para la previsión.
- La página tiene su propia ubicación aproximada cuando no hay ubicación del servidor. Podría
  usar `det["ubicacion"]` del ubicador bayesiano, que suele ser mejor.
- Magnitud para M ≥ 7: τc en HEL dio 7,3 para Chiapas, pero no está calibrado.
