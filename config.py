"""Configuración del sistema de alertas de sismos para Medellín."""
import os

MEDELLIN = (6.2476, -75.5658)  # lat, lon

import red as _red

# Las estaciones salen de red.json (ver red.py): grupo, estado (activa, prueba, excluida) y
# servidores que las transmiten. SISMOALERT_FUENTES elige los servidores (por defecto
# "earthscope"); para agregar estaciones se corre tools/inventario_red.py, no se edita esto.
SERVIDORES = _red.servidores()
SEEDLINK_SERVER = SERVIDORES.get("earthscope", "rtserve.earthscope.org:18000")
# Estación -> (red, ubicación, canal vertical, lat, lon)
STATIONS = _red.estaciones("local")
# Se escuchan y se registran (disparos-prueba.jsonl) pero no cuentan para la alerta
STATIONS_PRUEBA = _red.estaciones("local", ("prueba",))
# De qué servidor se toma cada estación (la primera fuente de SISMOALERT_FUENTES que la tiene)
FUENTE_DE = _red.fuente_por_estacion()
LOCAL_STATION = "HEL"  # estación de Medellín
# Estaciones muy cercanas entre sí cuentan como una sola confirmación. Así un sismo
# local o actividad volcánica en Ecuador no produce una alerta por sí solo ("zona" en red.json)
STATION_GROUPS = _red.grupos()

# Detector STA/LTA
BANDPASS = (2.0, 10.0)  # Hz
STA_S = 1.0
LTA_S = 30.0
THR_ON = 5.0
THR_OFF = 1.5
# Tras apagarse, una estación no vuelve a dispararse durante este tiempo (evita
# disparos repetidos por la coda del mismo sismo)
DEAD_TIME_S = 30
BUFFER_S = 90  # segundos de señal que se guardan por estación
# Si entre dos paquetes de una estación falta más de esto (s), se descarta la señal
# anterior en vez de rellenar el hueco (ver StationTrigger.add)
GAP_RESET_S = 1.0

# Asociación: disparos en varias estaciones dentro de esta ventana = sismo
ASSOC_WINDOW_S = 120
MIN_STATIONS = 2
# Sin HEL hacen falta más confirmaciones: el 28-sep dos disparos sueltos (OTAV y PRV,
# a 1.500 km entre sí) produjeron una falsa alerta con solo 2
MIN_STATIONS_REMOTE = 3
# Solo cuentan para confirmar las estaciones cuya relación STA/LTA máxima llega a
# este valor. En la prueba del 27-sep, los sismos reales dieron 10-30 y el ruido 5-6.
MIN_RATIO = 8.0
# Alertar también cuando solo dispara HEL (baja confianza, puede ser ruido local)
ALERT_LOCAL_ONLY = True
# Relación STA/LTA mínima en HEL para alertar sin confirmación de otras estaciones
LOCAL_ONLY_MIN_RATIO = 8.0

# Qué asociador junta los disparos en detecciones: "bayesiano" (asociador.py, ver JAPON.md) o
# "ventana" (detector.Associator, todo lo que cae en ASSOC_WINDOW_S). Solo el bayesiano ubica,
# calcula la magnitud y prevé la intensidad: con "ventana" no hay previsión ni alerta por
# intensidad. Producción usa el bayesiano desde el 22-oct-2026; por defecto también, para que
# una máquina sin config_local.py no quede sin previsión (tests/prueba_japon.py lo vigila).
ASOCIADOR = "bayesiano"

