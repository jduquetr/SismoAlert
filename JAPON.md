# Rama Japon: lo que aprendimos del sistema de alerta temprana de Japón

Esta rama adapta a SismoAlert los métodos que la agencia meteorológica de Japón (JMA) puso en
operación después del terremoto de Tohoku (2011), cuando su sistema dio decenas de alarmas
falsas por juntar disparos de sismos distintos, igual que nos pasa a nosotros.

Fuentes:

- Tamaribuchi, Yamada y Wu (2014). *Método de ubicación que separa sismos simultáneos para
  la alerta temprana* (en japonés). Zisin 67, 41–55. doi:10.4294/zisin.67.41. Es el método
  IPF (*Integrated Particle Filter*): con las 72 alertas de marzo-abril de 2011, las falsas
  bajaron de 22 a 0.
- Kodera et al. (2021). *Developments of the Nationwide Earthquake Early Warning System in
  Japan After the 2011 Mw9.0 Tohoku-Oki Earthquake*. Front. Earth Sci. 9:726045.
  doi:10.3389/feart.2021.726045. Balance de 10 años: IPF (2016), PLUM (2018), cables
  submarinos S-net.

## Qué hay en la rama

| Archivo | Qué hace |
|---|---|
| `ubicador.py` | Ubica el sismo buscando en una malla el epicentro más probable con: sismicidad previa, zona de Voronoi de la primera estación, tiempos de los disparos y estaciones calladas que ya debieron disparar. Cada término tiene un piso para datos anómalos. |
| `asociador.py` | `BayesAssociator`: misma interfaz que `detector.Associator`. Un disparo se suma a un sismo solo si este lo explica; si no, abre otro. Funde sismos partidos y saca disparos ajenos. |
| `tiempos_p.json` | Tiempos de la onda P (modelo IASP91) por distancia y profundidad. Lo genera `tools/tabla_tiempos.py`. |
| `sismicidad_previa.json` | 65.863 sismos del USGS (M≥2,5 desde 1990) contados en celdas de 0,5° × 50 km. Lo genera `tools/sismicidad_previa.py`. |
| `tools/evaluar_asociador.py` | Pasa los disparos de un registro por los dos asociadores y los compara contra los catálogos. |
| `magnitud.py` | Magnitud preliminar: amplitud máxima en los primeros 5 y 30 s de cada disparo, magnitud por estación y mediana de las más cercanas. |
| `magnitud.json` | Coeficientes calibrados y sensibilidad de cada sensor. Lo genera `tools/calibrar_magnitud.py`. |
| `tests/prueba_japon.py` | Pruebas sintéticas (en el CI): ubicación, disparo de ruido, dos sismos simultáneos, magnitud. |

**Cómo activarlo**: es el asociador por omisión desde el 10-dic-2026 (`ASOCIADOR =
"bayesiano"`); para volver al de la ventana, `ASOCIADOR = "ventana"` en `config_local.py` de la
máquina y reiniciar el servicio. Con la ventana no hay previsión de intensidad. Cada detección guarda entonces
su ubicación en `ubicacion`. Con cualquiera de los dos, el servidor anota todos los disparos
en `datos/disparos.jsonl`, también los que no llegan a detección, para poder volver a pasar un
periodo por ambos asociadores. Los parámetros nuevos están en `config.py` (`UBICADOR_*`,
`ASOCIADOR_*`).

`linux/actualizar.sh` sigue la rama en que esté la máquina, así que una VM de prueba puesta en
`Japon` se actualiza desde `Japon`.

## Resultados (registro de la VM, 25-sep a 21-oct de 2026)

1.033 detecciones, 3.000 disparos de las 11 estaciones que votan, contra los catálogos del SGC,
USGS y EMSC. Una detección es *real* si al menos 2 de sus disparos fuertes encajan con la
onda P de un sismo de catálogo (−10 a +15 s); la regla del servidor (basta una estación)
resultó demasiado laxa para comparar.

