# Informe y presentación (diciembre de 2026)

Todo lo hecho de octubre a diciembre: asociador bayesiano, magnitud, ubicación, regla de alerta,
modelo sintético, repaso con la red real del SGC en Medellín y Bogotá.

- `SismoAlert_revision_red_SGC.pdf`: informe de la revisión de la red (con Bogotá, sección 8).
- `SismoAlert_presentacion.pdf` / `.pptx`: presentación (32 diapositivas en PDF, 33 en PowerPoint).

## Cómo se rehace

1. Repaso por ciudad con la señal archivada (en el contenedor `sismoalert:ml`, datos en `/datos/<ciudad>`):
   `evaluacion/repasar_ciudad.sh <red-completa|bogota> hoy sismometros sismometros-clas completa-clas`.
   Ojo: con la red grande hacen falta **las dos** variables `SISMOALERT_RED` y
   `SISMOALERT_FUENTES=sgc,earthscope`; sin ellas el cruce con el catálogo usa solo 12 estaciones y
   las detecciones falsas salen infladas. El script las pone. Para Bogotá además:
   `SISMOALERT_SITIO_PRINCIPAL=BOG SISMOALERT_SITIO_NOMBRE=Bogotá SISMOALERT_SITIOS_EXTRA=BOG`.
2. Copiar los `<ciudad>-<red>.json` que salen a `datos/` junto a estos scripts.
3. `python graficos.py` y `python presentacion.py` (PDF, reportlab); `python ppt_contenido.py` y
   `node hacer_pptx.js` (PowerPoint, pptxgenjs); `python informe/tablas.py` y `python informe/generar.py` (informe).

Los datos de entrada (`datos/`, ~18 MB) y las figuras no están en el repositorio.