# Ubicador y asociador bayesianos (ubicador.py, asociador.py), adaptados del método IPF de
# Japón (Tamaribuchi et al., 2014). Valores del artículo entre paréntesis.
UBICADOR_PASO_GRADOS = 0.2
UBICADOR_PROFUNDIDADES_KM = (5, 15, 30, 50, 75, 100, 125, 150, 175, 200)
# Error típico de un disparo frente al tiempo P teórico (1,5 s). Medido con los sismos
# confirmados del 25-sep al 10-oct: ~4 s (disparos STA/LTA y modelo 1D)
UBICADOR_SIGMA_S = 4.0
# Un disparo es del sismo si cae dentro de ±A·σ de lo esperado (A = 3)
UBICADOR_A = 3
# Qué tan rápido sube el piso de datos anómalos con la distancia, en número de estaciones
# (c2 = 10). Con 3 subía tan rápido que un epicentro junto a una estación ruidosa
# "explicaba" su disparo y descontaba a todas las demás por lejanas
UBICADOR_C2 = 10
# Tope del piso (en el original llega a 1) y peso de la sismicidad previa (1): con ~10
# estaciones los datos pesan poco y sin esto la sismicidad previa decidía sola
UBICADOR_PISO_MAX = 0.2
UBICADOR_PESO_PREVIA = 0.5
# Ancho (km) con que se suaviza la zona de Voronoi de la primera estación (c1 = 10 en una
# red de decenas de km; aquí las estaciones están a cientos de km) y su piso, por si el
# primer disparo fue ruido
UBICADOR_C1_KM = 100
UBICADOR_PISO_VORONOI = 0.05
# Piso de los disparos débiles (STA/LTA < MIN_RATIO): con 0,5 casi no mueven la solución
UBICADOR_PISO_DEBIL = 0.5
# Estaciones calladas: se penalizan si ya pasaron UBICADOR_NYAD_MARGEN_S desde que les debió
# llegar la P (1 s) y están más cerca que la segunda estación que disparó con fuerza
UBICADOR_NYAD_MARGEN_S = 3.0
# Piso de ese castigo, por estación: qué fracción de las veces se quedó callada estando más
# cerca del sismo que la segunda que disparó fuerte (registro de la VM, 25-sep a 21-oct, 764
# casos con sismos del SGC y el USGS). Solo HEL y RUS casi nunca fallan; OCA calla el 62 %.
# Sin piso, OCA callada sacaba del nido de Bucaramanga los sismos que solo vieron RUS y HEL.
UBICADOR_PISO_CALLADA = _red.piso_callada()  # parametros_estaciones.json
UBICADOR_PISO_CALLADA_OTRA = 0.5
# Coherencia (asociador.coherente): no se declara una detección si en su epicentro se quedó
# callada más de esta fracción de las estaciones que debieron registrarla (cada una pesada por
# la probabilidad de que dispare). Solo se juzga con al menos COHERENCIA_MIN_ESPERADAS de
# esas estaciones: con la red de hoy casi nunca; con la del SGC, el ruido que coincide en
# estaciones a cientos de kilómetros armaba diez veces más detecciones sin sismo
COHERENCIA_MAX_CALLADAS = 0.5
COHERENCIA_MIN_ESPERADAS = float("inf") if os.environ.get("SISMOALERT_COHERENCIA") == "0" else 2.0
# Término de amplitud (magnitud.py): magnitud de cada estación frente a la del sismo, con
# σ = 0,7 como en el artículo. Apagado: en el registro de la VM bajó poco las falsas (348 a
# 338) y empeoró la ubicación dentro de la red (mediana 149 a 203 km; ver JAPON.md)
UBICADOR_AMPLITUD = False
UBICADOR_SIGMA_M = 0.7
# Un disparo nuevo se suma a un sismo en curso si lo explica al menos esta fracción de los
# epicentros posibles
ASOCIADOR_P_MIN = 0.2
# Dos sismos en curso se funden si, ubicados juntos, encaja al menos esta fracción de sus
# disparos fuertes (y más que con cada uno por separado)
ASOCIADOR_FUSION_MIN = 0.75
# Un sismo en curso se cierra si no recibe disparos en tanto tiempo, o a esta edad
ASOCIADOR_SILENCIO_S = 120
ASOCIADOR_EDAD_MAX_S = 400