| | Actual (ventana de 120 s) | Bayesiano |
|---|---|---|
| Detecciones | 968 | 750 |
| Reales | 419 | 404 |
| **Falsas** | **549** | **346 (−37 %)** |
| Falsas de nivel "alta" | 271 | 157 (−42 %) |
| Disparos ajenos dentro de las detecciones reales | 23 % | 7 % |
| "Alta" en que el disparo de HEL no era del sismo | 33 | 9 |
| Sismos de catálogo detectados | 411 | 396 |

Error del epicentro (bayesiano) frente al catálogo: mediana de 170 km para sismos con una
estación a menos de 300 km, 247 km para los de fuera de la red. Con pocas estaciones la
ubicación es aproximada; su valor está en decidir qué disparos son del mismo sismo.

## Qué adaptamos y por qué

Nuestra red tiene ~10 estaciones a cientos de km entre sí; la de Japón, ~1.000 a decenas de
km. Varios parámetros del artículo no sirven tal cual (medido con nuestros datos):

- **Búsqueda en malla** de 0,2° en vez de filtro de partículas: con tan pocas estaciones es
  exacta y tarda ~0,2 s por disparo.
- **σ = 4 s** en vez de 1,5 s: es el error medido de nuestros disparos STA/LTA frente a la P
  teórica en sismos confirmados.
- **Piso de datos anómalos con tope de 0,2** (en el original llega a 1) y **sismicidad previa
  a medio peso**: sin esto, un disparo de ruido en PRV llevaba el epicentro de Chaparral a
  Panamá, porque Panamá tiene mucha sismicidad y los desajustes de las demás estaciones
  costaban casi nada.
- **Estaciones calladas**: el original castiga a las 5 más cercanas; aquí esas pueden estar a
  500 km. Se castiga la callada que esté más cerca que la segunda estación que sí disparó,
  con un piso por estación (`UBICADOR_PISO_CALLADA`): la fracción de veces que, en el registro
  de la VM (25-sep a 21-oct, 764 casos), se quedó callada estando así de cerca. HEL calla el
  15 % y RUS el 13 %, pero OCA el 62 % y ARGC, SMAR y URI más del 80 %. Sin el piso, que OCA
  callara sacaba del Nido de Bucaramanga los sismos que solo registraron RUS y HEL (los ponía
  a 5 km de profundidad en el Meta, a 270 km).
- **Zona de Voronoi** más ancha (100 km) y con piso, porque el primer disparo a veces es
  ruido (HEL disparó 11 s antes del M4,0 de Istmina del 26-sep). Se toma la zona de la
  primera estación que disparó **fuerte**: un disparo débil que llega antes suele ser ruido
  (SMAR 48 s antes de un sismo del nido).
  Con los dos cambios, en el registro de la VM: error mediano del epicentro 149 → 147 km
  dentro de la red y 248 → 89 km fuera de ella; |error| mediano de la magnitud 0,6 → 0,5;
  detecciones reales 407 → 401 y falsas 348 → 357. En 8 sismos del nido de oct, el error
  pasó de [11, 33, 273, 11, 174, 273, 55, 312] km a [11, 33, 25, 11, 291, 25, 55, 25]; el
  que sigue mal tuvo un disparo de ruido en OCA 23 s antes.
- **Tiempos IASP91**: `traveltime.py` daba 5 s para la P de un sismo a 150 km bajo la estación
  (el modelo real da 20 s). Afecta al Nido de Bucaramanga. Corregido en nov-2026:
  `traveltime.py` usa ahora las tablas IASP91 de P y S (ver README).
- **Fusión por ubicación conjunta**: con pocas estaciones cada mitad de un sismo partido se
  ubica mal y ninguna explica a la otra; juntas sí encajan.
- **Depuración**: con 3 o más disparos fuertes que encajan, los que no encajan salen del sismo.

## Magnitud preliminar (22-oct-2026)

