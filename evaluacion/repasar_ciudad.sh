#!/bin/sh
# Uso: todo.sh <ciudad: red-completa|bogota> <red> ...   (env de la ciudad ya puesto)
c=$1; shift
for r in "$@"; do
  case $r in hoy*) unset SISMOALERT_RED;; sism*) export SISMOALERT_RED=/app/red-sismometros.json;; *) export SISMOALERT_RED=/app/red-completa.json;; esac
  export SISMOALERT_FUENTES=sgc,earthscope
  if [ $c = bogota ]; then for l in 16 5; do
    python -X utf8 -m evaluacion.evaluar --decisiones /datos/$c/decisiones-$r.jsonl --catalogos /datos/$c/cat.pickle --universo /datos/$c/sismos.pickle --obs /datos/$c/obs.json --latencia $l --sin-medir --csv /datos/$c/eval-$r-$l.csv > /datos/$c/eval-$r-$l.txt 2>&1; echo "eval $r $l $?"; done; fi
  python -X utf8 /app/evaluacion/exportar_por_sismo.py /datos/$c /datos/presentacion/$c-$r.json $r 2>&1 | grep -v Warn
done