# Magnitud preliminar (magnitud.py, coeficientes en magnitud.json). Ventanas (s desde el
# disparo) en que se mide la amplitud máxima; la de 5 s es la del IPF.
MAGNITUD_VENTANAS_S = (5, 30)
# Banda del desplazamiento con que se mide (la de 2-10 Hz del detector se satura en M5,5) y
# cuántas veces el ruido debe superar para usarlo; si no, se usa la velocidad
MAGNITUD_BANDA_DESP_HZ = (0.2, 5.0)
MAGNITUD_SNR_MIN = 3
# Como la JMA: mediana de las MAGNITUD_ESTACIONES más cercanas al epicentro, sin las que estén
# más de MAGNITUD_MARGEN_KM más lejos que la más cercana (otro sismo o ruido) ni a más de
# MAGNITUD_MAX_KM (el falso M7,3 de Torishima de 2020 salió de estaciones lejanas)
MAGNITUD_ESTACIONES = 5
MAGNITUD_MARGEN_KM = 150
MAGNITUD_MAX_KM = 700
# Magnitud de los sismos lejanos (magnitud.MagnitudLejana, coeficientes en magnitud_lejana.json
# de tools/calibrar_magnitud_lejana.py): desplazamiento de la P en LEJANA_VENTANA_S, con las
# estaciones a LEJANA_MIN_KM-LEJANA_MAX_KM del epicentro. Se calcula cuando hay ubicación lejana
# (lejanos.py), porque con la ubicación del ubicador de la red la distancia sale mal
LEJANA_VENTANA_S = 30
LEJANA_MIN_KM = 600
LEJANA_MAX_KM = 6000

# Sacudida medida en cada estación (sacudida.py): cuánto tiempo tras el disparo se sigue su
# PGV, y por cuánto se multiplica la vertical cuando la estación no manda las horizontales
# (en promedio, la PGV horizontal es mayor que la vertical; falta calibrarlo)
INTENSIDAD_SEGUIR_S = 180
INTENSIDAD_FACTOR_Z = 1.4
# Intensidad prevista en Medellín (intensidad.mmi_medellin): desde qué profundidad un sismo es
# "intermedio" (el nido de Bucaramanga, la placa bajo el Eje Cafetero), que atenúa distinto
# que uno somero de corteza y tiene su propia corrección calibrada en HEL
INTENSIDAD_PROF_INTERMEDIA_KM = 70
# Cuánto más se siente en la ciudad que en HEL (roca, Santa Elena). Los suelos del valle
# amplifican, pero no hay todavía medidas en la ciudad para calibrarlo: se deja en 0 hasta
# tenerlas (acelerógrafos del SIATA, sensores propios o reportes "¿lo sintió?" de Medellín)
INTENSIDAD_SITIO_MEDELLIN = 0.0