Como en la JMA, cada estación da una magnitud con su amplitud máxima y su distancia, y la del
sismo es la mediana de las 5 más cercanas al epicentro, sin las que estén más de 150 km más
lejos que la más cercana ni a más de 700 km (el falso M7,3 de Torishima de 2020 salió de
estaciones lejanas). Va en `det["magnitud"]` (`valor`, `n`, `incertidumbre`, `estaciones`) y en
el mensaje, y se recalcula cada 5 s mientras llega la parte fuerte de la señal.

- **Desplazamiento en 0,2-5 Hz**, como la JMA. La velocidad en la banda del detector (2-10 Hz)
  se satura: daba M5,1 para el Mw7,7 de Panamá del 9-oct. Si el desplazamiento no supera 3
  veces el ruido (sismos pequeños) se usa la velocidad, también como la JMA.
- **Calibración propia** (`tools/calibrar_magnitud.py`): 1.633 sismos del USGS (M≥3, un año)
  y 978 pequeños del SGC (M≥2) cerca de nuestras estaciones, con la señal de EarthScope y la
  sensibilidad de cada sensor. Cada medio grado de magnitud pesa lo mismo. Una primera
  versión solo con el USGS (casi todo M4-5) salía chata y daba +1,3 de más en los M<3.
- **Validación** con el 25 % más reciente de los sismos (no usado para ajustar): a los 30 s,
  desviación 0,35, 85 % dentro de ±0,5, sin sesgo apreciable de M3 a M7; a los 5 s, 0,49.
  Con los disparos reales de la VM (25-sep a 21-oct) y la ubicación del catálogo, el error
  mediano es −0,2 en M<3, 0,0 en M3-4, −0,3 en M4-5 y −0,1 en M≥5.
- **Con la ubicación del sistema** el error crece (|error| mediano 0,6; M4-5 −0,6, M≥5
  −1,0), porque un epicentro mal puesto cambia la distancia. Mejorar la ubicación mejora la
  magnitud.
- Con señal real, el Mw7,7 de Panamá del 9-oct llega a 7,3 a los 2 min (4,7 con solo HEL).

### Término de amplitud en el ubicador (probado, apagado)

La magnitud de cada estación frente a la del sismo (σ = 0,7) como término más de la
verosimilitud y de la prueba de "mismo sismo", con un ajuste: mientras no pasan 5 s del
disparo la amplitud solo es una cota inferior y únicamente castiga si ya es demasiado fuerte.
`tools/amplitudes_disparos.py` midió los 5.086 disparos de la VM con la señal archivada, y
`tools/evaluar_asociador.py --amplitudes` los repasa dando en cada instante la amplitud que
se conocía entonces.

| Registro de la VM | Sin término | Con término |
|---|---|---|
| Reales / falsas | 407 / 348 | 403 / 338 |
| Disparos ajenos en las reales | 7 % | 5 % |
| Error del epicentro, dentro de la red | 149 km | 203 km |
| Error del epicentro, fuera de la red | 248 km | 110 km |

Ayuda con los sismos lejanos y empeora los de dentro de la red, que son los que importan para
Medellín; con señal real llevó el M5,5 del Nido de Bucaramanga al Caribe. La razón: en los datos
de calibración los sismos pequeños están cerca y los grandes lejos, así que la fórmula no separa
bien magnitud y distancia (y mezcla ML del SGC con mb/Mw del USGS). Queda apagado
(`UBICADOR_AMPLITUD = False`); la magnitud no depende de esto.

## Evaluación por sitio: ¿sirvió la alerta en Medellín? (23-oct-2026)

La evaluación está separada de la alerta, en `evaluacion/` (ver su `README.md`): la alerta
solo escribe sus decisiones en `datos/decisiones.jsonl` (`decisiones.py`) y la evaluación las
juzga con las métricas de Meier (2017): intensidad real en cada sitio (suma vectorial de las
horizontales), tiempo de aviso hasta el cruce del umbral, sin cancelación, tolerancia ±0,5,
pseudo-ROC y CAR en vez de TN, y las detecciones falsas aparte. Medellín es HEL; los otros 10
sitios son las demás estaciones. La predicción de intensidad vive solo en la evaluación.

