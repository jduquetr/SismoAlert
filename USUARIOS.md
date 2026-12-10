# Aviso a usuarios con protocolo (en sombra)

SismoAlert no busca alertar al público. Busca dar unos segundos a usuarios concretos para que activen acciones propias: una universidad, un hospital, un centro de control de transporte o una central. Es el camino que siguieron la JMA, que atendió a sus usuarios avanzados un año antes que al público, IGDAŞ en Estambul y los ferrocarriles italianos.

Por ahora todo es **en sombra**. El sistema calcula y registra qué habría decidido para cada acción de cada usuario, pero no envía nada a nadie.

## Qué hay

| Pieza | Qué hace |
|---|---|
| `usuarios.py` | Previsión en el sitio de cada usuario, puerta para actuar, estado de cada acción, márgenes por fuente y estado del servicio. |
| `perfiles/ejemplo.json` | Cuatro usuarios **virtuales**: campus EAFIT (usuario cero), hospital de alta complejidad, centro de control de transporte masivo y central hidroeléctrica del oriente. Son tipos de usuario, no acuerdos con ninguna entidad. |
| `escenarios_fuente.json` | Siete sismos representativos: Romeral cercano y a 60 km, losa intermedia Chocó-Caldas (Bagadó, San José del Palmar), Murindó-Atrato, interfase del Chocó y Nido de Bucaramanga. |
| `det["usuarios"]` y `decisiones.jsonl` | La decisión de cada acción en cada actualización del asociador bayesiano, también en el repaso con señal archivada. |
| Página principal | Sección «Usuarios con protocolo» con el estado del servicio, las acciones de cada usuario y los márgenes por fuente; los sitios en el mapa (rombos morados, capa que se puede apagar); en cada detección, una línea con el estado de las acciones de cada usuario; y, al tocarla, la tabla de cada acción con la hora y el margen útil de cada paso. `/usuarios` lleva a la sección y `/usuarios/estado` entrega su contenido en JSON. |

Los perfiles reales van **fuera del repositorio**: `SISMOALERT_PERFILES=/ruta/perfiles.json`. Con `SISMOALERT_USUARIOS=0` se apaga todo.

## El perfil

```json
{"id": "eafit", "nombre": "Campus EAFIT", "sector": "universidad", "virtual": true,
 "sitio": {"lat": 6.2003, "lon": -75.5784, "calibracion": "HEL", "termino_sitio": 0.0},
 "acciones": [
  {"id": "centro-datos", "nombre": "Centro de datos: punto de control", "medida": "mmi",
   "umbral": 4.0, "t_accion_s": 5, "nivel": "actuar", "modo": "automático", "c_l": 0.15}]}
```

**Sitio**
- `calibracion`: estación cuya corrección de intensidad se usa.
  - `HEL` para el Valle de Aburrá: es la de Medellín, sin el término de la ciudad.
  - Otra estación de `intensidad_sitios/`.
  - `null`: AWW12 sin corregir.
- `termino_sitio`: lo que se siente en el sitio de más que en la estación de calibración. Hoy es 0 en todos y está **declarado, no medido**: medirlo es el experimento X4 del dictamen.

**Acción**
- `medida`: `mmi`, `pga` (cm/s²) o `pgv` (cm/s). Los umbrales en PGA o PGV se pasan a MMI con Worden et al. (2012); por ejemplo, 40 cm/s² ≈ MMI 4,3. Es una aproximación hasta tener ecuaciones de PGA y PGV por tipo de fuente.
- `t_accion_s`: lo que tarda la acción. Hoy es un juicio de ingeniería; hay que medirlo en simulacro (X13).
- `c_l`: cociente costo/pérdida. Se actúa cuando la probabilidad de superar el umbral llega a `c_l` (Murphy, 1977).

## Niveles y puerta

- **Preparar.** Acciones baratas y reversibles. Basta cualquier ruta, incluso una estación.
- **Actuar.** Exige la puerta:
  - **Ruta de magnitud y ubicación.** Dos estaciones fuertes distintas de HEL, incertidumbre de ubicación de a lo sumo 100 km, epicentro a más de 0,5° del borde de la malla y ningún indicio de sismo lejano en `lejanos.py`.
  - **Ruta de lo ya medido** (PLUM o Pd en estaciones a menos de 30 km del sitio). Dos disparos fuertes.

  Sin la puerta, la acción baja a «preparar» y el motivo queda anotado. Con esta puerta, las tres falsas en vivo (1-3 estaciones, 300-560 km de incertidumbre) no habrían pasado de «preparar».
- **Doble llave.** La red solo **arma**. Ejecuta un sensor en el sitio, que todavía no existe, así que el estado queda en «armada».