# Alerta para Medellín por la intensidad prevista (prevision.py). Se alerta cuando la
# probabilidad de superar ALERTA_MMI llega a ALERTA_PROB (con estos valores, en el lote
# histórico la magnitud del sistema bajó las falsas de 75 a 32 sin perder aciertos; ver
# evaluacion/README.md). Avisar es barato, así que conviene alertar de más (Meier, 2017).
ALERTA_MMI = 2.0
ALERTA_PROB = 0.5
# Para la previsión por magnitud y ubicación (intensidad.mmi_medellin), la probabilidad está
# calibrada con 1.363 sismos medidos en HEL (tools/calibrar_intensidad.py). En el lote histórico
# repasado con señal (tools/umbral_repaso.py, nov-2026), con 0,30 y sin sesgo temprano se avisan
# 18 de los 19 sentidos con 21 s de mediana antes de MMI 2 en HEL, igual que la regla anterior,
# con 26 falsas en vez de 59. Con ubicación y magnitud del catálogo parecía bastar 0,15, pero
# en vivo la ubicación de 1-3 estaciones yerra cientos de km. Las demás fuentes (PLUM, Pd)
# siguen con ALERTA_PROB: bajarla para ellas haría alertar con el ruido de HEL.
ALERTA_PROB_MAGNITUD = 0.30
# Sesgo que se suma a la magnitud mientras ninguna estación completa su ventana de 30 s. Era
# 0,5 (la magnitud temprana arranca baja), pero en el lote repasado no adelantó ni ganó ningún
# aviso y sumó 7 falsas (tools/umbral_repaso.py, nov-2026)
PREVISION_MARGEN_MAG = 0.0
# Incertidumbre de la ubicación en la previsión por magnitud: mezcla de los epicentros posibles
# del ubicador que suman PREVISION_NUBE_PESO del peso (como mucho PREVISION_NUBE_MAX), cada uno
# con su magnitud (prevision._nube). Apagada: en el lote repasado (nov-2026), con p 0,30 dio
# 28 falsas en vez de 26 y el aviso mediano bajó de 21 a 16 s. Agrandar la sigma sube la
# probabilidad de los sismos que quedan justo por debajo del umbral (ver JAPON.md)
PREVISION_NUBE = False
# Corrección con lo medido (prevision.correccion_observada, De Matteis y Convertito 2015): la
# diferencia media entre la MMI medida y la prevista en las estaciones a las que ya les pasó la
# S se suma a la previsión por magnitud de Medellín y de las ciudades. Siempre se calcula y se
# guarda (det["medellin"]["correccion"]); se aplica solo con PREVISION_CORRECCION
PREVISION_CORRECCION = os.environ.get("SISMOALERT_CORRECCION", "0") == "1"
CORRECCION_TRAS_S = 10
CORRECCION_MMI_MIN = 1.5
CORRECCION_MIN_ESTACIONES = 2
CORRECCION_ENCOGER = 2
PREVISION_NUBE_PESO = 0.99
PREVISION_NUBE_MAX = 400
# PLUM (Kodera et al., 2021): la intensidad medida en una estación vale para los sitios a
# menos de PLUM_RADIO_KM (Medellín con HEL). Para las demás estaciones se supone el sismo a
# PLUM_FUENTE_KM de ella y se lleva la intensidad hasta Medellín con la atenuación.
PLUM_RADIO_KM = 30
PLUM_FUENTE_KM = 30
PLUM_SIGMA = 0.5
# Pd de los primeros 3 s en HEL: cuántas veces debe superar el ruido, y la desviación de la
# intensidad que se prevé con él
PD_SNR_MIN = 3
PD_SIGMA = 0.8
# Previsión para las demás ciudades (prevision.ciudades, ciudades.json), en modo sombra: se
# guardan las que tienen al menos esta probabilidad de superar ALERTA_MMI
CIUDADES_PROB_GUARDAR = 0.05
# Clasificador de disparos (clasificador.py, Meier et al. 2019): "apagado", "sombra" (calcula y
# registra p_sismo de cada disparo) o "filtro" (además, el asociador no usa los disparos con
# p_sismo < CLASIFICADOR_UMBRAL). Sin el modelo o sin scikit-learn queda apagado.
CLASIFICADOR_MODO = os.environ.get("SISMOALERT_CLASIFICADOR", "sombra")
CLASIFICADOR_UMBRAL = 0.5
CLASIFICADOR_MODELO = os.environ.get("SISMOALERT_CLASIFICADOR_MODELO",
                                     os.path.join(os.path.dirname(__file__), "datos", "clasificador.joblib"))
# Cada cuánto se recalculan magnitud e intensidad prevista de los sismos en curso (s)
REFRESCO_S = 1

# Una estación se da por caída si no manda datos en tanto tiempo (s)
ESTACION_CAIDA_S = 300