**Lote histórico** (113 sismos de 2015 a 2026: los 19 que llegaron a MMI 2 en HEL, 75 no
sentidos a los que la ecuación daba MMI ≥ 1,5 y 19 al azar; repasados con la señal archivada
del SGC por el detector, los dos asociadores y la magnitud de hoy). Con 15 s de latencia, en
Medellín y umbral MMI 2:

| Manera de avisar | TPR | Falsas | CAR | Aviso (mediana) |
|---|---|---|---|---|
| Sistema actual (alta o media, bayesiano) | 0,82 | 75 | 0,16 | 28 s |
| Magnitud del sistema, p* = 0,5 | 0,83 | 32 | 0,32 | 20 s |
| Magnitud del catálogo (ideal), p* = 0,5 | 0,86-0,88 | 11 | 0,63-0,67 | 25 s |
| Red ideal, p* = 0,5 | 0,88 | 12 | 0,66 | 26 s |

- Para Medellín, **la detección ya es casi tan rápida como la red ideal**; lo que separa al
  sistema del ideal es conocer el sismo (magnitud y ubicación). Con la magnitud del sistema
  las falsas bajan a menos de la mitad sin perder aciertos; con la del catálogo, a un séptimo.
- En los 11 sitios, la red ideal acierta 0,80-0,85 frente a 0,68-0,77 de la detección real:
  la demora pesa en los sitios lejanos (Muisne Mw7,8: alerta a +112 s con la ventana, la red ideal +25 s,
  porque OTAV y PUYO valen por una confirmación).
- La magnitud del sistema empieza baja en los sismos que más se sienten (ΔMMI +1,0 a +1,6
  con más de 30 s de aviso en sitios con MMI 3-4) y se corrige al acercarse el cruce.
- San José del Palmar Mw7,4 (ago-2026, MMI 3,9 en HEL): MMI 2 a los +27 s del origen y la
  alerta a +26 s; con la latencia real llega tarde a Medellín.
- La ecuación de intensidad se pasa en HEL (Bello M4,6 de 2024: 4,2 prevista, 2,4 medida).
- Las falsas del lote dependen de cómo se escogieron los no sentidos: sirven para comparar
  maneras de avisar, no como tasa absoluta.

**Registro de la VM** (29-sep a 21-oct, repasando los disparos guardados, sin magnitud):
solo el Mw7,7 de Panamá llegó a MMI 2 en HEL (3,1), con 71 s de aviso. Detecciones sin sismo
de nivel alta o media: 222 con el bayesiano y 497 con la ventana (10 y 22 por día).

## Alerta por intensidad prevista en Medellín (23-oct-2026)

Decisión del usuario: la alerta se centra en avisar a Medellín, no en ubicar con precisión.
Cada detección del asociador bayesiano lleva ahora `det["medellin"]` (`prevision.py`): la
intensidad (MMI) prevista en Medellín y si se alerta. El asociador por ventana no la calcula.

**De dónde sale la previsión.** Se toma la que más probabilidad da de superar
`ALERTA_MMI` (2), como la JMA toma la mayor de IPF y PLUM:

| Fuente | Qué es |
|---|---|
| `plum-HEL` | La intensidad que ya mide HEL (a 8 km) vale para Medellín: PLUM (Kodera et al., 2021) |
| `plum-EST` | La que mide otra estación del sismo, llevada a Medellín suponiendo el sismo a 30 km de ella (PLUM extendido: no hay otra estación a menos de 30 km) |
| `pd-HEL` | Pd de los primeros 3 s de la P en HEL → PGV prevista en HEL (alerta en el sitio; Wu y Kanamori) |
| `magnitud` | Magnitud preliminar y ubicación con Allen, Wald y Worden (2012) corregida en HEL según la profundidad (ver "Revisión de modelos"); alerta con p ≥ 0,30 |