El PLUM extendido no se usa en los sitios: lleva hasta el sitio una estación lejana suponiendo el sismo somero. Con estaciones sobre la losa intermedia subestimaría la intensidad.

**Estados:** `sin_accion`, `preparar`, `armada`, `actuar`, `cancelada` (la detección se descartó). `desde` y `margen_desde` guardan cuándo se llegó a cada uno y con qué margen útil; el margen de las actualizaciones posteriores solo baja con el reloj.

**Margen útil:** llegada de la S al sitio menos la hora de la decisión, menos `t_accion_s`. Si es negativo, la acción queda marcada como tardía. La S es una aproximación del cruce del umbral: en los sismos intermedios grandes la P ya se siente y los umbrales bajos se cruzan antes.

**Probabilidad:** no está calibrada (brecha B6 del dictamen). Sirve para comparar, no como frecuencia.

## Segundos antes de la S, por sitio y fuente

`usuarios.margenes` calcula la tabla del visor con IASP91, 4 s de proceso y 1 s de difusión. Tiene tres caminos:

- **Red actual.** Las estaciones que mandan datos, con su retraso medido ahora (`latencia.Latencia.actuales`; sin medida, 16,5 s). «Preparar» usa la primera estación que recibe la P; «actuar» usa la segunda distinta de HEL.
- **SGC a 5 s.** Una estación sobre el epicentro con 5 s de retraso. Es una cota optimista: hoy ese flujo no existe.
- **Sensor en el sitio.** 2,5 s de onda P y 0,75 s para actuar, si el sensor alcanza a ver la P (X18).

Para Medellín, con 16,5 s en todas las estaciones, reproduce la tabla de límites físicos del dictamen. `tests/prueba_rapida.py` lo vigila.

| Fuente | Red actual (preparar) | Red actual (actuar) | SGC a 5 s | En sitio |
|---|---|---|---|---|
| Losa tipo Bagadó | −3 s | sin aviso | +16 s | +15 s |
| Murindó | −3 s | sin aviso | +32 s | +16 s |
| Interfase del Chocó | +4 s | sin aviso | +46 s | +23 s |
| Nido de Bucaramanga | +26 s | +22 s | +42 s | +28 s |
| Romeral cercano | sin aviso | sin aviso | sin aviso | +1 s |

**Lectura:**
- Con la red actual, solo el Nido se puede avisar con dos estaciones.
- La losa y Murindó necesitan el flujo del SGC con poco retraso o un sensor en el sitio.
- Romeral cercano y el valle no se pueden avisar con ninguna red.

## Repaso con señal real: Mw7,4 del 10-ago-2026 (campus EAFIT)

Se pasó la señal archivada por `evaluacion.repaso`, **sin latencia**: es el mejor caso. La S llegó a Medellín hacia las 12:35:17.

| Hora (UTC) | Qué decidió el sistema |
|---|---|
| 12:34:56 | Con lo que medía HEL (plum-HEL), «preparar» el registro. |
| 12:34:58 | Con el Pd de HEL (MMI prevista 4,1), «preparar» todas las acciones de umbral MMI 4, unos 19 s antes de la S. Todavía no había margen calculado: la ubicación tenía 700 km de incertidumbre. |
| 12:35:20 | Con dos estaciones fuertes, «actuar»: ya **después** de la S. La puerta de la ruta de magnitud no se abrió hasta las 12:36:20, con 96 km de incertidumbre. |

Con los 16,5 s de retraso de hoy, la preparación habría llegado unos 2 s antes de la S. Esto es lo que dice el dictamen: para la losa intermedia, el valor está en la ruta de lo medido cerca del sitio y en un flujo con menos retraso, no en la magnitud.

## Lo que falta

Por orden del dictamen del consejo (10-dic-2026):

- Hora de la señal por estación en toda la cadena, y repaso con el retraso de cada estación (B1, X1).
- Probabilidad calibrada por ruta y tipo de fuente (B6) antes de usar `c_l` como regla real.
- Hora prevista del cruce de cada umbral, en lugar de la S.
- Mensaje máquina a máquina firmado (Alert, Update, Cancel, Test, Heartbeat) y receptor en el sitio con contacto de «servicio OK». Hasta entonces, nada sale hacia un usuario.
- Sensor en el sitio (EAFIT primero) y la doble llave.
- Despliegue por etiqueta firmada y revisión obligatoria en el CI. Toca `linux/actualizar.sh` y `.github/workflows`, y queda para acordarlo con quien opera los servidores.
- Fuera del código: memo jurídico, acuerdo de titularidad, convenio de datos con el SGC y talleres con cada usuario para fijar acciones, tiempos y `c_l`.