# Búsqueda en catálogos tras una detección
SEARCH_INTERVAL_S = 60
SEARCH_DURATION_S = 30 * 60
# Colombia, Caribe y países vecinos: las estaciones también registran sismos lejanos
REGION = dict(minlat=-6.0, maxlat=20.0, minlon=-86.0, maxlon=-60.0)  # incluye Caribe y vecinos
# Ventana para emparejar un evento de catálogo con la detección
MATCH_BEFORE_S = 300  # el origen puede ser hasta 5 min antes del primer disparo
MATCH_AFTER_S = 15
# Cruce por ubicación: si la red ubicó el sismo con incertidumbre de hasta CRUCE_INC_MAX_KM, el
# epicentro del catálogo debe caer a menos de max(CRUCE_DIST_MIN_KM, CRUCE_INC_FACTOR ×
# incertidumbre) del de la red, y su hora de origen a menos de CRUCE_ORIGEN_MAX_S. Con peor ubicación (una o dos
# estaciones) solo se exige que los tiempos de llegada encajen.
CRUCE_INC_MAX_KM = 300
CRUCE_DIST_MIN_KM = 150
# La incertidumbre del ubicador se queda corta en sismos lejanos: el M5,0 de Mulatupo (Panamá)
# del 2-dic-2026 quedó a 438 km del epicentro del USGS con incertidumbre de 204 km
CRUCE_INC_FACTOR = 3
CRUCE_ORIGEN_MAX_S = 60
# Cruce tardío: el USGS y el EMSC a veces publican 30-60 min después del sismo, cuando la
# búsqueda de SEARCH_DURATION_S ya terminó (el M4,6 de Bagadó del 1-dic-2026 salió a los 53 min
# y quedó como "las estaciones no lo detectaron"). Cada CRUCE_TARDIO_CADA_S se vuelven a buscar
# las detecciones de las últimas CRUCE_TARDIO_HORAS que no tienen todos los catálogos.
CRUCE_TARDIO_CADA_S = 10 * 60
CRUCE_TARDIO_HORAS = 24
# Si el SGC responde 403 (bloquea la IP), no volver a consultarlo durante tanto tiempo: insistir
# cada minuto puede alargar el bloqueo
SGC_PAUSA_403_S = 6 * 3600
# Sismos lejanos: los grandes de fuera de REGION también disparan nuestras estaciones (el M6,8
# de Chiapas del 30-nov-2026 disparó PRV, SMAR, HEL, URI y RUS a 1.800-2.400 km), pero como
# REGION los dejaba fuera, la detección nunca se emparejaba con el catálogo. Se buscan además
# los de magnitud LEJANOS_MAG_MIN o más en REGION_LEJANA, con un origen hasta LEJANOS_ANTES_S
# antes del primer disparo (la P tarda ~13 min a 11.000 km). No dan alertas "solo catálogo":
# esas siguen siendo solo para REGION.
REGION_LEJANA = dict(minlat=-60.0, maxlat=50.0, minlon=-130.0, maxlon=-25.0)
LEJANOS_MAG_MIN = 5.0
LEJANOS_ANTES_S = 900
# Un sismo lejano de catálogo se empareja también si coincide con la ubicación lejana de la
# detección (lejanos.py) a menos de tantos km y s, aunque server.max_detection_km diga que no
# alcanzaba: el M5,2 de 175 km de profundidad de Argentina del 28-nov-2026 disparó HEL, URI y
# RUS a 3.500 km (la regla, pensada para sismos someros de la región, da 1.900 km)
LEJANOS_MATCH_KM = 400
LEJANOS_MATCH_S = 30