La alerta salta cuando esa probabilidad llega a `ALERTA_PROB` (0,5) y no se retira aunque la
previsión baje. El campo trae también `observada` (MMI medida en HEL y hora de cada cruce de
nivel) y `pd` (Pd, τc y la magnitud de τc), para la evaluación. Se avisa (on_update, y
queda en `decisiones.jsonl`) cada vez que la previsión cambia 0,5 o más, cambia la fuente,
salta la alerta o HEL cruza un nivel. Magnitud e intensidad se recalculan cada segundo
(`REFRESCO_S`).

**La sacudida medida (`sacudida.py`).** El servidor ahora recibe las tres componentes
(EarthScope entrega las horizontales de todas las estaciones activas). La vertical dispara
como siempre; con las horizontales se sigue la PGV (suma vectorial) durante 180 s tras cada
disparo, y de ella la MMI (Worden et al., 2012). Si una estación solo manda la vertical, se usa
la vertical × 1,4 (falta calibrarlo). Pd y τc se miden en la vertical de los primeros 3 s.

**Repaso con señal real de 2026** (tres componentes, paquetes de 1 s, sin latencia):

| Sismo | Real en HEL | Qué hizo la alerta |
|---|---|---|
| 10-ago M7,4, 161 km, 105 km de prof. | MMI 4,0 (cruza 2 a 29 s, 3 a 48 s, 4 a 118 s) | Alerta a 30 s (PLUM en HEL); a 31 s Pd prevé **4,1**; τc da M7,0 |
| 9-oct Mw7,7 Panamá, 593 km | MMI 3,0 (cruza 2 a 153 s) | Alerta a 82 s (magnitud); Pd prevé 2,3; τc da **M7,7** |
| 13-feb M4,9, 182 km, 104 km de prof. | MMI 1 | Alerta falsa a 56 s: magnitud 5,2 + margen prevé 2,6 |
| 17-jun M5,1 Bucaramanga, 268 km | MMI 1 | Alerta falsa a 45 s, por la misma razón |

Pd y τc en HEL funcionan muy bien sin saber dónde está el sismo. Las falsas vienen de la
magnitud con margen en sismos M5 lejanos e intermedios: hay que ajustar `PREVISION_MARGEN_MAG`,
`ALERTA_MMI` y `ALERTA_PROB` con el lote histórico (evaluacion/).

## Latencia de los datos (23-oct-2026)

Medido 10 min desde una red doméstica (reloj corregido con NTP), mediana por paquete:

| Estaciones | Llenado del paquete | Viaje | Retraso total |
|---|---|---|---|
| HEL | 4,4 s | 11,8 s | **16 s** |
| RUS, OCA, ARGC, URI, PRV (CM) | 4–6 s | 9–11 s | 13–17 s |
| SMAR (CM) | 2,9 s | 6,7 s | 9,5 s |
| PUYO (EC) | 3,3 s | 1,5 s | 4,7 s |
| OTAV (IU) | 20 s | 6 s | 26 s |

Las de Ecuador viajan en 1,5 s y las del SGC en ~10 s: la demora está entre el SGC y
EarthScope, no en la VM. Con 16 s de retraso, el M7,4 del 10-ago habría alertado a ~47 s en
vez de 31 s, apenas antes del cruce de MMI 3 (48 s). Es la mayor pérdida de aviso del sistema
y no se arregla con software: hace falta recibir HEL directo del SGC (no hay un SeedLink
público suyo). El servidor ahora lo mide siempre (`latencia.py` → `datos/latencia.jsonl`,
resumen por estación y hora).

**Estaciones.** TUM y CRJC ya no están en EarthScope (rtserve no las ofrece): por eso nunca
llegan datos. No hay en rtserve otras estaciones a menos de 450 km de Medellín aparte de HEL,
RUS, OCA y ARGC. El servidor avisa si una estación pasa 5 min sin datos y cuando vuelve
(`vigilancia.py`).

## Revisión de modelos (12-nov-2026)

Tres correcciones (rama `modelos-medellin`):

