#!/bin/sh
# Ciclo nocturno de aprendizaje del clasificador de disparos (tools/aprendizaje.py ciclo).
# Lee los datos de producción sin tocarlos y anota el resultado en
# $DATOS/aprendizaje/modelos/ciclos.jsonl. Por omisión solo compara (no promueve):
# CICLO_MODO=promover para que reemplace el modelo cuando el candidato sea mejor.
set -eu
CODIGO=${CODIGO:-$HOME/trabajo/proyectos/sismoalert-red}
PROD=${PROD:-$HOME/sismoalert/datos}
DATOS=${DATOS:-$HOME/trabajo/datos}
IMAGEN=${IMAGEN:-sismoalert:ml}
MODO=--solo-comparar
ACTUAL=/datos/aprendizaje/actual.joblib
if [ "${CICLO_MODO:-}" = promover ]; then MODO=; ACTUAL=/prod/clasificador.joblib; fi
RO=:ro; [ -z "$MODO" ] && RO=
cp "$PROD/clasificador.joblib" "$DATOS/aprendizaje/actual.joblib"
echo "== $(date -Is)"
docker run --rm --name aprendizaje-ciclo -u "$(id -u):$(id -g)" -e MPLCONFIGDIR=/tmp -e PYTHONPATH=/app \
  -v "$CODIGO:/app:ro" -v "$PROD:/prod$RO" -v "$DATOS:/datos" -w /app "$IMAGEN" \
  python -X utf8 -m tools.aprendizaje ciclo $MODO \
    --medidas /prod/medidas-disparos.jsonl --detecciones /prod/sismos-detectados.geojson \
    --base /datos/red-completa/ejemplos-disparos.npz --historia /datos/aprendizaje/historia.npz \
    --actual "$ACTUAL" --trabajo /datos/aprendizaje/ciclo 2>&1 | grep -v Warning | tail -4