# Estaciones lejanas (lejanos.py): banda ancha de México a Chile que transmite en abierto por el
# SeedLink de EarthScope (comprobado el 30-nov-2026), una cada ~4° cerca y más espaciadas lejos.
# Solo ubican sismos lejanos para informar: no abren detecciones ni cuentan para la alerta.
USAR_LEJANAS = True
ESTACIONES_LEJANAS = _red.estaciones("lejana")  # red.json, grupo "lejana"
# Disparos de las estaciones lejanas que se guardan (s) y desde cuánto antes del primer disparo
# de la detección se buscan (LEJANOS_ANTES_S)
LEJANOS_GUARDAR_S = 1800
# Mallas: gruesa en toda REGION_LEJANA y fina alrededor del mejor nodo (± LEJANOS_RADIO_FINO°)
LEJANOS_PASO_GRUESO = 1.0
LEJANOS_PASO_FINO = 0.2
LEJANOS_RADIO_FINO = 3.0
LEJANOS_PROFUNDIDADES_KM = (10, 35, 70, 120, 200, 300)
# Error del disparo frente a la P de IASP91: el de la red más uno que crece con la distancia
# (la P lejana llega más débil y el STA/LTA la toma más tarde)
LEJANOS_SIGMA_S = 4.0
LEJANOS_SIGMA_POR_1000KM = 1.5
# Pisos: disparo de la detección que no encaja (bajo: son del sismo casi siempre), ruido que cae
# por azar donde se espera la P de una estación lejana, y estación
# lejana callada (o con ruido que no encaja) cuando la onda ya debió llegarle
LEJANOS_PISO_RED = 0.02
LEJANOS_PISO_LEJANA = 0.2
LEJANOS_PISO_CALLADA = 0.3
# Se informa la ubicación lejana con al menos tantas estaciones lejanas que encajen, y si cae
# dentro de REGION solo si está a más de LEJANOS_DISTINTA_KM de la de la red
LEJANOS_MIN_ESTACIONES = 3
LEJANOS_DISTINTA_KM = 300
# Durante cuánto tiempo tras el primer disparo se vuelve a ubicar (cada LEJANOS_CADA_S)
LEJANOS_SEGUIR_S = 900
LEJANOS_CADA_S = 10
# Margen (s) al comprobar que las ondas del evento de catálogo pudieron llegar a la
# primera estación entre la onda P y la S (ver server.arrival_misfit)
MATCH_TOLERANCE_S = 15

# Sismicidad de fondo del SGC en el mapa: días que se muestran como máximo y cada cuánto
# se vuelve a consultar el catálogo (la página también se refresca con ese ritmo)
SGC_BACKGROUND_MAX_DAYS = 30
SGC_BACKGROUND_REFRESH_S = 30 * 60

# Avisos de GDACS (sismos grandes del mundo con nivel de alerta de impacto): cada cuánto se
# consulta, cuántos días se muestran y qué avisa la página. Se notifica toda alerta de esos
# niveles en cualquier parte del mundo, y cualquier sismo de GDACS dentro de REGION.
GDACS_REFRESH_S = 10 * 60
GDACS_DAYS = 30
GDACS_NOTIFY_LEVELS = ("Orange", "Red")

# Consultar la API del SGC desde el servidor (confirmación de detecciones y sismicidad de
# fondo). El SGC bloquea las IPs de centros de datos (Azure: 403): en esas máquinas conviene
# False en config_local.py; el mapa la consulta entonces desde el navegador.
USE_SGC = True

# Intensidad observada en la red del SGC (observada.py): después de cada detección con
# ubicación se pide al FDSN del SGC la señal de las estaciones CM cercanas y se mide el
# movimiento del terreno (PGA, PGV y MMI) en cada una. El SGC publica en bloques de 5 min, así
# que llega minutos después: es para comparar con la previsión, no para alertar. Necesita
# acceso al SGC (no sirve en Azure: 403). Con SISMOALERT_OBSERVADA=1 se enciende sin tocar
# config_local.py.
OBSERVADA_SGC = os.environ.get("SISMOALERT_OBSERVADA") == "1"
OBSERVADA_MAX_KM = 300          # estaciones a menos de esto del epicentro
OBSERVADA_MAX_ESTACIONES = 100  # las más cercanas (unas 40 del inventario no tienen datos en el FDSN)
OBSERVADA_VALLE_KM = 30         # a menos de esto de Medellín cuentan como Valle de Aburrá
# Una estación cuenta en los máximos si su PGV es al menos esto por la del ruido antes de la P
OBSERVADA_SNR_MIN = 5.0
OBSERVADA_REINTENTO_S = 120     # cada cuánto se vuelve a pedir mientras falten estaciones
OBSERVADA_PLAZO_S = 30 * 60     # desde la detección; después se deja de esperar al SGC