**1. Intensidad en Medellín calibrada en HEL** (`intensidad.mmi_medellin`,
`intensidad_medellin.json`, `tools/calibrar_intensidad.py`). Se midió la MMI en HEL (suma
vectorial de las horizontales) de los sismos del USGS M ≥ 3,5 a menos de 1.000 km desde 2011
que la ecuación, con 2 grados de holgura, dejaba en MMI ≥ 1,5: 2.159 sismos, 1.363 con señal
(el archivo del SGC no tiene HEL antes de mediados de 2014 ni en algunos tramos). Solo 39
superan el ruido de HEL; los demás dicen que la intensidad quedó por debajo del ruido y entran
al ajuste censurado (Tobit). Corrección `MMI = AWW12 + a + b·ln(R/100)`:

| Zona | a | b | Sesgo de AWW12 sin corregir (medidos) |
|---|---|---|---|
| Somera (< 70 km) | −0,84 | −0,07 | −0,62 (se pasa) |
| Intermedia (≥ 70 km) | −0,96 | +0,58 | 0,00 |

σ = 0,45. Lo que se suponía (que AWW12 se quedaba corta con el nido) **no se cumple en HEL**:
con los intermedios acierta en promedio y con los someros se pasa ~0,6 (Bello M4,6: 4,7 prevista,
2,4 medida; Palmar M7,4: 5,8 y 3,9). La subestimación de los sentidos que mostró el lote venía
de la magnitud temprana, no de la ecuación. `INTENSIDAD_SITIO_MEDELLIN` (ciudad frente a HEL,
roca) queda en 0 hasta tener medidas en la ciudad.

**2. La incertidumbre de la magnitud ya no se cuenta dos veces** (`prevision.py`): solo va en
la sigma; a la magnitud solo se le suma el sesgo temprano `PREVISION_MARGEN_MAG` antes de los
30 s. Con la probabilidad ya calibrada, la previsión por magnitud tiene su propio umbral,
`ALERTA_PROB_MAGNITUD = 0,15` (las demás fuentes siguen con `ALERTA_PROB = 0,5`; bajarlo para
PLUM o Pd haría alertar con el ruido de HEL). Con magnitud y ubicación del catálogo más un error
de magnitud simulado de 0,35 (`calibrar_intensidad.py umbral`), en Medellín:

| Regla | Sentidos avisados (de 20) | Perdidos con MMI ≥ 2,5 (de 7) | Falsas | CAR |
|---|---|---|---|---|
| Antes (AWW12, incertidumbre dos veces, p 0,5) | 19,1 | 0,2 | 117 | 0,14 |
| Ahora, p 0,10 | 17,9 | 0,5 | 62 | 0,22 |
| Ahora, p 0,15 | 16,9 | 0,8 | 41 | 0,29 |
| Ahora, p 0,20 | 15,6 | 1,1 | 28 | 0,36 |

Eso no es el sistema completo (usa la ubicación del catálogo). **Con el lote histórico repasado
con señal** (114 sismos de 2015 a 2026, 19 sentidos en HEL; `tools/umbral_repaso.py` sobre las
decisiones de `evaluacion.repaso`), en Medellín:

| Regla | Sentidos avisados (de 19) | Falsas (de 95) | Aviso mediano antes de MMI 2 en HEL |
|---|---|---|---|
| Antes (p 0,5) | 18 | 59 | 21 s |
| Ahora, p 0,15, sesgo +0,5 | 18 | 48 | 21 s |
| Ahora, p 0,30, sesgo +0,5 | 18 | 33 | 21 s |
| **Ahora, p 0,30, sin sesgo** | **18** | **26** | **21 s** |
| Ahora, p 0,40, sin sesgo | 18 | 18 | 16 s |
| Ahora, p 0,50, sin sesgo | 17 | 18 | 14 s |

