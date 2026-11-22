#!/usr/bin/env bash
# Pipeline NILM diario (decisión 2026-11-21, repo padre). Punto de entrada del timer de DevOps.
#
#   1. Exportar firmas CONFIRMADA de telemetry     -> $NILM_WORK_DIR/firmas_<device>.json
#   2. Extraer lecturas del día (P, Q, energía)    -> $NILM_WORK_DIR/mediciones/<device>_<fecha>.csv
#   3. Desagregar en datamaq-ml                    -> $NILM_WORK_DIR/salida/nilm_<device>_<fecha>.json
#   4. Importar intervalos a telemetry (idempotente) -> load_activity_intervals
#
# Configuración por variables de entorno (no se lee ningún .env):
#   NILM_DEVICE_ID   (obligatoria) uuid de devices.id del medidor.
#   NILM_WORK_DIR    (obligatoria) directorio de trabajo; se crea si no existe.
#   NILM_ML_DIR      (obligatoria) clon de datamaq-ml, con su run.sh.
#   NILM_ETIQUETA    etiqueta humana para datamaq-ml (default: "Trafo arriba").
#   NILM_PYTHON      intérprete de telemetry (default: el .venv de este repo).
#   NILM_DRY_RUN=1   imprime los comandos sin ejecutarlos: no toca base ni archivos.
#
# Uso: scripts/nilm_diario.sh [FECHA_AAAA-MM-DD]     (sin fecha: D-1 en Argentina)
#
# Códigos de salida: el del primer paso que falla, sin cambiarlo. 0 = todo ok.
#   4  importado, con colisiones de ventana omitidas (scripts/importar_intervalos_nilm.py).
#   Los de datamaq-ml (2 catálogo/argumentos, 3 datos faltantes) y los de telemetry (1, 2) se
#   propagan tal cual, para que el timer y DevOps los vean.
set -uo pipefail

TELEMETRY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${NILM_PYTHON:-$TELEMETRY_DIR/.venv/bin/python}"
DEVICE="${NILM_DEVICE_ID:?definí NILM_DEVICE_ID (uuid de devices.id)}"
WORK="${NILM_WORK_DIR:?definí NILM_WORK_DIR}"
ML_DIR="${NILM_ML_DIR:?definí NILM_ML_DIR (clon de datamaq-ml)}"
ETIQUETA="${NILM_ETIQUETA:-Trafo arriba}"
DRY="${NILM_DRY_RUN:-0}"
FECHA="${1:-$(TZ=America/Argentina/Buenos_Aires date -d yesterday +%F)}"

if ! [[ "$FECHA" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "[nilm_diario] fecha inválida: '$FECHA' (se espera AAAA-MM-DD)" >&2
  exit 2
fi

MEDICIONES="$WORK/mediciones"
SALIDA_DIR="$WORK/salida"
FIRMAS="$WORK/firmas_${DEVICE}.json"
CSV="$MEDICIONES/${DEVICE}_${FECHA}.csv"
SALIDA="$SALIDA_DIR/nilm_${DEVICE}_${FECHA}.json"

paso() { echo "[nilm_diario] $*"; }

# Ejecuta un comando; en dry run solo lo imprime.
ejecutar() {
  paso "+ $*"
  if [ "$DRY" = "1" ]; then return 0; fi
  "$@"
}

# Como `ejecutar`, pero desde otro directorio (el run.sh de datamaq-ml asume su propia carpeta).
ejecutar_en() {
  local dir="$1"
  shift
  paso "+ (en $dir) $*"
  if [ "$DRY" = "1" ]; then return 0; fi
  (cd "$dir" && "$@")
}

if [ "$DRY" != "1" ]; then
  mkdir -p "$MEDICIONES" "$SALIDA_DIR"
fi

paso "dispositivo=$DEVICE fecha=$FECHA trabajo=$WORK dry_run=$DRY"

paso "1/4 exportar firmas confirmadas"
ejecutar "$PY" "$TELEMETRY_DIR/scripts/exportar_firmas_confirmadas.py" \
  --dispositivo "$DEVICE" --salida "$FIRMAS"
c=$?
if [ "$c" -ne 0 ]; then paso "falló la exportación de firmas (código $c)"; exit "$c"; fi

paso "2/4 extraer lecturas del día"
ejecutar "$PY" "$TELEMETRY_DIR/scripts/extraer_lecturas_nilm.py" \
  --dispositivo "$DEVICE" --fecha "$FECHA" --salida-dir "$MEDICIONES"
c=$?
if [ "$c" -ne 0 ]; then paso "falló la extracción de lecturas (código $c)"; exit "$c"; fi

paso "3/4 desagregar en datamaq-ml"
ejecutar_en "$ML_DIR" ./run.sh disaggregate "$ETIQUETA" \
  --device-id "$DEVICE" --fecha "$FECHA" --archivo "$CSV" \
  --firmas "$FIRMAS" --salida-json "$SALIDA"
c=$?
if [ "$c" -ne 0 ]; then paso "falló la desagregación en datamaq-ml (código $c)"; exit "$c"; fi

paso "4/4 importar intervalos a telemetry"
ejecutar "$PY" "$TELEMETRY_DIR/scripts/importar_intervalos_nilm.py" --archivo "$SALIDA"
c=$?
case "$c" in
  0) paso "importación completa" ;;
  4) paso "importado con colisiones de ventana omitidas (código 4): revisar los WARNING del log" ;;
  *) paso "falló la importación (código $c)" ;;
esac
exit "$c"