# Feed de archive.sgc.gov.co: trae eventos preliminares, pero bloquea clientes
# que no son navegador. Mantener apagado hasta tener autorización del SGC.
USE_SGC_ARCHIVE_FEED = False

# Aviso dirigido a usuarios con protocolo (usuarios.py, USUARIOS.md), en sombra: se calcula y se
# registra qué habría decidido el sistema para cada acción de cada perfil, sin enviar nada.
# Los perfiles de ejemplo son virtuales; los reales van fuera del repositorio
USUARIOS_SOMBRA = os.environ.get("SISMOALERT_USUARIOS", "1") == "1"
USUARIOS_PERFILES = os.environ.get("SISMOALERT_PERFILES",
                                   os.path.join(os.path.dirname(os.path.abspath(__file__)), "perfiles", "ejemplo.json"))
USUARIOS_PROB_GUARDAR = 0.05
# Sin ubicación acotada no se calcula el margen de las acciones (usuarios._llegada_s)
USUARIOS_INC_MARGEN_KM = 500
# Puerta para ACTUAR por la ruta de magnitud (las 3 falsas en vivo salieron con 1-3 estaciones y
# 300-560 km de incertidumbre): estaciones fuertes distintas de la local, incertidumbre máxima
# de la ubicación y distancia mínima al borde de la malla (un sismo de fuera queda en el borde)
PUERTA_MIN_ESTACIONES = 2
PUERTA_INC_MAX_KM = 100
PUERTA_BORDE_GRADOS = 0.5
# Márgenes por sitio y fuente (usuarios.margenes): proceso y difusión como en el dictamen del
# consejo; retraso de una estación sin medida (HEL medía 16,5 s en nov-2026); alerta en sitio
LATENCIA_DEFECTO_S = 16.5
MARGEN_PROCESO_S = 4.0
MARGEN_DIFUSION_S = 1.0
EN_SITIO_P_S = 2.5
EN_SITIO_ACTUAR_S = 0.75
# Estado del servicio en el visor: degradado sin la estación local, con menos estaciones o con
# más retraso mediano que esto
SALUD_MIN_ESTACIONES = 4
SALUD_LATENCIA_MAX_S = 20.0

# Servidor web local
HTTP_HOST = "127.0.0.1"
HTTP_PORT = 8765
# POST /test (detección simulada): apagado por defecto, para que en producción nadie pueda
# fabricar una detección. Para probar en un equipo propio: SISMOALERT_PRUEBAS=1. Las
# detecciones de prueba quedan marcadas ("prueba": true) en datos/decisiones.jsonl
PERMITIR_PRUEBAS = os.environ.get("SISMOALERT_PRUEBAS", "0") == "1"
# Páginas que pueden leer /sismos-detectados.geojson desde el navegador (CORS): el visor
# sismos-3d-colombia en Vercel (producción y vistas previas), GitHub Pages y pruebas locales.
VISOR_ORIGINS = (r"^https://sismos-3d-colombia(-[a-z0-9-]+)?\.vercel\.app$"
                 r"|^https://jduquetr\.github\.io$"
                 r"|^http://(localhost|127\.0\.0\.1)(:\d+)?$")

# Ajustes propios de cada máquina (p. ej. USE_SGC = False en Azure, otro puerto): van en
# config_local.py, que git ignora. Así la actualización diaria (git pull) nunca choca con
# ellos y cada máquina conserva los suyos.
try:
    from config_local import *  # noqa: F401,F403
except ImportError:
    pass