El perdido (MMI 2,3) se pierde con todas las reglas. Quedó `ALERTA_PROB_MAGNITUD = 0,30` y
`PREVISION_MARGEN_MAG = 0`: el +0,5 temprano no adelantó ni ganó ningún aviso y sumó 7 falsas.
Con el sistema completo el umbral tiene que subir frente al cálculo con catálogo porque la
ubicación temprana es mala: de las 26 falsas que quedan, la mayoría saltan con 1-3 estaciones y
una incertidumbre de ubicación de 500-1.300 km (con una sola estación el sismo cae a ~180 km de
Medellín, a 5 km de profundidad), o con la magnitud muy alta en sismos grandes y lejanos (M8,1
para un M6,7 a 800 km). Exigir más estaciones o menos incertidumbre baja las falsas pero se come
el aviso (con incertidumbre ≤ 300 km el aviso mediano queda en −1 s), así que lo que falta es
llevar la incertidumbre de la ubicación a la previsión, no ponerle una compuerta. El universo
del lote no es una muestra al azar (entran todos los no sentidos con MMI prevista ≥ 1,5), así
que las falsas son una cota alta para un año cualquiera.

**Incertidumbre de la ubicación en la previsión (probada y apagada).** `prevision._nube` mezcla
los epicentros posibles del ubicador con sus pesos, cada uno con la magnitud recalculada a su
distancia (`magnitud.Magnitud.nodos`; un epicentro más cerca da menos magnitud), y la dispersión
va a la sigma (con una estación pasa de 0,45 a ~0,85). Repasando el lote otra vez con la mezcla
(probabilidad registrada en `medellin.prob_magnitud`):

| p | Sentidos avisados | Falsas | Aviso mediano |
|---|---|---|---|
| 0,30 sin mezcla (lo que queda) | 18 | 26 | 21 s |
| 0,30 con mezcla | 18 | 28 | 16 s |
| 0,40 con mezcla | 17 | 25 | 18 s |
| 0,50 con mezcla | 16 | 18 | 18 s |

Es peor en todo: con el umbral por debajo de 0,5, agrandar la sigma sube la probabilidad de los
sismos que quedan justo por debajo, y el intercambio entre magnitud y distancia hace que la nube
no baje la media. Queda con `PREVISION_NUBE = False`. Lo que sí atacaría esas falsas es una
ubicación temprana mejor (más estaciones de la red del SGC, ver la rama SismoAlertMODEL) o una
magnitud que no se dispare en sismos grandes y lejanos.

**3. Tiempos de viaje IASP91 en todo el sistema** (`traveltime.py`, `static/tiempos.js`): P y S
interpoladas según distancia y profundidad, hasta 4.000 km. Contra 96 disparos fuertes con sismo
de catálogo (registro de sep-oct): en los 5 intermedios la mediana del residuo pasa de −7,1 s a
−4,1 s; en los someros queda igual de dispersa (desviación absoluta mediana 2,7 s frente a 2,4 s
con el modelo de dos capas; engrosar la corteza a 42-55 km no la reduce: la dispersión es de los
disparos y de las ubicaciones del catálogo).

## Pendiente

1. Correrlo en la VM de prueba (desde el 22-oct-2026) y comparar con `disparos.jsonl` y los
   catálogos.
2. Término de amplitud: probado y apagado (ver arriba). Para retomarlo hace falta una relación
   de atenuación que separe bien magnitud y distancia (p. ej. ajustada dentro de cada sismo,
   como la ML) y una sola escala de magnitud.
3. Nivel "baja" (HEL sola): el bayesiano da más (231 frente a 86) porque ya no esconde disparos
   de HEL dentro de otras detecciones; la mitad son sismos reales. Decidir cómo avisarlos.
4. PLUM, Pd y alerta por intensidad: hechos (ver arriba). Falta calibrar con HEL los
   coeficientes de Pd y τc (son los de California del Sur) y el factor de la vertical. Margen,
   umbral y probabilidad de la magnitud ya ajustados con el lote (ver "Revisión de modelos");
   la incertidumbre de la ubicación en la sigma se probó y no ayuda (ver ahí); las falsas que
   quedan son de la ubicación temprana con 1-3 estaciones.
5. Latencia: pedir al SGC acceso directo a HEL (y las demás CM) en tiempo real; con 16 s de
   retraso se pierde la mitad del aviso de un sismo a 100-150 km.
6. Métricas al estilo JMA en el informe diario (aciertos de ±1 grado de intensidad, tiempo de
   la primera alerta desde el origen).
